/* 鲸歌工具层 · 速查（serial_help）。返回 1~2K 的能力清单，别灌全文档。 */
export function register({ register, runCli, sceneParam }) {
  register({
    name: 'serial_help',
    description:
      'Cheat sheet (1-2K chars): which capabilities exist and their typical commands ' +
      '(read / send / index / scene / knobs). Use it instead of loading whole docs.',
    parameters: { scene: { ...sceneParam, required: false } },
    output: {
      schema: {
        type: 'object', additionalProperties: false, required: ['text'],
        properties: { text: { type: 'string' }, chars: { type: 'number' } },
      },
      render: (_a, v) => [{ type: 'text', text: String(v.text || '') }],
    },
    isConcurrencySafe: () => true,
    async execute(args) {
      const argv = ['help'];
      const scene = String(args?.scene ?? '').trim();
      if (scene) argv.push('--scene', scene);
      const data = await runCli(argv);
      return { text: String(data.text || ''), chars: Number(data.chars || 0) };
    },
  });
}
