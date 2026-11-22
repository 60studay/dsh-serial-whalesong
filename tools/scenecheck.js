/* 鲸歌工具层 · 场景体检（serial_scene_check）。缺什么 + 影响 + 怎么补。 */
export function register({ register, runCli, sceneParam }) {
  register({
    name: 'serial_scene_check',
    description:
      'Check a scene and list what is missing and how to fix it: field names still f1/f2, ' +
      'missing type/unit, no state frame, no ack_pattern, hardcoded com, poll without parse. ' +
      'Run it after changing a scene, and before trusting numbers.',
    parameters: { scene: { ...sceneParam, required: true } },
    output: {
      schema: {
        type: 'object', additionalProperties: false, required: ['text'],
        properties: {
          text: { type: 'string' }, score: { type: 'number' },
          issues: { type: 'array', items: { type: 'object', additionalProperties: true } },
        },
      },
      render: (_a, v) => [{ type: 'text', text: `<scene-check score="${v.score}">\n${v.text}</scene-check>` }],
    },
    isConcurrencySafe: () => true,
    async execute(args) {
      const name = String(args?.scene ?? '').trim();
      if (!name) throw new Error('scene 要给：检查哪个场景');
      const data = await runCli(['scene-check', '--scene', name]);
      return { text: String(data.text || ''), score: Number(data.score || 0),
        issues: Array.isArray(data.issues) ? data.issues : [] };
    },
  });
}
