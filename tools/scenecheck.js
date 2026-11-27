/* 鲸歌工具层 · 场景体检（serial_scene_check）。缺什么 + 影响 + 怎么补。 */
export function register({ register, runCli, sceneParam }) {
  register({
    name: 'serial_scene_check',
    description:
      'Check a scene and list what is missing plus how to fix it (port, ack, polls, match_regex...). Run it after editing a scene. Pitfall: it never rewrites config.json/profile.json for you.',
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
