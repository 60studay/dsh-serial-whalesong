/* 21:xx：给 AI 留的「建场景」通道 —— serial_scene_create。
 *
 * 为什么要有这个工具：
 *   用户和 AI 一起聊出一个新设备（"这块是 STM32 四电机底盘，A/X/W/P 指令"），
 *   如果当场就能记成场景，下次不用再问一遍。这就是知识沉淀。
 *
 * 它只做四件事：写 config.json、写 protocol.md、写 prompt.md（场景提示词）、
 * 记 extra_polls（主动补采），然后自动启用。
 * 不碰串口、不改已有场景（同名默认拒绝，示例场景不许直接覆盖）。
 */

export function register(ctx) {
  const { register, runCli, sceneParam } = ctx;

  register({
    name: 'serial_scene_create',
    description:
      'Create a scene config from what the user just told you (name, baud, how to find the port), ' +
      'and optionally record two kinds of knowledge at the same time:\n' +
      '  1. prompt — a short scene prompt (5 sections: 这是什么 / 关键字段 / 常见坑 / 怎么问 / 不要做什么); ' +
      'written to prompt.md, read back later through serial_info as prompt_text.\n' +
      '  2. extra_polls — config-driven extra polling for dimensions the main stream lacks ' +
      '(e.g. per-wheel counters): an array of {command, every_ms, parse:{type:"regex",pattern,fields}}. ' +
      'Parsing rules live in the config; the plugin has no device commands hardcoded.\n' +
      'Use it when a conversation pins down a device, so the knowledge is kept and the scene is enabled next time.',
    parameters: {
      name: { type: 'string', required: true, description: 'Scene name, e.g. "车底盘".' },
      baud: { type: 'integer', required: true, description: 'Baud rate, e.g. 115200.' },
      com: { type: 'string', description: 'Pin an exact port, e.g. "COM7" (optional).' },
      match_location: { type: 'string', description: 'Pin a USB location, e.g. "1-4" (optional, better than com).' },
      match: { type: 'string', description: 'Match by description substring, e.g. "CH340" (optional).' },
      protocol: { type: 'string', description: 'What this device is and which commands it takes (written to protocol.md).' },
      prompt: {
        type: 'string',
        description: 'Scene prompt, 5 sections separated by "## 这是什么 / ## 关键字段 / ## 常见坑 / ## 怎么问 / ## 不要做什么". ' +
          'Only device-specific knowledge; no general rules.',
      },
      extra_polls: {
        type: 'array',
        description: 'Extra polling entries: [{command, every_ms, parse:{type:"regex", pattern, fields}}]. ' +
          'every_ms is clamped to 100..5000 (default 300).',
        items: {
          type: 'object',
          properties: {
            command: { type: 'string' },
            every_ms: { type: 'integer' },
            parse: {
              type: 'object',
              properties: {
                type: { type: 'string' },
                pattern: { type: 'string' },
                fields: { type: 'array', items: { type: 'string' } },
              },
            },
          },
          required: ['command'],
        },
      },
      overwrite: { type: 'boolean', description: 'Replace an existing scene of the same name (refused for bundled samples).' },
      force_sample: { type: 'boolean', description: 'Also allow replacing a bundled sample scene.' },
      scene: sceneParam,
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        required: ['scene', 'path', 'enabled', 'origin'],
        properties: {
          scene: { type: 'string' },
          path: { type: 'string' },
          enabled: { type: 'boolean' },
          origin: { type: 'string' },
          resolved: { type: 'string' },
          prompt: { type: 'boolean' },
          extra_polls: { type: 'number' },
          next: { type: 'string' },
        },
      },
      render: (_args, value) => [{
        type: 'text',
        text: [
          `<scene ${value.scene} origin="${value.origin}" enabled="${value.enabled}">`,
          `path: ${value.path}`,
          value.resolved ? `resolved: ${value.resolved}` : 'resolved: (还解析不到口，插上设备再说)',
          `prompt: ${value.prompt ? '已写 prompt.md' : '未写'}`,
          `extra_polls: ${value.extra_polls || 0} 条`,
          value.next || '',
          '</scene>',
        ].join('\n'),
      }],
    },
    async execute(args) {
      const name = String(args?.name ?? '').trim();
      if (!name) throw new Error('name 要给：场景叫什么');
      const baud = Number(args?.baud ?? 0);
      if (!baud) throw new Error('baud 要给：这块设备多少波特率');

      const argv = ['scene-create', '--scene', name, '--baud', String(baud), '--actor', 'ai'];
      if (args?.com) argv.push('--com', String(args.com));
      if (args?.match) argv.push('--match', String(args.match));
      if (args?.match_location) argv.push('--match-location', String(args.match_location));
      if (args?.protocol) argv.push('--protocol', String(args.protocol));
      if (args?.prompt) argv.push('--prompt', String(args.prompt));
      if (Array.isArray(args?.extra_polls) && args.extra_polls.length) {
        argv.push('--extra-polls', JSON.stringify(args.extra_polls));
      }
      if (args?.overwrite) argv.push('--overwrite');
      if (args?.force_sample) argv.push('--force-sample');

      const out = await runCli(argv);
      return out?.data ?? out;
    },
  });
}
