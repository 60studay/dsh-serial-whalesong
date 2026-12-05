/* 语言（2026-12-05 试点扩展）：把顶栏 / 侧栏 / 底栏 / 弹窗里的**静态中文**整句换成英文。
 * 做法：遍历这些容器里的文本节点，命中字典就替换；切回中文时用 WeakMap 还原原文。
 * 不做：运行时拼出来的文案（状态、告警、错误、hint 长句）—— 那些要全量 t() 化，已列待办。
 */
const BRAND_EN = 'WhaleSong';   // 想换名字只改这一处

const MAP = {
  '串口设置': 'Serial',
  '串口': 'Port',
  '波特率': 'Baud',
  'AI 自动选择': 'Auto-detect',
  '场景配置': 'Scenes',
  '命令面板': 'Command palette',
  '显示模式': 'Display',
  '文字': 'Text',
  '十六进制': 'Hex',
  '编码': 'Encoding',
  '自动（先 UTF-8，失败才退 GBK）': 'Auto (UTF-8, fallback GBK)',
  '连接模式': 'Mode',
  '轻模式': 'Light',
  '监视': 'Watch',
  '轻模式（不占口）': 'Light (no lock)',
  '定时发送': 'Timed send',
  '命令': 'Command',
  '间隔 (ms)': 'Interval (ms)',
  '异常判定': 'Rules',
  '判定来源': 'Source',
  '仅定时轮询': 'Timed polls',
  '仅手动命令': 'Manual only',
  '全部': 'All',
  '规则': 'Rules',
  '+ 添加规则': '+ Add rule',
  '自动命令白名单（逗号分隔）': 'Auto commands (comma)',
  '外观设置': 'Appearance',
  '其他设置': 'Settings',
  '⚙ 其他设置': '⚙ Settings',
  '没写死口号也能用；选过的只存运行期状态（重启仍在），不改 config.json。':
    'No hard-coded port needed; selections are runtime-only (survive restart) and do not touch config.json.',
  '场景配置 = 这个设备用哪个口、多少波特率、发什么命令、回什么算正常。不启用也能用：直接选端口 + 波特率发。':
    'Scene = which port, baud, command, and what a healthy reply looks like. Optional: you can just pick a port and send.',
  '点输入框时弹出该场景的命令列表（可增量过滤、双击直发）。 关掉后输入框就是普通输入框，不会自动弹层。':
    'Click the input to pop the scene command list (type to filter, double-click to send). Turn off for a plain input.',
  '十六进制模式下输入也按 hex 解析（如 AA 55 01）':
    'In Hex mode, input is parsed as hex too (e.g. AA 55 01)',
  '文字模式下收发都按这个编码；十六进制模式不受影响':
    'Text mode uses this encoding both ways; Hex mode is unaffected.',
  '轻模式不占口，可与 AI、串口助手共存；监视模式占口但能看连续数据流。':
    'Light mode holds no port lock (works alongside AI / your serial tool). Watch mode locks the port but streams data.',
  '按间隔自动发一条命令，与「异常判定」互不影响':
    'Sends one command on an interval; independent of Rules.',
  '收到数据时按规则检查，出错只记日志，不影响收发':
    'Checks data against rules when received; errors are logged only.',
  '规则保存在场景 config.json；规则出错只记日志，不影响收发':
    'Rules live in the scene config.json; rule errors are logged only.',
  '白名单为空 = 禁止一切自动命令。': 'Empty whitelist = all auto commands blocked.',
  '退出会停服务并关闭串口，之后网页无法访问。':
    'Quitting stops the service and closes the port; this page will stop working.',
  '— 未启用': '— not enabled',
  '该场景的查询命令': 'Query command for this scene',
  '改': 'Edit',
  '如：R, X, Z': 'e.g. R, X, Z',
  '观测：—': 'Watch: —',
  '外观': 'Appearance',
  '只改这一台的样子；「恢复默认」一键回原样。': 'Affects this machine only; Restore default resets everything.',
  '背景图（整页）': 'Background image (full page)',
  'https://…（留空 = 不铺）': 'https://… (empty = none)',
  '选图…': 'Choose…',
  '裁剪…': 'Crop…',
  '背景图浓度 （0 = 看不见图，100 = 图最清楚）': 'Image opacity (0 = hidden, 100 = clearest)',
  '文字颜色': 'Text color',
  '用默认': 'Use default',
  '面板不透明度 （0 = 全透明，100 = 实心）': 'Panel opacity (0 = transparent, 100 = solid)',
  '状态轨道：颜色 / 不透明度': 'Status strip: color / opacity',
  '跟随': 'Follow',
  '串口收发窗口：颜色 / 不透明度': 'Console: color / opacity',
  '输入指令窗口：颜色 / 不透明度': 'Composer: color / opacity',
  '三个窗口不碰就跟随上面的统一设置；单独调过之后想回到跟随，点那个「跟随」。':
    'Leave these alone to follow the global setting; per-window values can be reset with Follow.',
  '侧栏背景图': 'Sidebar background',
  '侧栏底色 / 不透明度': 'Sidebar color / opacity',
  '主色': 'Accent color',
  '恢复默认': 'Restore default',
  '关闭': 'Close',
  '应用': 'Apply',
  '你': 'You',
  '（较早）': ' (earlier)',
  '取消': 'Cancel',
  '保存': 'Save',
  '清空读取预算': 'Clear budget',
  '立即清理': 'Prune now',
  '删除外观图片': 'Remove background',
  '原始数据上限（MB，默认 100）': 'Raw data cap (MB, default 100)',
  '常驻监听（一直听串口，默认关）': 'Always listen (off by default)',
  '开启': 'On',

  '串口收发内容会显示在这里…': 'Serial output appears here…',
  '这句话发给谁': 'Who gets this',
  '值守多少分钟（中途有人说话不会重置总时长）': 'Guard minutes (talking does not reset the total)',
  '切换当前场景（停监听/补采后按新场景重开）': 'Switch scene (stops listen/polls, then reopens)',

  '暂停并释放串口': 'Release port',
  '彻底退出': 'Quit',
  '串口收发': 'Console',
  'AI 协作': 'AI Board',
  '状态轨道': 'Status',
  '载入历史': 'History',
  '清空': 'Clear',
  '发送': 'Send',
  '人工': 'Human',
  'AI 托管': 'AI',
  '控制权': 'Control',
  '设备': 'Device',
  '发给 AI': 'To AI',
  '注释': 'Note',
  '叫醒谁': 'Wake list',
  '给 AI 说一句，回车发送（不会走串口）': 'Say something to the AI; Enter sends (no serial)',
  '记一笔（只有人看得到，不走串口）': 'Leave a note (humans only; no serial)',
  '十六进制，如 AA 55 01 00，回车发送': 'Hex, e.g. AA 55 01 00; Enter sends',
  '输入指令后回车发送': 'Type a command, Enter sends',
  '输入指令，回车发送（Shift+回车换行）': 'Type a command; Enter sends (Shift+Enter = newline)',
  '显示本页面': 'This page',
  '显示全部': 'All sources',
  '值守': 'Guard',
  '续时': 'Extend',
  '立即结束值守': 'Stop guard',
  '恢复占用': 'Resume port',
  '开始值守': 'Start guard',
  '暂停并释放串口': 'Release port',
  '网页仍可用，只是把串口让给串口助手。': 'Page stays usable; the port goes to your serial tool.',
  '这里是你和我的对话：我发给你的话、带选项的问题都会出现在这里。':
    'This is our chat: what I send you and questions with options appear here.',

  '分钟': 'min',
  '续时': 'Extend',
  '立即结束值守': 'Stop guard',
  '叫醒谁': 'Wake who',
  '收起': 'Collapse',
  'AI 正在看': 'AI watching',
  '这里是你和我的对话：我发给你的话、带选项的问题都会出现在这里。':
    'This is our chat: what I send you and questions with options appear here.',
  '人工控制：AI 不能发命令，你可以直接用串口助手':
    'Human control: the AI cannot send; you can use the port directly.',
};

