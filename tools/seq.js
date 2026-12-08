/* 鲸歌工具层 · 连发多条（serial_seq）。每条给回包摘要、是否空、耗时。 */
export function register({ register, runCli, sceneParam }) {
  register({
    name: 'serial_seq',
    description: '一次调用连发多条命令，逐条给结果摘要/耗时。',
    parameters: {
      scene: { ...sceneParam, required: false },
      com: { type: 'string', description: 'Port like COM7 (instead of scene).' },
      baud: { type: 'integer', description: 'Baud when using com.' },
      commands: { type: 'string', description: 'Commands joined by "|".' },
      gapMs: { type: 'number', description: 'Gap between commands (default 300).' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        required: ['text'],
        properties: {
          text: { type: 'string' },
          results: { type: 'array', items: { type: 'object', additionalProperties: true } },
        },
      },
      render: (_a, v) => [{ type: 'text', text: `<seq>\n${v.text || ''}</seq>` }],
    },
    isConcurrencySafe: () => false,
    async execute(args) {
      const argv = ['seq', '--commands', String(args?.commands ?? ''),
        '--gap-ms', String(Math.max(0, Number(args?.gapMs ?? 300)))];
      const scene = String(args?.scene ?? '').trim();
      if (scene) argv.push('--scene', scene);
      if (args?.com) argv.push('--com', String(args.com));
      if (args?.baud) argv.push('--baud', String(Number(args.baud)));
      const data = await runCli(argv, { timeoutMs: 120000 });
      return { text: String(data.text || ''),
        results: Array.isArray(data.results) ? data.results : [] };
    },
  });
}
