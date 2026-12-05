/* 鲸歌工具层 · 只读旁观（serial_tap，T3）。
 *
 * 对面 16:50：AI 想"看现场"不能再自己发命令占口 —— 这条只读 polls 已经读到的原始行，
 * 不打开串口、不发任何命令；用户动车时也能用。
 * 旧的全保真采集仍在 CLI：bridge.py tap --scene X --seconds N。
 */
export function register({ register, runCli, sceneParam }) {
  register({
    name: 'serial_tap',
    description:
      'Read raw lines polls already captured; no port, no sends (safe while the user drives).',
    parameters: {
      scene: { ...sceneParam, required: true },
      since: { type: 'integer', description: 'Start after line N (default 0)' },
      limit: { type: 'integer', description: 'Max lines (default 200)' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        required: ['scene', 'text', 'nextSeq', 'total'],
        properties: {
          scene: { type: 'string' },
          text: { type: 'string' },
          nextSeq: { type: 'integer' },
          total: { type: 'integer' },
        },
      },
      render: (_args, value) => [{
        type: 'text',
        text: `<scene>${value.scene}</scene>\n<tap readonly="true">\n${value.text || '（最近没有补采原始行）'}\n</tap>`,
      }],
    },
    isConcurrencySafe: () => true,
    async execute(args) {
      const scene = String(args?.scene ?? '').trim();
      if (!scene) throw new Error('scene 不能为空，先用 serial_list 看有哪些场景');
      const since = Number.isFinite(args?.since) ? Math.max(0, Math.trunc(args.since)) : 0;
      const limit = Number.isFinite(args?.limit) ? Math.min(200, Math.max(1, Math.trunc(args.limit))) : 200;
      const data = await runCli(['tap', '--scene', scene, '--since-seq', String(since), '--limit', String(limit)]);
      const lines = Array.isArray(data.lines) ? data.lines : [];
      return {
        scene: data.scene ?? scene,
        text: lines.map((row) => row.line).join('\n'),
        nextSeq: Number(data.next_seq ?? since),
        total: Number(data.total ?? lines.length),
      };
    },
  });
}