const norm = function (value) { return String(value || '').replace(/\s+/g, ''); };
const MAP_NORM = Object.create(null);
Object.keys(MAP).forEach(function (key) { MAP_NORM[norm(key)] = MAP[key]; });

const KEY = 'whale.lang';
const BRAND = { zh: BRAND_EN, en: BRAND_EN };   // 品牌名中英一致：WhaleSong
const original = new WeakMap();
const CONTAINERS = ['header', 'aside', '#tabs', '#timeline', '.tl-head', '.composer', '#guardBox', '#console',
                    '#themeModal', '#otherModal', '.hint-rows'];

function current() {
  try { return localStorage.getItem(KEY) === 'en' ? 'en' : 'zh'; } catch (e) { return 'zh'; }
}

function walk(root, fn) {
  const nodes = [];
  const kids = root.childNodes || [];
  for (let i = 0; i < kids.length; i += 1) {
    const node = kids[i];
    if (node.nodeType === 3) nodes.push(node);
    else if (node.nodeType === 1 && !['SCRIPT', 'STYLE', 'OPTION', 'TEXTAREA'].includes(node.tagName)) {
      nodes.push(...[]);
      walk(node, fn);
    }
  }
  nodes.forEach(fn);
}

function translate(root) {
  walk(root, function (node) {
    const raw = node.nodeValue;
    const text = raw.trim();
    if (!text) return;
    if (!original.has(node)) original.set(node, raw);
    if (current() === 'en') {
      let hit = MAP[text] || MAP_NORM[norm(text)];
      if (!hit) {
        // 长句常被 <b> 拆成多个文本节点：按"以某条词开头"兜底匹配
        const keys = Object.keys(MAP).filter(function (k) { return k.length >= 8; });
        const key = keys.find(function (k) {
          return text.indexOf(k) === 0 || norm(text).indexOf(norm(k)) === 0;
        });
        if (key) {
          node.nodeValue = raw.replace(key, MAP[key]);
          return;
        }
      }
      if (hit) node.nodeValue = raw.replace(text, hit);
    } else {
      const before = original.get(node);
      if (before !== undefined) node.nodeValue = before;
    }
  });
}

