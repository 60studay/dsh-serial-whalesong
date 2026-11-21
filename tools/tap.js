/* 鲸歌工具层 · 全保真采集（serial_tap）。
 *
 * 对面 10:10 ②：把已有的 CLI `tap` 包成工具 ——
 * 开->连续读 N 秒->按行带毫秒时间戳落盘，不做解析/压缩。
 * 只给摘要（行数/行速/首末行/文件路径），正文不进上下文。
 */
export function register({ register, runCli, sceneParam }) {
  register({
    name: 'serial_tap',
    description:
      'Full-fidelity capture: open the port, read continuously for N seconds, write every line ' +
      'with a millisecond timestamp to a file, then close. No parsing, no compression. ' +
      'Returns only line count / lines-per-second / first & last lines / file path. ' +
      'Use it when you need "exactly what the device said" (troubleshooting, verifying a theory). ' +
      'Costs the device output for N seconds; prefer 5-10s.',
    parameters: {
      scene: { ...sceneParam, required: false },
      com: { type: 'string', description: 'Port like COM7 (alternative to scene).' },
      seconds: { type: 'number', description: 'Capture duration in seconds (default 5, max 60).' },
      out: { type: 'string', description: 'Optional output path (relative to runtime root).' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        required: ['lines', 'linesPerSec', 'file'],
        properties: {
          lines: { type: 'number' },
          linesPerSec: { type: 'number' },
          spanSec: { type: 'number' },
          bytes: { type: 'number' },
          file: { type: 'string' },
          first: { type: 'array', items: { type: 'string' } },
          last: { type: 'array', items: { type: 'string' } },
          error: { type: 'string' },
        },
      },
      render: (_args, value) => [{
        type: 'text',
        text: `<tap lines="${value.lines}" rate="${value.linesPerSec}/s" ` +
          `span="${value.spanSec}s" file="${value.file}">` +
          (value.first && value.first.length ? `\nfirst: ${value.first[0]}` : '') +
          (value.error ? `\nerror: ${value.error}` : '') + '</tap>',
      }],
    },
    isConcurrencySafe: () => false,
    async execute(args) {
      const seconds = Math.max(1, Math.min(60, Number(args?.seconds) || 5));
      const argv = ['tap', '--seconds', String(seconds)];
      const scene = String(args?.scene ?? '').trim();
      const com = String(args?.com ?? '').trim();
      if (scene) argv.push('--scene', scene);
      if (com) argv.push('--com', com);
      if (!scene && !com) throw new Error('scene 或 com 至少给一个');
      const out = String(args?.out ?? '').trim();
      if (out) argv.push('--out', out);
      const data = await runCli(argv, { timeoutMs: seconds * 1000 + 15000 });
      return {
        lines: Number(data.lines || 0),
        linesPerSec: Number(data.lines_per_sec || 0),
        spanSec: Number(data.span_s || 0),
        bytes: Number(data.bytes || 0),
        file: String(data.file || ''),
        first: Array.isArray(data.first) ? data.first : [],
        last: Array.isArray(data.last) ? data.last : [],
        error: data.error ? String(data.error) : undefined,
      };
    },
  });
}
