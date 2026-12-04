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
      'Create a scene from what the user told you (name, baud, port, commands) so you never re-ask. Pitfall: same-name is refused; pass overwrite to replace.',
    parameters: {
      name: { type: 'string', required: true, description: 'Scene name, e.g. "示例设备".' },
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
        description: 'Extra polling: [{command, every_ms, parse:{type,pattern,fields}}]; every_ms 100..5000 (default 300).',
        items: { type: 'object', additionalProperties: true },
      },
      source: {
        type: 'string',
        description: 'Where this knowledge came from (written as "> 来源：" in protocol.md). '
          + 'Omit to default to "<today> 的对话".',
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
      if (args?.source) argv.push('--source', String(args.source));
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

  register({
    name: 'serial_scene_suggest',
    description:
      'Ask-before-create gate: call it when the user gives a command table / frame format / '
      + 'baud for a device. action=ask (ask the user) | skip (they said 别建 in 7 days) | '
      + 'exists (scene already there).',
    // 入参只能用 parameters（简化 map，由 DSH 投影成 JSON Schema）。
    // 写成 `input: { schema: {...} }` → tool.parameters 为 undefined →
    // DSH 报 "parameters must be lossless JSON before schema projection"，整个插件加载失败。
    parameters: {
      name: { type: 'string', required: true, description: 'Device / scene name' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: true,
        required: ['action', 'note'],
        properties: { action: { type: 'string' }, note: { type: 'string' } },
      },
      render: (_args, value) => [{
        type: 'text',
        text: `[scene-suggest] action=${value.action}\n${value.note}`,
      }],
    },
    async execute(args) {
      const name = String(args?.name ?? '').trim();
      if (!name) throw new Error('name 要给：设备叫什么');
      const out = await runCli(['scene-suggest', '--name', name]);
      return out?.data ?? out;
    },
  });

  register({
    name: 'serial_scene_decline',
    description:
      'Remember "don\'t create a scene" for this device; suggest() then skips it 7 days.',
    // 同上：入参只认 parameters，不能写 input.schema。
    parameters: {
      name: { type: 'string', required: true, description: 'Device / scene name' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: true,
        required: ['ok'],
        properties: { ok: { type: 'boolean' }, note: { type: 'string' } },
      },
      render: (_args, value) => [{
        type: 'text',
        text: `[scene-decline] ${value.ok ? '已记住' : '没记住'}：${value.note || ''}`,
      }],
    },
    async execute(args) {
      const name = String(args?.name ?? '').trim();
      if (!name) throw new Error('name 要给：设备叫什么');
      const out = await runCli(['scene-suggest', '--name', name, '--decline']);
      return out?.data ?? out;
    },
  });

  register({
    name: 'serial_scene_set',
    description:
      'B65：改场景设置（every_ms / baud / ack_pattern / command_acks.X / auto_cmds 等白名单键）。' +
      'Conflict on stale --rev returns {conflict:true, rev}; re-read then retry once. Never blocks.',
    parameters: {
      scene: { type: 'string', required: true, description: 'Scene name' },
      changes: {
        type: 'object',
        required: true,
        description: 'Keys to set, e.g. { every_ms: 150, baud: 115200 }',
        additionalProperties: true,
      },
      rev: {
        type: 'integer',
        description: 'Revision you read (omit = force write; stale = conflict returned)',
      },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: true,
        required: ['ok'],
        properties: {
          ok: { type: 'boolean' },
          rev: { type: 'integer' },
          conflict: { type: 'boolean' },
          applied: { type: 'object' },
        },
      },
      render: (_args, value) => [{
        type: 'text',
        text: value.conflict
          ? `[scene-set] 冲突：现在是 rev ${value.rev}，请重读后重试`
          : `[scene-set] ${value.ok ? '已写入' : '失败'} rev=${value.rev ?? '?'}`,
      }],
    },
    async execute(args) {
      const scene = String(args?.scene ?? '').trim();
      if (!scene) throw new Error('scene 要给：改哪个场景');
      const changes = args?.changes ?? {};
      const keys = Object.keys(changes);
      if (!keys.length) throw new Error('changes 不能为空');
      const argv = ['scene-set', '--scene', scene];
      keys.forEach((key) => {
        const raw = changes[key];
        const value = typeof raw === 'boolean' || typeof raw === 'number'
          ? String(raw)
          : Array.isArray(raw) ? raw.join(',') : String(raw ?? '');
        argv.push('--set', `${key}=${value}`);
      });
      if (args?.rev !== undefined && args?.rev !== null) {
        argv.push('--rev', String(args.rev));
      }
      const out = await runCli(argv);
      return out?.data ?? out;
    },
  });
}