function applyBrand() {
  const node = document.getElementById('brandName');
  if (node) node.textContent = BRAND[current()];
  const tip = current() === 'zh' ? '鲸歌（WhaleSong）' : 'WhaleSong';
  if (node) node.setAttribute('title', tip);
  const titleNode = document.getElementById('brandName');
  if (titleNode && titleNode.parentElement) titleNode.parentElement.setAttribute('title', tip);
  const mark = document.querySelector('.brand-mark');
  if (mark) mark.setAttribute('aria-label', current() === 'zh' ? '鲸歌（WhaleSong）' : 'WhaleSong');
  document.title = BRAND[current()];
}

function applyRootAttrs(root) {
  if (!root || !root.getAttribute) return;
  ['placeholder', 'aria-label', 'title'].forEach(function (attr) {
    const raw = root.getAttribute(attr);
    if (!raw) return;
    if (!original.has(root)) original.set(root, raw);
    const hit = MAP[String(raw).trim()];
    if (hit) root.setAttribute(attr, current() === 'en' ? hit : original.get(root));
  });
}

export function applyLang() {
  applyBrand();
  CONTAINERS.forEach(function (sel) {
    document.querySelectorAll(sel).forEach(function (root) {
      applyRootAttrs(root);
      translate(root);
      root.querySelectorAll('[aria-label], [title]').forEach(function (node) {
        const attr = node.hasAttribute('aria-label') ? 'aria-label' : 'title';
        const text = node.getAttribute(attr);
        if (!original.has(node)) original.set(node, text);
        const hit = MAP[text.trim()];
        if (!hit) return;
        node.setAttribute(attr, current() === 'en' ? hit : original.get(node));
      });
      root.querySelectorAll('[placeholder]').forEach(function (node) {
        const text = node.getAttribute('placeholder');
        if (!original.has(node)) original.set(node, text);
        const hit = MAP[text.trim()];
        if (!hit) return;
        node.setAttribute('placeholder', current() === 'en' ? hit : original.get(node));
      });
      root.querySelectorAll('option').forEach(function (opt) {
        const text = opt.textContent.trim();
        const hit = MAP[text];
        if (!hit) return;
        if (!original.has(opt)) original.set(opt, opt.textContent);
        opt.textContent = current() === 'en' ? hit : original.get(opt);
      });
    });
  });
  document.documentElement.lang = current() === 'en' ? 'en' : 'zh-CN';
}

export function setLang(lang) {
  try { localStorage.setItem(KEY, lang === 'en' ? 'en' : 'zh'); } catch (e) {}
  applyLang();
}

export function initI18n() {
  applyLang();
  return current();
}

export function trRuntime(text) {
  if (current() !== 'en') return text;
  const source = String(text || '');
  const exact = MAP[source.trim()];
  if (exact) return exact;
  let out = source;
  Object.keys(MAP).sort(function (a, b) { return b.length - a.length; }).forEach(function (key) {
    if (out.indexOf(key) >= 0) out = out.split(key).join(MAP[key]);
  });
  return out;
}

export function tr(text) {
  const hit = MAP[String(text || '').trim()];
  return hit && current() === 'en' ? hit : text;
}

export function getLang() {
  return current();
}
