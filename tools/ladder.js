/* 鲸歌工具层 · 升级链（serial_ladder）。
 *
 * 一次调用就能拿到"走到哪一级 + 为什么"：L-1 索引 / L1 取数 / L2 回取 / L3 补采。
 */
export function register({ register, runCli, sceneParam }) {
  register({
    name: 'serial_ladder',
    description:
      'Answer a question about a time window through the escalation ladder: ' +
      'index first (events/directory), then fetch (raw or sampled), then re-take an omitted span, ' +
      'then poll the device if extra_polls is configured. ' +
      'Returns {level, steps, text} — steps tell you which level answered and why. ' +
      'Use it instead of blind raw reads when you are not sure how much detail is needed.',
    parameters: {
      channel: { type: 'string', description: 'Channel like COM7.' },
      fromMs: { type: 'number', description: 'Window start (epoch ms).' },
      toMs: { type: 'number', description: 'Window end (epoch ms).' },
      question: { type: 'string', description: 'What you are asking (决定从哪一级开始).' },
      scene: { ...sceneParam, required: false },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        required: ['level', 'text'],
        properties: {
          level: { type: 'string' },
          text: { type: 'string' },
          steps: {
            type: 'array',
            items: {
              type: 'object',
              properties: { level: { type: 'string' }, reason: { type: 'string' } },
            },
          },
        },
      },
      render: (_args, value) => [{
        type: 'text',
        text: `<ladder level="${value.level}">\n` +
          (value.steps || []).map((step) => `  ${step.level}: ${step.reason}`).join('\n') +
          `\n---\n${(value.text || '').slice(0, 700)}</ladder>`,
      }],
    },
    isConcurrencySafe: () => true,
    async execute(args) {
      const argv = ['ladder', '--channel', String(args?.channel ?? '').trim(),
        '--from-ms', String(Math.trunc(Number(args?.fromMs) || 0)),
        '--to-ms', String(Math.trunc(Number(args?.toMs) || 0)),
        '--question', String(args?.question ?? '')];
      const scene = String(args?.scene ?? '').trim();
      if (scene) argv.push('--scene', scene);
      const data = await runCli(argv);
      return {
        level: String(data.level || '?'),
        text: String(data.text || ''),
        steps: Array.isArray(data.steps) ? data.steps : [],
      };
    },
  });
}
