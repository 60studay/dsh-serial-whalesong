/* 鲸歌工具层 · 和上次比（serial_diff）。同一条命令，第二次开始自带"变了哪里"。 */
export function register({ register, runCli, sceneParam }) {
  register({
    name: 'serial_diff',
    description:
      'Send one command and diff its parsed fields against the previous result of the same command. Use it to see what changed. Pitfall: first call has nothing to compare; it says so.',
    parameters: {
      scene: { ...sceneParam, required: false },
      com: { type: 'string', description: 'Port like COM7 (instead of scene).' },
      baud: { type: 'integer', description: 'Baud when using com.' },
      command: { type: 'string', required: true, description: 'Command, e.g. "P".' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        required: ['text'],
        properties: {
          text: { type: 'string' },
          changed: { type: 'array', items: { type: 'string' } },
        },
      },
      render: (_a, v) => [{ type: 'text', text: `<diff>\n${v.text || ''}</diff>` }],
    },
    isConcurrencySafe: () => false,
    async execute(args) {
      const argv = ['diff', '--command', String(args?.command ?? '')];
      const scene = String(args?.scene ?? '').trim();
      if (scene) argv.push('--scene', scene);
      if (args?.com) argv.push('--com', String(args.com));
      if (args?.baud) argv.push('--baud', String(Number(args.baud)));
      const data = await runCli(argv, { timeoutMs: 90000 });
      return { text: String(data.text || ''),
        changed: Array.isArray(data.changed) ? data.changed : [] };
    },
  });
}
