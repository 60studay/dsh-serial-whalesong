/* 鲸歌工具层 · 现场连收（serial_live）。摘要在 400 字符内，不给全文。 */
export function register({ register, runCli }) {
  register({
    name: 'serial_live',
    description:
      'Watch the port for N seconds and return a SHORT summary (<=400 chars): ' +
      'lines / lines-per-second / span, field-change summary, anomalies, first & last 3 lines. ' +
      'Reads the listener buffer first (does not hold the port). No full text — use serial_raw if you need bytes.',
    parameters: {
      channel: { type: 'string', description: 'Channel like COM7.' },
      seconds: { type: 'number', description: 'How long to watch (default 5, max 60).' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        required: ['text'],
        properties: {
          text: { type: 'string' },
          lines: { type: 'number' },
          lines_per_sec: { type: 'number' },
          span_s: { type: 'number' },
          anomalies: { type: 'array', items: { type: 'string' } },
        },
      },
      render: (_a, v) => [{ type: 'text', text: `<live lines="${v.lines || 0}">\n${v.text || ''}</live>` }],
    },
    isConcurrencySafe: () => true,
    async execute(args) {
      const argv = ['live', '--channel', String(args?.channel ?? '').trim(),
        '--seconds', String(Math.max(1, Math.min(60, Number(args?.seconds) || 5)))];
      const data = await runCli(argv, { timeoutMs: 90000 });
      return { text: String(data.text || ''), lines: Number(data.lines || 0),
        lines_per_sec: Number(data.lines_per_sec || 0), span_s: Number(data.span_s || 0),
        anomalies: Array.isArray(data.anomalies) ? data.anomalies : [] };
    },
  });
}
