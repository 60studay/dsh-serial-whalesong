/* E3「派工草稿 + 人工确认」。
 *
 * 用户定的规矩：confirm 模式下 AI 不直接发，先建草稿；由人在协作页签里
 * 发送/编辑/丢弃。草稿追加写 state/dispatch-drafts.jsonl，同一 id 以最新一条为准。
 * 发送成功后写一条 peer-messages（reply_to = 草稿 id），并可按开关镜像板子。
 */
import { randomUUID } from 'node:crypto';
import { appendFileSync, mkdirSync, readFileSync } from 'node:fs';
import path from 'node:path';

import { sendMessage } from './peer_channel.js';

const STATUSES = ['pending', 'sent', 'discarded'];

function stateDir(runtimeRoot) {
  return path.join(String(runtimeRoot || '.'), 'state');
}

export function draftsPath(runtimeRoot) {
  return path.join(stateDir(runtimeRoot), 'dispatch-drafts.jsonl');
}

export function dispatchAutonomy(config, runtimeRoot, env = process.env) {
  const forced = String(env.WHALESONG_DISPATCH_AUTONOMY || '');
  if (['confirm', 'auto', 'off'].includes(forced)) return forced;
  try {
    const mode = config && config.dispatch && config.dispatch.autonomy;
    if (['confirm', 'auto', 'off'].includes(mode)) return mode;
  } catch (error) { /* 配置坏了当 confirm */ }
  return 'confirm';
}

function readAll(runtimeRoot) {
  const rows = [];
  try {
    const text = readFileSync(draftsPath(runtimeRoot), 'utf8');
    for (const line of text.split(/\r?\n/)) {
      if (!line.trim()) continue;
      try { rows.push(JSON.parse(line)); } catch (error) { /* 坏行跳过 */ }
    }
  } catch (error) { /* 还没有草稿 */ }
  return rows;
}

function append(runtimeRoot, record) {
  try { mkdirSync(stateDir(runtimeRoot), { recursive: true }); } catch (error) { /* 已存在 */ }
  appendFileSync(draftsPath(runtimeRoot), JSON.stringify(record) + '\n', 'utf8');
  return record;
}

/** 折叠 jsonl：同一 id 以最后一条为准，按 ts 升序返回。 */
export function readDrafts(runtimeRoot, status = '') {
  const latest = new Map();
  for (const row of readAll(runtimeRoot)) {
    if (row && row.id) latest.set(String(row.id), row);
  }
  let rows = [...latest.values()].sort((left, right) => Number(left.ts || 0) - Number(right.ts || 0));
  if (status) rows = rows.filter((row) => row.status === status);
  return rows;
}

export function pendingCount(runtimeRoot) {
  return readDrafts(runtimeRoot, 'pending').length;
}

function normalize({ target, title, why, accept, body }) {
  return {
    target: String(target || '').trim(),
    title: String(title || '').trim().slice(0, 120),
    why: String(why || '').trim().slice(0, 400),
    accept: String(accept || '').trim().slice(0, 400),
    body: String(body || ''),
  };
}

export function createDraft(runtimeRoot, { from, target, title, why, accept, body }) {
  const fields = normalize({ target, title, why, accept, body });
  if (!fields.target || !fields.title) {
    return { ok: false, error: '派工草稿至少要有 target 和 title' };
  }
  const record = {
    id: 'draft-' + randomUUID(),
    ts: Date.now(),
    from: String(from || 'unknown'),
    ...fields,
    status: 'pending',
    decided_at: 0,
    decided_by: '',
    sent_message_id: '',
    error: '',
  };
  append(runtimeRoot, record);
  return { ok: true, draft: record };
}

export function updateDraft(runtimeRoot, id, patch) {
  const current = readDrafts(runtimeRoot).find((row) => row.id === String(id));
  if (!current) return { ok: false, error: '草稿不存在：' + String(id) };
  if (current.status !== 'pending') {
    return { ok: false, error: '草稿已经是 ' + current.status + '，不能再改', draft: current };
  }
  const next = { ...current };
  const fields = normalize({
    target: patch.target !== undefined ? patch.target : current.target,
    title: patch.title !== undefined ? patch.title : current.title,
    why: patch.why !== undefined ? patch.why : current.why,
    accept: patch.accept !== undefined ? patch.accept : current.accept,
    body: patch.body !== undefined ? patch.body : current.body,
  });
  if (!fields.target || !fields.title) return { ok: false, error: 'target/title 不能为空' };
  append(runtimeRoot, { ...next, ...fields, ts: Date.now(), updated_at: Date.now() });
  return { ok: true, draft: { ...next, ...fields } };
}

export function formatDispatch(draft) {
  const lines = [
    '【派工】' + draft.title,
    '目标：' + draft.target,
  ];
  if (draft.why) lines.push('为什么：' + draft.why);
  if (draft.accept) lines.push('验收：' + draft.accept);
  lines.push('', draft.body || '（正文为空）');
  return lines.join('\n');
}

export async function approveDraft({ runtimeRoot, hostCtx, rows, id, body, by = 'panel', boardPath = '' }) {
  const current = readDrafts(runtimeRoot).find((row) => row.id === String(id));
  if (!current) return { ok: false, error: '草稿不存在：' + String(id), code: 'dispatch/not-found' };
  if (current.status !== 'pending') {
    return { ok: false, error: '草稿已经是 ' + current.status + '，不能重复发送', draft: current, code: 'dispatch/not-pending' };
  }
  const next = body === undefined || body === null ? current : { ...current, body: String(body) };
  const result = await sendMessage({
    hostCtx, runtimeRoot, rows,
    from: current.from, to: current.target, kind: 'directive',
    text: formatDispatch(next), reply_to: current.id,
    logBoard: Boolean(boardPath), boardPath,
  });
  if (!result.ok) {
    append(runtimeRoot, { ...next, ts: Date.now(), error: result.error || '', last_try_at: Date.now() });
    return { ok: false, error: result.error, code: result.code || 'dispatch/send-failed', draft: next };
  }
  const record = {
    ...next,
    status: 'sent',
    decided_at: Date.now(),
    decided_by: String(by || 'panel'),
    sent_message_id: (result.message && result.message.id) || '',
    error: '',
  };
  append(runtimeRoot, record);
  return { ok: true, draft: record, message: result.message || null };
}

export function discardDraft(runtimeRoot, id, by = 'panel') {
  const current = readDrafts(runtimeRoot).find((row) => row.id === String(id));
  if (!current) return { ok: false, error: '草稿不存在：' + String(id), code: 'dispatch/not-found' };
  if (current.status !== 'pending') {
    return { ok: false, error: '草稿已经是 ' + current.status, draft: current, code: 'dispatch/not-pending' };
  }
  const record = { ...current, status: 'discarded', decided_at: Date.now(), decided_by: String(by || 'panel') };
  append(runtimeRoot, record);
  return { ok: true, draft: record };
}

export function draftStatuses() {
  return STATUSES.slice();
}
