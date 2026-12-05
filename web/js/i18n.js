/* 语言试点（2026-12-05）：只翻译带 data-i18n 的静态标签 —— 用来"看看英文什么样子"。
 * 真正的全量 i18n（含运行时拼的文案）工作量大，列进待办，不在这里假装做完。
 */
const DICT = {
  zh: {
    tabSerial: '串口收发',
    tabAI: 'AI 协作',
    timeline: '状态轨道',
    history: '载入历史',
    clear: '清空',
    send: '发送',
    theme: '🎨 外观设置',
    other: '⚙ 其他设置',
  },
  en: {
    tabSerial: 'Console',
    tabAI: 'AI Board',
    timeline: 'Status',
    history: 'History',
    clear: 'Clear',
    send: 'Send',
    theme: '🎨 Appearance',
    other: '⚙ Settings',
  },
};

const KEY = 'whale.lang';

function current() {
  try {
    return localStorage.getItem(KEY) === 'en' ? 'en' : 'zh';
  } catch (e) {
    return 'zh';
  }
}

function apply(lang) {
  const table = DICT[lang === 'en' ? 'en' : 'zh'];
  document.querySelectorAll('[data-i18n]').forEach(function (node) {
    const key = node.getAttribute('data-i18n');
    const text = table[key];
    if (text) node.textContent = text;
  });
  document.documentElement.lang = lang === 'en' ? 'en' : 'zh-CN';
}

export function setLang(lang) {
  const value = lang === 'en' ? 'en' : 'zh';
  try { localStorage.setItem(KEY, value); } catch (e) {}
  apply(value);
}

export function initI18n() {
  apply(current());
  return current();
}

export function getLang() {
  return current();
}
