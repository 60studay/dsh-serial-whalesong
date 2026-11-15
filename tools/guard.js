/* 鲸歌工具层 · 值守（serial_guard）。
 *
 * 什么时候该用它（这是"给 AI 看的时机"，不是让用户记住一个词）：
 *   下一步需要**人在现实世界里配合**（上电/断电、拔插线、按住 BOOT、看轮子/指示灯、
 *   拧电位器），而你看不见也控制不了他的动作 —— 这时候开值守：
 *   端口保持打开，你不许关端口/不许收工，一直等他回话。
 *
 * 人一开谁开都看得出来：页面按钮会显示「（ai 开的）」/「（你开的）」。
 */

import { renderError } from '../helpers/errors.js';

export function register({ register, runCli }) {
  register({
    name: 'serial_guard',
    description:
      'Start or stop a guard session. Use it when the next steps depend on a HUMAN doing ' +
      'something in the real world (power-cycling the board, re-plugging cables, holding BOOT, ' +
      'watching wheels/LEDs) and they are with you right now: while a guard is active you must keep ' +
      'the port open and must not wrap up until the user ends it. Do not use it for one-off reads or ' +
      'single commands. WHILE A GUARD IS ACTIVE the user keeps talking in the page and those ' +
      'messages belong to the same turn: after replying, call serial_wait again instead of ' +
      'ending the turn. Stop only when the user ends the guard or says stop.\n\n' +
      'If the guard needs a page and the page cannot start, start is REFUSED (kind=no_surface) ' +
      'with retry_allowed: ask the user "try again?" and only then call start once more — the ' +
      'second call within 3 minutes starts a degraded guard that ends itself after 90s if no ' +
      'window ever shows up.',
    parameters: {
      action: {
        type: 'string', required: true,
        enum: ['start', 'stop', 'status', 'defer', 'deferred'],
        description: 'defer = 值守中把"现在不该做的活"记一笔（结束时会提醒你）；deferred = 看账本',
      },
      minutes: { type: 'number', description: 'How long the guard lasts (default 5, max 600).' },
      scene: {
        type: 'string',
        description: 'Scene to keep the page open for (optional; also starts the page if it is not running).',
      },
      note: { type: 'string', description: 'action=defer 时：值守结束后要办的那件事（一句话）' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        required: ['action', 'active'],
        properties: {
          action: { type: 'string' },
          active: { type: 'boolean' },
          minutesLeft: { type: 'number' },
          startedBy: { type: 'string' },
          yourJob: { type: 'string' },
          note: { type: 'string' },
          degraded: { type: 'boolean' },
          degradedSeconds: { type: 'number' },
          deferred: { type: 'array', items: { type: 'string' } },
          deferredCount: { type: 'number' },
        },
      },
      render: (_args, value) => [{
        type: 'text',
        text: [
          `<guard action="${value.action}" active="${value.active}"/>`,
          value.minutesLeft ? `<minutes_left>${value.minutesLeft}</minutes_left>` : '',
          value.startedBy ? `<started_by>${value.startedBy}</started_by>` : '',
          value.degraded
            ? `<degraded seconds_left="${value.degradedSeconds || 0}">页面没起来，降级值守：界面一直不出现就自己结束</degraded>`
            : '',
          value.yourJob ? `<your_job>${value.yourJob}</your_job>` : '',
          value.note ? `<note>${value.note}</note>` : '',
        ].filter(Boolean).join('\n'),
      }],
    },
    isConcurrencySafe: () => true,
    async execute(args) {
      const action = String(args?.action ?? '').trim();
      if (!['start', 'stop', 'status', 'defer', 'deferred'].includes(action)) {
        throw new Error(`action 只能是 start / stop / status / defer / deferred，收到 ${action}`);
      }
      const argv = ['guard', '--action', action, '--by', 'ai'];
      if (Number.isFinite(args?.minutes)) argv.push('--minutes', String(Math.trunc(args.minutes)));
      // 对面 17:05 Q1-a：给了 scene 就顺手确保页面在跑（没跑就起）
      const scene = String(args?.scene ?? '').trim();
      if (scene) argv.push('--scene', scene);
      const note = String(args?.note ?? '').trim();
      if (note) argv.push('--note', note);
      if (action === 'defer' && !note) throw new Error('defer 需要 note：要记下的那件事');
      const data = await runCli(argv);
      const info = data.guard || {};
      const result = { action, active: Boolean(info.active) };
      if (info.minutes_left !== undefined) result.minutesLeft = Number(info.minutes_left);
      if (info.started_by) result.startedBy = String(info.started_by);
      if (info.your_job) result.yourJob = String(info.your_job);
      if (info.degraded) {
        result.degraded = true;
        result.degradedSeconds = Number(info.degraded_seconds_left || 0);
      }
      if (action === 'start') {
        result.note = result.degraded
          ? '值守开了，但是**降级**的（页面没起来）：跟用户说清"页面起不来，这个值守 90 秒后自己结束"。'
          : '值守已开：保持端口、别收工；跟用户说一句"我开了 N 分钟值守，说停我就停"';
      }
      if (action === 'defer' || action === 'deferred') {
        const items = Array.isArray(data.deferred) ? data.deferred : [];
        result.deferredCount = items.length;
        result.deferred = items.map((i) => String(i?.text || '').slice(0, 80));
        result.note = action === 'defer'
          ? '记下了；值守结束时会把这条一起提醒你（不用现在做）'
          : (items.length ? '账本里还有 ' + items.length + ' 件' : '账本是空的');
      }
      return result;
    },
  });
}
