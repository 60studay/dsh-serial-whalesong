/* E3 v0：多智能体协作通道（名册 + 定向消息 + 留痕）。
 *
 * 设计口径（通讯板 2026-12-09 21:20）：
 *  - 默认关闭：关着时 peer_* 工具根本不注册，工具面 0 成本
 *  - 名册 <runtime>/state/agents.json；不存在时自动生成模板
 *  - 消息写 state/peer-messages.jsonl；投递走 sessionController.prompt
 *  - 消息结构一次定全：id/ts/from/to/kind/text/reply_to/ttl/status/ack
 *  - allow/control_owner/lease 只解析+记一条“未启用”，v0 不校验
 */
import { randomUUID } from 'node:crypto';
import { appendFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';

export const KINDS = ['directive', 'question', 'info', 'request'];
export const V1_FIELDS = ['allow', 'control_owner', 'lease'];

const ROSTER_TEMPLATE = {
  _comment: '多智能体协作名册（E3 v0）。session 填 DSH 会话 id（session-...）；'
    + 'role=brain|spine|human-proxy；hardware=true 表示这个智能体可以直接动硬件；'
    + 'can/allow/control_owner/lease 是 v1 扩展位，现在只解析不生效。',
  agents: [
    { id: 'lead', name: 'lead', session: '', role: 'brain', hardware: false, can: [], notes: '主脑：拆任务、验收' },
    { id: 'dev', name: 'dev', session: '', role: 'spine', hardware: true, can: ['serial_*'], notes: '执行：串口/页面/代码' },
  ],
};

function stateDir(runtimeRoot) {
  return path.join(String(runtimeRoot || '.'), 'state');
}

export function rosterPath(runtimeRoot) {
  return path.join(stateDir(runtimeRoot), 'agents.json');
}

export function messagesPath(runtimeRoot) {
  return path.join(stateDir(runtimeRoot), 'peer-messages.jsonl');
}

export function eventsPath(runtimeRoot) {
  return path.join(stateDir(runtimeRoot), 'peer-events.jsonl');
}

function ensureDir(dir) {
  try { mkdirSync(dir, { recursive: true }); } catch (error) { /* 已存在 */ }
}

function readJson(file) {
  try { return JSON.parse(readFileSync(file, 'utf8').replace(/^\uFEFF/, '')); } catch (error) { return null; }
}

export function loadRoster(runtimeRoot) {
  const file = rosterPath(runtimeRoot);
  let data = readJson(file);
  if (!data || typeof data !== 'object') {
    ensureDir(stateDir(runtimeRoot));
    try { writeFileSync(file, JSON.stringify(ROSTER_TEMPLATE, null, 2) + '\n', 'utf8'); } catch (error) { /* 只读环境 */ }
    data = ROSTER_TEMPLATE;
    return { rows: normalizeRoster(data), file, created: true };
  }
  return { rows: normalizeRoster(data), file, created: false };
}

function normalizeRoster(data) {
  const list = Array.isArray(data) ? data : (Array.isArray(data.agents) ? data.agents : []);
  return list.map((row) => ({
    id: String(row.id || row.name || ''),
    name: String(row.name || row.id || ''),
    session: String(row.session || ''),
    role: String(row.role || ''),
    hardware: Boolean(row.hardware),
    can: Array.isArray(row.can) ? row.can.map(String) : [],
    notes: String(row.notes || ''),
    extensions: Object.fromEntries(V1_FIELDS.filter((key) => key in row).map((key) => [key, row[key]])),
  })).filter((row) => row.id);
}

export function findSelf(rows, sessionId) {
  if (!sessionId) return null;
  return rows.find((row) => row.session && row.session === String(sessionId)) || null;
}

export function findTarget(rows, to) {
  const key = String(to || '').trim();
  if (!key) return null;
  return rows.find((row) => row.id === key || row.name === key || row.session === key) || null;
}

export function appendEvent(runtimeRoot, event) {
  try {
    ensureDir(stateDir(runtimeRoot));
    appendFileSync(eventsPath(runtimeRoot), JSON.stringify({ ts: Date.now(), ...event }) + '\n', 'utf8');
  } catch (error) { /* 留痕失败不影响主流程 */ }
}

export function readMessages(runtimeRoot, since = 0, limit = 200) {
  const file = messagesPath(runtimeRoot);
  const rows = [];
  try {
    const text = readFileSync(file, 'utf8');
    for (const line of text.split(/\r?\n/)) {
      if (!line.trim()) continue;
      try { rows.push(JSON.parse(line)); } catch (error) { /* 坏行跳过 */ }
    }
  } catch (error) { /* 还没有消息 */ }
  const start = Math.max(0, Math.trunc(Number(since) || 0));
  return { rows: rows.slice(start, start + limit), total: rows.length, nextSince: Math.min(rows.length, start + limit) };
}

export function findMessage(runtimeRoot, id) {
  if (!id) return null;
  const all = readMessages(runtimeRoot, 0, 100000).rows;
  return all.find((row) => row.id === id) || null;
}

export function appendMessage(runtimeRoot, record) {
  ensureDir(stateDir(runtimeRoot));
  const file = messagesPath(runtimeRoot);
  appendFileSync(file, JSON.stringify(record) + '\n', 'utf8');
  return record;
}

/** 投递到目标会话：sessionController.prompt（目标空闲会自动 resume）。 */
export async function deliver(hostCtx, sessionId, text) {
  let svc;
  try { svc = hostCtx?.get ? hostCtx.get('sessionController') : undefined; } catch (error) { svc = undefined; }
  if (!svc) return { ok: false, error: 'sessionController 不可用（宿主没有这个服务）' };
  try {
    const value = await svc.prompt({
      requestId: randomUUID(),
      sessionId,
      mode: 'queue',
      content: [{ type: 'text', text }],
    }, AbortSignal.timeout(15000));
    return { ok: Boolean(value && value.accepted), accepted: value };
  } catch (error) {
    return { ok: false, error: String(error?.message ?? error) };
  }
}

export function buildMessageBody(record) {
  const head = '[peer ' + record.from + '→' + record.to + ' ' + record.kind
    + (record.reply_to ? ' reply_to=' + record.reply_to : '') + ']';
  return head + '\n' + record.text;
}

export function makeRecord({ from, to, kind, text, reply_to = '', id = '', ttl = 0 }) {
  return {
    id: String(id || ('peer-' + randomUUID())),
    ts: Date.now(),
    from: String(from || ''),
    to: String(to || ''),
    kind: KINDS.includes(String(kind)) ? String(kind) : 'info',
    text: String(text || ''),
    reply_to: String(reply_to || ''),
    ttl: Number(ttl) || 0,
    status: 'pending',
    ack: null,
  };
}

export async function sendMessage({ hostCtx, runtimeRoot, rows, from, to, kind, text, reply_to, id, logBoard, boardPath }) {
  const target = findTarget(rows, to);
  if (!target) {
    return { ok: false, error: '目标不在名册里：' + String(to), code: 'peer/unknown-target' };
  }
  const duplicate = findMessage(runtimeRoot, id);
  if (duplicate) {
    return { ok: true, duplicate: true, message: duplicate };
  }
  const record = makeRecord({ from, to: target.id, kind, text, reply_to, id });
  if (!target.session) {
    record.status = 'undelivered';
    appendMessage(runtimeRoot, record);
    appendEvent(runtimeRoot, { event: 'send', id: record.id, from: record.from, to: record.to, status: record.status, reason: 'target session not bound' });
    return { ok: false, error: '目标还没有绑定会话（名册里 session 为空）：' + target.id, message: record, code: 'peer/no-session' };
  }
  const delivered = await deliver(hostCtx, target.session, buildMessageBody(record));
  record.status = delivered.ok ? 'delivered' : 'failed';
  if (!delivered.ok) record.error = delivered.error;
  appendMessage(runtimeRoot, record);
  appendEvent(runtimeRoot, { event: 'send', id: record.id, from: record.from, to: record.to, status: record.status, error: delivered.error || '' });
  if (logBoard && boardPath) {
    try {
      ensureDir(path.dirname(boardPath));
      appendFileSync(boardPath, '\n- ' + new Date(record.ts).toISOString() + ' `peer` '
        + record.from + ' → ' + record.to + ' [' + record.kind + '] ' + record.text.replace(/\s+/g, ' ').slice(0, 200) + '\n', 'utf8');
    } catch (error) { /* 镜像失败不影响投递 */ }
  }
  return {
    ok: delivered.ok, duplicate: false, message: record,
    delivered: delivered.accepted || null, error: delivered.error || '',
    code: delivered.ok ? '' : 'peer/delivery-failed',
  };
}

export function extensionNotes(rows) {
  const notes = [];
  for (const row of rows) {
    for (const key of V1_FIELDS) {
      if (key in row.extensions) notes.push({ agent: row.id, field: key, enabled: false });
    }
  }
  return notes;
}

export function multiAgentEnabled(config, runtimeRoot, env = process.env) {
  if (String(env.WHALESONG_MULTI_AGENT || '') === '1') return true;
  try {
    if (config && config.multiAgent && config.multiAgent.enabled === true) return true;
  } catch (error) { /* 配置坏了当关 */ }
  try {
    const state = readJson(path.join(stateDir(runtimeRoot), 'multi-agent.json'));
    if (state && state.enabled === true) return true;
  } catch (error) { /* 没有状态文件 */ }
  return false;
}

export function boardPathFor(workspaceDir) {
  const base = String(workspaceDir || '');
  if (!base) return '';
  const file = path.join(base, '_内务', 'AI协作通讯板.md');
  return existsSync(file) ? file : '';
}
