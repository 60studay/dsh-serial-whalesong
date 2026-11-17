/* 鲸歌工具层 · 原始字节区间检索（serial_raw）。
 *
 * 什么时候用：需要**没被处理过**的原始回包（排查乱码、核对字节、复现一次故障），
 * 或者要看"几秒前那一段"而不是现在这一条。
 *
 * 数据来源：capture 层（capture/<通道>/<日期>.raw + .idx）。capture 默认关，
 * 关着时这里会返回 0 段 —— 那不是错误，是"没开录制"。
 *
 * ⚠ 参数命名注意（2026-11-16 事故，改前先读）：
 *   这个参数原名就叫 `format`，撞上 JSON Schema 的保留关键字 `format`（合规值是字符串）。
 *   模型 API 做函数 schema 校验时把参数名当关键字读，于是整轮请求被拒：
 *     Invalid schema for function 'serial_raw':
 *       {"type":"string","enum":["text","json"],...} is not of type "string"
 *   一处坏 → 全部工具清单一起被拒 → **这个工作区的 agent 每一轮都跑不起来**，
 *   与串口、与本工具是否被调用完全无关（现象上很像"DSH 服务挂了"）。
 *   现在改名 `resultFormat`；CLI 侧的 `--format` 不发给模型，保持原样。
 *   同类别名（不能当参数名）：format / title / description / default / enum /
 *   type / required / pattern / items / properties / const / examples。
 *   守卫：selfcheck_param_names.py
 */

export function register({ register, runCli, sceneParam }) {
  register({
    name: 'serial_raw',
    description:
      'Read raw (unprocessed) bytes recorded on a channel for a time range. Use it to check ' +
      'actual bytes, reproduce a glitch, or look at "what came in a few seconds ago". ' +
      'Recording is OFF by default: an empty result means nothing was captured, not an error. ' +
      'ts_source says where timestamps come from (host_rx = host receive time), ' +
      'max_error_ms is the worst gap inside a continuous stream — do not compute frequency ' +
      'or slope when it is large.',
    parameters: {
      channel: { type: 'string', description: 'Channel, usually the port name (e.g. COM7).' },
      fromMs: { type: 'number', description: 'Start timestamp in ms (0 = today).' },
      toMs: { type: 'number', description: 'End timestamp in ms (0 = now).' },
      limit: { type: 'number', description: 'Max chunks to return (0 = all).' },
      // 13:15 第 2 条：抽帧。不传 = auto（<20 帧全给；20~200 取 20；>200 取 30），
      // 必取首帧/末帧/gap 前后/错误行/长度突变，返回里会写"抽帧：共 N 帧，取 M 帧（原因）"。
      maxFrames: { type: 'string', description: 'Frame sampling: auto (default), or a number. Keeps first/last, gap edges, error lines, length jumps.' },
      // 不能叫 format：撞 JSON Schema 保留关键字，会让整轮请求被 API 拒（见文件头）。
      resultFormat: { type: 'string', enum: ['text', 'json'], description: 'text (default) or json.' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: true,
        required: ['channel', 'bytes'],
        properties: {
          channel: { type: 'string' },
          bytes: { type: 'number' },
          chunks: { type: 'number' },
          truncated: { type: 'boolean' },
          tsSource: { type: 'string' },
          maxErrorMs: { type: 'number' },
          text: { type: 'string' },
        },
      },
      render: (_args, value) => [{
        type: 'text',
        text: [
          `<raw channel="${value.channel}" bytes="${value.bytes}" chunks="${value.chunks || 0}"` +
            ` ts_source="${value.tsSource || ''}" max_error_ms="${value.maxErrorMs || 0}"` +
            `${value.truncated ? ' truncated="true"' : ''}/>`,
          value.text ? `<data>${value.text}</data>` : '<data></data>',
        ].join('\n'),
      }],
    },
    isConcurrencySafe: () => true,
    async execute(args) {
      const channel = String(args?.channel ?? '').trim();
      if (!channel) throw new Error('channel 不能为空（一般就是串口名，比如 COM7）');
      const argv = ['raw', '--channel', channel];
      if (Number.isFinite(args?.fromMs)) argv.push('--from-ms', String(Math.trunc(args.fromMs)));
      if (Number.isFinite(args?.toMs)) argv.push('--to-ms', String(Math.trunc(args.toMs)));
      if (Number.isFinite(args?.limit)) argv.push('--limit', String(Math.trunc(args.limit)));
      if (args?.maxFrames !== undefined && args?.maxFrames !== null &&
          String(args.maxFrames) !== '') argv.push('--max-frames', String(args.maxFrames));
      argv.push('--format', String(args?.resultFormat || 'text'));
      const data = await runCli(argv);
      return {
        channel: String(data.channel || channel),
        bytes: Number(data.bytes || 0),
        chunks: Number(data.chunks || 0),
        truncated: Boolean(data.truncated),
        tsSource: String(data.ts_source || ''),
        maxErrorMs: Number(data.max_error_ms || 0),
        text: String(data.text || ''),
      };
    },
  });
}
