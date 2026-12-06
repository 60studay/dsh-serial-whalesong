/* 鲸歌工具层 · 轮内等待（serial_wait）。
 *
 * 值守里最常用的那一下：我这一轮发完命令，**等人在现实世界做完并回话**，
 * 拿到他的话再决定下一步 —— 不用他重新叫我、也不用重载上下文。
 *
 * 三个刻意的取舍（对面 09:20 的要求）：
 *   · 超时不算错误：返回 timeout:true + 可以再等一轮
 *   · 2 秒内连发多句 -> 合并成一条（merged 告诉你合并了几条）
 *   · 只收本场景 actor=human -> target=ai 的留言（另一个 AI 的话不混进来）
 */

export function register({ register, runCli, sceneParam }) {
  register({
    name: 'serial_wait',
    description:
      'Wait for the human to speak inside one turn (max 60s per call; call again to keep waiting). Use in a guard session after telling them what to do. Pitfall: timeout is not an error.',
    parameters: {
      scene: { ...sceneParam, required: true },
      timeoutMs: { type: 'number', description: 'How long to wait (1000-300000, default 30000).' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        required: ['scene', 'timeout', 'waitedMs'],
        properties: {
          scene: { type: 'string' },
          timeout: { type: 'boolean' },
          waitedMs: { type: 'number' },
          seq: { type: 'number' },
          merged: { type: 'number' },
          text: { type: 'string' },
          hint: { type: 'string' },
          sayNote: { type: 'string' },
        },
      },
      render: (_args, value) => [{
        type: 'text',
        // 22:35（省钱三件之二）：超时只回 no-message，不附任何提示文案 ——
        // 那多半是"没人说话"，多写一句等于每轮多付一次上下文钱。
        text: value.timeout
          ? `<wait scene="${value.scene}" timeout="true" waited_ms="${value.waitedMs}"/>` +
            (value.sayNote ? `\n<say_note>${value.sayNote}</say_note>` : '')
          : `<wait scene="${value.scene}" waited_ms="${value.waitedMs}" merged="${value.merged || 1}"/>\n` +
            `<user>${value.text || ''}</user>` +
            (value.sayNote ? `\n<say_note>${value.sayNote}</say_note>` : ''),
      }],
    },
    isConcurrencySafe: () => true,
    async execute(args) {
      const scene = String(args?.scene ?? '').trim();
      if (!scene) throw new Error('scene 不能为空，先用 serial_list 看有哪些场景');
      const argv = ['wait', '--scene', scene];
      // 2026-11-17 22:35（省钱三件之二）：默认等 **120 秒**（以前 30 秒）。
      // 理由：等 30 秒回来一次"没人说话"= 一整轮上下文重新发一遍，比多等 90 秒贵得多。
      const DEFAULT_WAIT_MS = 120000;
      const asked = Number.isFinite(args?.timeoutMs) ? Math.trunc(args.timeoutMs) : DEFAULT_WAIT_MS;
      // 单次上限 300 秒：兼顾"几分钟同一轮"和"终止键能响应"
      const budget = Math.max(1000, Math.min(300000, asked));
      argv.push('--timeout-ms', String(budget));
      const data = await runCli(argv, { timeoutMs: budget + 15000 });
      const result = { scene, timeout: Boolean(data.timeout), waitedMs: Number(data.waited_ms || 0) };
      if (data.seq !== undefined) result.seq = Number(data.seq);
      if (data.merged !== undefined) result.merged = Number(data.merged);
      if (data.text) result.text = String(data.text);
      if (data.hint) result.hint = String(data.hint);
      if (data.say_note) result.sayNote = String(data.say_note);
      return result;
    },
  });
}
