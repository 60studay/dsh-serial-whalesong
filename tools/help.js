/* 鲸歌工具层 · 两段式速查（H29-b）
 *
 * serial_help()               -> 索引（从 ctx.catalog 生成，≤BUDGET 字符）
 * serial_help({query:"ladder"} or {tool:"serial_ladder"})
 *                             -> 该工具：用途 / 参数 / 示例 / 常见坑
 * serial_help({group:"读数据"}) -> 该组索引 + 每个工具一句话
 *
 * 硬约束：索引**不手写**，工具注册时由 index.js 收集 ctx.catalog；
 * 新增工具即使 help.js 不改，也会自动出现在「其它」组里。
 */
const BUDGET = 480;

const GROUPS = [
  ['第一次用', ['serial_list', 'serial_info', 'serial_help']],
  ['读数据', ['serial_read', 'serial_status', 'serial_live', 'serial_tap', 'serial_raw',
    'serial_events', 'serial_segments', 'serial_ladder', 'serial_index', 'serial_kb_search']],
  ['发命令', ['serial_send', 'serial_seq', 'serial_loopback', 'serial_probe']],
  ['场景', ['serial_scene_check', 'serial_scene_create', 'serial_scene_set',
    'serial_scene_suggest', 'serial_scene_decline']],
  ['口子与窗口', ['serial_web', 'serial_daemon', 'serial_guard', 'serial_wait',
    'serial_say', 'serial_notes', 'serial_diff', 'serial_clock', 'serial_control',
    'serial_close', 'serial_watch']],
];

const EXAMPLES = {
  serial_list: ['serial_list({})', 'serial_list({ scene: "示例设备" })'],
  serial_send: ['serial_send({ scene: "示例设备", command: "ATI" })',
    'serial_send({ com: "COM7", baud: 115200, command: "AT", wait: true })'],
  serial_read: ['serial_read({ scene: "示例设备", lines: 20 })'],
  serial_ladder: ['serial_ladder({ scene: "示例设备", question: "刚才那 5 秒发生了什么", fromMs: 0, toMs: 0 })',
    'serial_ladder({ scene: "示例设备", question: "为什么超时", fromMs: 1796700000000, toMs: 1796700060000 })'],
  serial_raw: ['serial_raw({ channel: "COM7", fromMs: 0, toMs: 0, limit: 50 })'],
  serial_live: ['serial_live({ channel: "COM7", seconds: 5 })'],
  serial_clock: ['serial_clock({ scene: "示例设备", command: "AT", count: 5 })'],
  serial_diff: ['serial_diff({ scene: "示例设备", command: "P" })'],
  serial_kb_search: ['serial_kb_search({ query: "ack_pattern 超时" })'],
  serial_seq: ['serial_seq({ scene: "示例设备", commands: "A|W 1 2|X" })'],
  serial_web: ['serial_web({ scene: "示例设备", action: "open" })'],
  serial_guard: ['serial_guard({ action: "start", scene: "示例设备", minutes: 5, note: "按住 BOOT 再回复" })'],
  serial_say: ['serial_say({ scene: "示例设备", text: "请按住 BOOT", need: "action" })'],
  serial_scene_check: ['serial_scene_check({ scene: "示例设备" })'],
};

const PITFALLS = {
  serial_ladder: ['max_error_ms 很大时不要拿它算速率', 'fromMs/toMs 用 epoch 毫秒，0 表示今天/现在'],
  serial_raw: ['录制默认关闭；返回空通常不是坏了，而是没开录制或窗口里真的没数据'],
  serial_live: ['只看摘要；要原文用 serial_raw，要索引先用 serial_ladder'],
  serial_clock: ['次数越多越慢；N=5 起步，别拿它测长命令'],
  serial_diff: ['第一次调用没有“上次”，会提示无法比较', '字段解析依赖场景 commands 的 parse'],
  serial_guard: ['值守中不要结束回合；回人话用 serial_wait', '硬件没接好不要 start'],
  serial_say: ['只对人说话，绝不走串口；会进 notes 等用户回'],
  serial_send: ['回包为空先看 ack_pattern 和波特率', '危险命令要 --yes/confirm，不要绕过'],
  serial_seq: ['命令里别带 |，它是分隔符', '逐条结果看每行 summary'],
  serial_web: ['同一时间只允许一个页面；先 status 再 open'],
  serial_scene_check: ['它只读诊断，不会改配置'],
};

