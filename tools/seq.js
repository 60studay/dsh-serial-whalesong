/* 鲸歌工具层 · 连发多条（serial_seq）。每条给回包摘要、是否空、耗时。 */
export function register({ register, runCli, sceneParam }) {
  register({
    name: 'serial_seq',
    description:
      'Send several commands in ONE call and report per-command result: reply summary / empty / elapsed ms. ' +
      'Commands are joined by "|", e.g. "A|W 300 300 300 300|X". Works with scene OR (com + baud).',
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
