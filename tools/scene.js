/* 20:30：给 AI 留的「建场景」通道 —— serial_scene_create。
 *
 * 为什么要有这个工具：
 *   用户和 AI 一起聊出一个新设备（"这块是 STM32 四电机底盘，A/X/W/P 指令"），
 *   如果当场就能记成场景，下次不用再问一遍。这就是知识沉淀。
 *
 * 它只做三件事：写 config.json、写 protocol.md（把 AI 的说明记下来）、自动启用。
 * 不碰串口、不改已有场景（同名默认拒绝，示例场景不许直接覆盖）。
 */

export function register(ctx) {
  const { register, runCli, sceneParam } = ctx;

  register({
    name: 'serial_scene_create',
    description:
      'Create a scene config from what the user just told you (name, baud, and how to find the port).\n' +
      'Use it when a conversation pins down a device, so the knowledge is kept and the scene is enabled next time.',
    parameters: {
      name: { type: 'string', required: true, description: 'Scene name, e.g. "车底盘".' },
      baud: { type: 'integer', required: true, description: 'Baud rate, e.g. 115200.' },
      com: { type: 'string', description: 'Pin an exact port, e.g. "COM7" (optional).' },
      match_location: { type: 'string', description: 'Pin a USB location, e.g. "1-4" (optional, better than com).' },
      match: { type: 'string', description: 'Match by description substring, e.g. "CH340" (optional).' },
      protocol: { type: 'string', description: 'What this device is and which commands it takes (written to protocol.md).' },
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
          next: { type: 'string' },
        },
      },
      render: (_args, value) => [{
        type: 'text',
        text: [
          `<scene ${value.scene} origin="${value.origin}" enabled="${value.enabled}">`,
          `path: ${value.path}`,
          value.resolved ? `resolved: ${value.resolved}` : 'resolved: (还解析不到口，插上设备再说)',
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
      if (args?.overwrite) argv.push('--overwrite');
      if (args?.force_sample) argv.push('--force-sample');

      const out = await runCli(argv);
      return out?.data ?? out;
    },
  });
}
