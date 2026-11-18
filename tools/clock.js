/* 鲸歌工具层 · 掐表（serial_clock）。
 *
 * 和 serial_send 的分工：
 *   serial_send  量**一次**往返，回答"通不通"；
 *   serial_clock 量**一串**往返，回答"稳不稳"（min/中位/p95/max + 抖动）。
 *
 * 什么时候值得用：定超时阈值、怀疑掉帧、判断波特率是否吃紧、验收固件改动前后。
 */
export function register({ register, runCli, sceneParam }) {
  register({
    name: 'serial_clock',
    description:
      'Measure round-trip timing: send the same command N times and report ' +
      'min / median / p95 / max / jitter (ms) plus failures. ' +
      'Use it to pick timeout thresholds, check for dropped frames, or compare a device ' +
      'before/after a firmware change. Costs N transactions — keep count small (3-10).',
    parameters: {
      scene: { ...sceneParam, required: true },
      command: { type: 'string', description: 'The exact command to repeat (as you would type it).' },
      count: { type: 'number', description: 'How many round trips (default 5, max 50).' },
      gapMs: { type: 'number', description: 'Idle gap between attempts in ms (default 0).' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        required: ['scene', 'command', 'attempts', 'count'],
        properties: {
          scene: { type: 'string' },
          command: { type: 'string' },
          device: { type: 'string' },
          attempts: { type: 'number' },
          count: { type: 'number' },
          min: { type: 'number' },
          median: { type: 'number' },
          p95: { type: 'number' },
          max: { type: 'number' },
          jitter: { type: 'number' },
          failures: {
            type: 'array',
            items: {
              type: 'object',
              properties: { index: { type: 'number' }, error: { type: 'string' } },
            },
          },
        },
      },
      render: (_args, value) => [{
        type: 'text',
        // 一行说清分布；失败时单独列出次数，不把失败混进分布
        text: `<clock scene="${value.scene}" cmd="${value.command}" n="${value.count}/${value.attempts}">` +
          `min=${value.min} median=${value.median} p95=${value.p95} max=${value.max} ` +
          `jitter=${value.jitter}${(value.failures || []).length ? ` failed=${value.failures.length}` : ''}</clock>`,
      }],
    },
    isConcurrencySafe: () => false,
    async execute(args) {
      const scene = String(args?.scene ?? '').trim();
      if (!scene) throw new Error('scene 不能为空，先用 serial_list 看有哪些场景');
      const command = String(args?.command ?? '').trim();
      if (!command) throw new Error('command 不能为空');
      const count = Math.max(1, Math.min(50, Math.trunc(Number(args?.count) || 5)));
      const gap = Math.max(0, Math.min(10000, Math.trunc(Number(args?.gapMs) || 0)));
      const argv = ['clock', '--scene', scene, '--command', command,
        '--count', String(count), '--gap-ms', String(gap)];
      const data = await runCli(argv, { timeoutMs: 15000 + count * 3000 });
      return {
        scene,
        command,
        device: String(data.device || ''),
        attempts: Number(data.attempts || count),
        count: Number(data.count || 0),
        min: Number(data.min ?? 0),
        median: Number(data.median ?? 0),
        p95: Number(data.p95 ?? 0),
        max: Number(data.max ?? 0),
        jitter: Number(data.jitter ?? 0),
        failures: Array.isArray(data.failures) ? data.failures : [],
      };
    },
  });
}