const strip = (name) => String(name || '').replace(/^serial_/, '');
const byName = (catalog, name) => catalog.find((item) => item.name === name)
  || catalog.find((item) => item.name === 'serial_' + name);

function groupOf(name) {
  for (const [title, names] of GROUPS) {
    if (names.includes(name)) return title;
  }
  return '其它';
}

function buildIndex(catalog, onlyGroup) {
  const lines = [];
  const order = GROUPS.map(([title]) => title).concat(['其它']);
  for (const title of order) {
    if (onlyGroup && title !== onlyGroup) continue;
    const names = catalog.filter((item) => groupOf(item.name) === title)
      .map((item) => strip(item.name));
    if (!names.length) continue;
    lines.push(title + ': ' + names.join(' '));
  }
  let text = '鲸歌工具索引（' + catalog.length + ' 个）\n'
    + '明细：serial_help({query:"名字"})；分组：{group:"读数据"}\n' + lines.join('\n');
  if (text.length > BUDGET) {
    text = text.slice(0, BUDGET - 40) + '\n…（超预算，用 query 看单个工具）';
  }
  return text;
}

function detail(catalog, item) {
  const lines = [item.name.replace(/^serial_/, 'serial_') + ' — ' + (item.description || '（无描述）')];
  const params = item.params || [];
  if (params.length) {
    lines.push('参数:');
    for (const param of params) {
      lines.push('  ' + param.name + (param.required ? '（必填）' : '')
        + ' ' + param.type + (param.desc ? '：' + param.desc : ''));
    }
  }
  const examples = EXAMPLES[item.name] || [item.name + '({ scene: "示例设备" })'];
  lines.push('示例:');
  for (const example of examples) lines.push('  ' + example);
  const pitfalls = PITFALLS[item.name];
  if (pitfalls && pitfalls.length) {
    lines.push('常见坑:');
    for (const pit of pitfalls) lines.push('  - ' + pit);
  }
  return lines.join('\n');
}

export function register({ register, sceneParam, catalog }) {
  register({
    name: 'serial_help',
    description: '先要索引；query/group 看细节。',
    parameters: {
      scene: { ...sceneParam, required: false },
      query: { type: 'string', description: '工具名（可省 serial_ 前缀）' },
      tool: { type: 'string', description: '同 query（兼容写法）' },
      group: { type: 'string', description: '分组名，如「读数据」' },
    },
    output: {
      schema: {
        type: 'object', additionalProperties: false, required: ['text'],
        properties: { text: { type: 'string' }, chars: { type: 'number' } },
      },
      render: (_a, v) => [{ type: 'text', text: String(v.text || '') }],
    },
    isConcurrencySafe: () => true,
    async execute(args) {
      const list = Array.isArray(catalog) && catalog.length ? catalog : [];
      if (!list.length) {
        const text = '暂时没有工具可索引（插件可能没注册完）。';
        return { text, chars: text.length };
      }
      const wanted = String((args && (args.query || args.tool)) || '').trim();
      const group = String((args && args.group) || '').trim();
      let text;
      if (wanted) {
        const item = byName(list, wanted);
        text = item ? detail(list, item) : '没找到工具：' + wanted
          + '\n可用的：' + list.map((entry) => strip(entry.name)).join(' ');
      } else if (group) {
        const index = buildIndex(list, group);
        const names = list.filter((item) => groupOf(item.name) === group);
        text = names.length ? index + '\n\n' + names.map((item) =>
          '· ' + strip(item.name) + '：' + (item.description || '')).join('\n') : index;
      } else {
        text = buildIndex(list);
      }
      return { text, chars: text.length };
    },
  });
}
