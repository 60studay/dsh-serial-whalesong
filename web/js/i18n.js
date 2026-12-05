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

const KEY = 'whale.lang';
const BRAND = { zh: '鲸歌', en: BRAND_EN };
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
      const hit = MAP[text];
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
  const mark = document.querySelector('.brand-mark');
  if (mark) mark.setAttribute('aria-label', BRAND[current()]);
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

export function tr(text) {
  const hit = MAP[String(text || '').trim()];
  return hit && current() === 'en' ? hit : text;
}

export function getLang() {
  return current();
}
