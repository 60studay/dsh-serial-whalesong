/* 鲸歌工具层 · 知识检索（serial_kb_search）。
 *
 * 什么时候用：想知道"这条规矩/这个坑以前写在哪儿"，
 * 别把整份文档读一遍 —— 先搜，只读命中那一小段。
 *
 * 只读：不动设备、不写文件、不改状态。
 */
export function register({ register, runCli }) {
  register({
    name: 'serial_kb_search',
    description:
      'Search this project local docs (team notes, requirements, scene protocol.md) for keywords ' +
      'and get back file + line + the matching line. Read-only. ' +
      'Use it before reading a whole document: ask "where did we write X", then read only that part.',
    parameters: {
      query: { type: 'string', description: 'Keywords, space separated.' },
      limit: { type: 'number', description: 'Max hits (default 8).' },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        required: ['query', 'count', 'hits'],
        properties: {
          query: { type: 'string' },
          count: { type: 'number' },
          hits: {
            type: 'array',
            items: {
              type: 'object',
              properties: {
                file: { type: 'string' },
                line: { type: 'number' },
                text: { type: 'string' },
                score: { type: 'number' },
              },
            },
          },
        },
      },
      render: (_args, value) => [{
        type: 'text',
        text: value.count
          ? value.hits.map((hit) => `${hit.file}:${hit.line}  ${hit.text}`).join('\n')
          : `<kb query="${value.query}" hits="0"/>`,
      }],
    },
    isConcurrencySafe: () => true,
    async execute(args) {
      const query = String(args?.query ?? '').trim();
      if (!query) throw new Error('query 不能为空');
      const limit = Math.max(1, Math.min(30, Math.trunc(Number(args?.limit) || 8)));
      const data = await runCli(['kb', '--query', query, '--limit', String(limit)]);
      return {
        query,
        count: Number(data.count || 0),
        hits: Array.isArray(data.hits) ? data.hits : [],
      };
    },
  });
}
