/* 1.95 陌生设备探测：`serial_probe`。
 *
 * 安全规矩（沿用 C8，别放宽）：
 *   · 默认**只静听 banner**，不发任何字节
 *   · 只有 `iKnowTheRisk: true` 才发只读探针（AT / V / ABCD / AA55）
 *   · 绝不发配置类命令（改波特率 / 清配对 / 复位）—— 那些在 dangers.py 里，这里一条不碰
 */

export function register(ctx) {
  const { register, runCli } = ctx;

  register({
    name: 'serial_probe',
    description:
      'Identify an UNKNOWN device on a port. By default it only LISTENS (sends nothing). ' +
      'With `iKnowTheRisk: true` it also tries read-only probes (AT / V / ABCD / AA55) across a ' +
      'baud-rate ladder and reports a structured verdict: at-device / echo-device / ' +
      'transparent-silent / no-device. It never sends configuration commands.',
    parameters: {
      com: { type: 'string', required: true, description: 'Port to probe, e.g. "COM10".' },
      seconds: { type: 'number', description: 'How long to listen for a banner (default 3).' },
      iKnowTheRisk: {
        type: 'boolean',
        description:
          'Allow the read-only probe table to be sent. Some devices may react badly to ' +
          'unexpected bytes — only set this when the port is safe to poke.',
      },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        required: ['device', 'verdict', 'responded', 'risky'],
        properties: {
          device: { type: 'string' },
          verdict: { type: 'string' },
          responded: { type: 'boolean' },
          risky: { type: 'boolean' },
          baudHit: { type: 'integer' },
          banner: { type: 'string' },
          reply: { type: 'string' },
          note: { type: 'string' },
          tried: { type: 'integer' },
          suggest: { type: 'array', items: { type: 'string' } },
        },
      },
      render: (_args, value) => {
        const lines = [
          `<device>${value.device}</device>`,
          `<verdict>${value.verdict}</verdict>`,
          `<responded>${value.responded ? 'yes' : 'no'}</responded>`,
        ];
        if (value.baudHit) lines.push(`<baud_hit>${value.baudHit}</baud_hit>`);
        if (value.banner) lines.push(`<banner>${value.banner}</banner>`);
        if (value.reply) lines.push(`<reply>${value.reply}</reply>`);
        if (value.note) lines.push(`<note>${value.note}</note>`);
        if (Array.isArray(value.suggest) && value.suggest.length) {
          lines.push(`<suggest>${value.suggest.join(' / ')}</suggest>`);
        }
        return [{ type: 'text', text: lines.join('\n') }];
      },
    },
    isConcurrencySafe: () => false,
    async execute(args) {
      const com = String(args?.com ?? '').trim();
      if (!com) throw new Error('com 要给：探测的是哪一个口');
      const argv = ['probe-novel', '--com', com];
      if (Number(args?.seconds) > 0) argv.push('--seconds', String(Number(args.seconds)));
      if (args?.iKnowTheRisk === true) argv.push('--i-know-the-risk');
      const out = await runCli(argv);
      return {
        device: out.device ?? com,
        verdict: String(out.verdict || ''),
        responded: Boolean(out.responded),
        risky: Boolean(out.risky),
        baudHit: Number(out.baud_hit) || 0,
        banner: String(out.banner || ''),
        reply: String(out.reply || ''),
        note: String(out.note || ''),
        tried: Array.isArray(out.tried) ? out.tried.length : 0,
        suggest: (out.suggest || []).map(String),
      };
    },
  });
}
