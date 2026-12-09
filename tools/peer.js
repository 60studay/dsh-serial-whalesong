/* E3 v0 工具层：peer_list / peer_whoami / peer_send / peer_inbox
 *
 * 只有 multi_agent.enabled 时 index.js 才会调用 register() —— 关着时这四个工具
 * 根本不存在（工具面与提示词 0 成本）。
 */
import {
  KINDS, buildMessageBody, findSelf, loadRoster, extensionNotes,
  readMessages, sendMessage, messagesPath, rosterPath, bindAgent,
} from '../helpers/peer_channel.js';
import { createDraft, draftsPath } from '../helpers/dispatch.js';

function jsonOutput() {
  return {
    schema: { type: 'object', additionalProperties: true },
    render: (args, value) => [{ type: 'text', text: JSON.stringify(value) }],
  };
}

function textOutput() {
  return {
    schema: { type: 'object', additionalProperties: false, required: ['text'],
      properties: { text: { type: 'string' }, chars: { type: 'number' } } },
    render: (args, value) => [{ type: 'text', text: String(value.text || '') }],
  };
}

export function register({ register, peer }) {
  if (!peer || !peer.enabled) return;

  const sessionsOf = async () => {
    try {
      const svc = peer.hostCtx.get('sessionController');
      const listed = await svc.list({}, AbortSignal.timeout(8000));
      return new Map((listed.items || []).map((row) => [String(row.sessionId), row]));
    } catch (error) {
      return new Map();
    }
  };

  const selfSession = () => {
    try { return String(peer.selfSession() || ''); } catch (error) { return ''; }
  };

  register({
    name: 'serial_peer_list',
    description: '多智能体名册 + 每个会话在跑/空闲（self 标注自己）。',
    parameters: {},
    output: jsonOutput(),
    isConcurrencySafe: () => true,
    async execute() {
      const roster = loadRoster(peer.runtimeRoot);
      const sessions = await sessionsOf();
      const me = findSelf(roster.rows, selfSession());
      const rows = roster.rows.map((row) => {
        const live = row.session ? sessions.get(row.session) : null;
        return {
          id: row.id, name: row.name, role: row.role, hardware: row.hardware,
          can: row.can, session: row.session, notes: row.notes,
          self: Boolean(me && me.id === row.id),
          running: Boolean(live && live.running),
          agentAvailable: Boolean(live && live.agentAvailable),
          bound: Boolean(row.session),
        };
      });
      return {
        ok: true, enabled: true, file: roster.file, created: roster.created,
        notes: extensionNotes(roster.rows),
        rows,
      };
    },
  });

  register({
    name: 'serial_peer_whoami',
    description: '本会话在名册里的身份（id/名字/角色/是否管硬件）。',
    parameters: {},
    output: jsonOutput(),
    isConcurrencySafe: () => true,
    async execute() {
      const roster = loadRoster(peer.runtimeRoot);
      const session = selfSession();
      const me = findSelf(roster.rows, session);
      return {
        ok: true, session,
        id: me ? me.id : '', name: me ? me.name : '', role: me ? me.role : '',
        hardware: me ? me.hardware : false, can: me ? me.can : [],
        notes: me ? me.notes : '', bound: Boolean(me),
        file: roster.file,
      };
    },
  });

  register({
    name: 'serial_peer_send',
    description: '给另一个智能体发一条消息（写 jsonl + 投到它的会话）。',
    parameters: {
      to: { type: 'string', description: '名册里的 id 或名字（如 dev / lead）' },
      text: { type: 'string', description: '消息正文' },
      kind: { type: 'string', enum: KINDS, description: '默认 info' },
      mode: { type: 'string', enum: ['queue', 'steer'], description: 'queue=下一轮（默认），steer=当前轮插话' },
      reply_to: { type: 'string', description: '回复哪条消息 id（可选）' },
      id: { type: 'string', description: '幂等 id（可选；重复 id 不重复投递）' },
      log_board: { type: 'boolean', description: '同时往通讯板镜像一行（可选，默认关）' },
    },
    output: jsonOutput(),
    isConcurrencySafe: () => false,
    async execute(args) {
      const roster = loadRoster(peer.runtimeRoot);
      const me = findSelf(roster.rows, selfSession());
      const result = await sendMessage({
        hostCtx: peer.hostCtx, runtimeRoot: peer.runtimeRoot, rows: roster.rows,
        from: me ? me.id : 'unknown', to: args && args.to,
        kind: args && args.kind, mode: args && args.mode, text: args && args.text,
        reply_to: args && args.reply_to, id: args && args.id,
        logBoard: Boolean(args && args.log_board), boardPath: peer.boardPath(),
      });
      return {
        ok: Boolean(result.ok), duplicate: Boolean(result.duplicate),
        code: result.code || '', error: result.error || '', mode: result.mode || '',
        message: result.message || null, delivered: result.delivered || null,
        file: messagesPath(peer.runtimeRoot),
      };
    },
  });

  register({
    name: 'serial_peer_inbox',
    description: '读自己收到的消息（上下文清空后用它能找回）。',
    parameters: {
      since: { type: 'number', description: '从第几条开始（0 起；默认 0）' },
      limit: { type: 'number', description: '最多几条（默认 50，最大 200）' },
      outbox: { type: 'boolean', description: 'true 时把“我发的”也一起返回（默认只看收件）' },
      text: { type: 'boolean', description: 'true 时直接给可读文本（默认 JSON）' },
    },
    output: jsonOutput(),
    isConcurrencySafe: () => true,
    async execute(args) {
      const roster = loadRoster(peer.runtimeRoot);
      const me = findSelf(roster.rows, selfSession());
      const myId = me ? me.id : '';
      const since = Math.max(0, Math.trunc(Number(args && args.since) || 0));
      const limit = Math.min(200, Math.max(1, Math.trunc(Number(args && args.limit) || 50)));
      const outbox = Boolean(args && args.outbox);
      const all = readMessages(peer.runtimeRoot, 0, 100000);
      const mine = all.rows.filter((row) => row.to === myId || (outbox && row.from === myId));
      const page = mine.slice(since, since + limit).map((row) => ({
        ...row, direction: row.from === myId ? 'out' : 'in',
      }));
      if (args && args.text) {
        const lines = page.map((row) => '[' + row.direction + '] ' + row.from + ' → ' + row.to
          + ' · ' + row.kind + ' · ' + row.status + '\n' + row.text).join('\n\n');
        return { text: lines || '（没有消息）', chars: (lines || '').length };
      }
      return {
        ok: true, self: myId, session: selfSession(), outbox,
        total: mine.length, since, nextSince: since + page.length,
        file: messagesPath(peer.runtimeRoot), roster: rosterPath(peer.runtimeRoot),
        messages: page,
      };
    },
  });

  register({
    name: 'serial_peer_bind',
    description: '把当前会话绑到名册里的某个 id（不存在就新建），解决“whoami 认错”。',
    parameters: {
      as: { type: 'string', description: '名册 id 或名字（如 dev / lead）' },
      role: { type: 'string', enum: ['brain', 'spine', 'human-proxy'], description: '角色（可选）' },
      hardware: { type: 'boolean', description: '是否直接管硬件（可选）' },
      notes: { type: 'string', description: '备注（可选）' },
    },
    output: jsonOutput(),
    isConcurrencySafe: () => false,
    async execute(args) {
      const session = selfSession();
      if (!session) return { ok: false, error: '拿不到当前会话 id（ctx.agents 不可用）' };
      const result = bindAgent(peer.runtimeRoot, session, {
        as: args && args.as, role: args && args.role,
        hardware: args && args.hardware, notes: args && args.notes,
      });
      return { ...result, session };
    },
  });

  register({
    name: 'serial_peer_draft',
    description: '建一条派工草稿，等人确认后再发（confirm 模式用，不直接发）。',
    parameters: {
      target: { type: 'string', description: '派给谁（名册 id，如 dev）' },
      summary: { type: 'string', description: '一句话标题（卡片上显示；避免 JSON Schema 保留字 title）' },
      why: { type: 'string', description: '为什么派这个（可选）' },
      accept: { type: 'string', description: '验收标准（可选）' },
      body: { type: 'string', description: '正文（可选，可展开看）' },
    },
    output: jsonOutput(),
    isConcurrencySafe: () => false,
    async execute(args) {
      const roster = loadRoster(peer.runtimeRoot);
      const me = findSelf(roster.rows, selfSession());
      const result = createDraft(peer.runtimeRoot, {
        from: me ? me.id : 'unknown',
        target: args && args.target, title: (args && (args.summary || args.heading)) || '',
        why: args && args.why, accept: args && args.accept, body: args && args.body,
      });
      return {
        ok: Boolean(result.ok), error: result.error || '',
        draft: result.draft || null, autonomy: peer.autonomy || 'confirm',
        file: draftsPath(peer.runtimeRoot),
        note: '草稿要人在协作页签里点「发送」才会发给目标',
      };
    },
  });
}
