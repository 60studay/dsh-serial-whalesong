/* 1.100 人机传话：serial_say / serial_notes。
 *
 * 为什么单独一个文件：`tools/serial.js` 已经 600+ 行，逼近硬上限（自检会报余量不足）；
 * 传话和串口收发是两件事（**它绝不走串口**），边界干净。
 */

export function register(ctx) {
  const { register, runCli, sceneParam } = ctx;

  // ── serial_say ────────────────────────────────────────────────────────────
  register({
    name: 'serial_say',
    description:
          'Say one line to the HUMAN (this never touches the serial port).\nUse it to narrate what you are about to do while a test is running.',
    parameters: {
      scene: sceneParam,
      text: { type: 'string', required: true, description: 'What to tell the human (one line).' },
      need: {
        type: 'string',
        enum: ['info', 'action'],
        description: 'info (default) = just narrate; action = the human must do something (page beeps, highlights the line, asks for a 已完成 click).',
      },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        required: ['scene', 'seq', 'text'],
        properties: {
          scene: { type: 'string' },
          seq: { type: 'integer' },
          text: { type: 'string' },
          ts: { type: 'number' },
        },
      },
      render: (_args, value) => [{
        type: 'text',
        text: [`<scene>${value.scene}</scene>`, `<said seq="${value.seq}">`, value.text, '</said>']
          .join('\n'),
      }],
    },
    isConcurrencySafe: () => true,
    async execute(args) {
      const scene = String(args?.scene ?? '').trim();
      const text = String(args?.text ?? '').trim();
      if (!scene) throw new Error('scene 要给：传话是按场景存的');
      if (!text) throw new Error('text 不能为空');
      const need = String(args?.need ?? 'info').trim() === 'action' ? 'action' : 'info';
      const out = await runCli(['say', '--scene', scene, '--text', text, '--need', need]);
      const note = out.note ?? {};
      return { scene, seq: Number(note.seq) || 0, text: note.text ?? text, ts: Number(note.ts) || 0 };
    },
  });

  // ── serial_notes ──────────────────────────────────────────────────────────
  register({
    name: 'serial_notes',
    description:
          'Read what the human typed for you (this never touches the serial port).\nUse it once per turn during a long test; pass `since` to get only new lines.',
    parameters: {
      scene: sceneParam,
      since: { type: 'integer', description: 'Only return notes with seq > this (default 0).' },
      target: {
        type: 'string',
        description: 'Filter by audience: "ai" = for you, "human" = notes meant for humans.',
      },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        required: ['scene', 'count', 'lastSeq'],
        properties: {
          scene: { type: 'string' },
          count: { type: 'integer' },
          lastSeq: { type: 'integer' },
          notes: {
            type: 'array',
            items: {
              type: 'object',
              additionalProperties: false,
              properties: {
                seq: { type: 'integer' },
                ts: { type: 'number' },
                actor: { type: 'string' },
                target: { type: 'string' },
                text: { type: 'string' },
              },
              required: ['seq', 'text'],
            },
          },
        },
      },
      render: (_args, value) => {
        if (!value.count) return [{ type: 'text', text: `（没有新的话，lastSeq=${value.lastSeq}）` }];
        const lines = value.notes.map((n) => `${n.seq}. [${n.actor}→${n.target}] ${n.text}`);
        return [{ type: 'text', text: lines.join('\n') + `\n（lastSeq=${value.lastSeq}）` }];
      },
    },
    isConcurrencySafe: () => true,
    async execute(args) {
      const scene = String(args?.scene ?? '').trim();
      if (!scene) throw new Error('scene 要给');
      const since = Number(args?.since) > 0 ? Number(args.since) : 0;
      const target = String(args?.target ?? '').trim();
      const argv = ['notes', '--scene', scene, '--since', String(since)];
      if (target) argv.push('--target', target);
      const out = await runCli(argv);
      return {
        scene,
        count: Number(out.count) || 0,
        lastSeq: Number(out.last_seq) || since,
        notes: (out.notes || []).map((n) => ({
          seq: Number(n.seq) || 0,
          ts: Number(n.ts) || 0,
          actor: String(n.actor || ''),
          target: String(n.target || ''),
          text: String(n.text || ''),
        })),
      };
    },
  });
}
