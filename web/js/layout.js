/* 鲸歌前端 · 布局与主题（R2b 从 app.js 搬出来，纯搬移）。
 * 配色（跟随/深/亮）、两条拖拽条、输入框自动增高 —— 都只跟"怎么看"有关，
 * 不碰串口也不碰规则，所以能第一个拆出来。
 */

import { $ } from './core.js';

/** 输入框随内容长高，最多 40vh（CSS 里也有 max-height 兜底）。 */
export function autoGrow() {
  var box = $('cmd');
  box.style.height = 'auto';
  var limit = Math.round(window.innerHeight * 0.4);
  box.style.height = Math.min(box.scrollHeight, limit) + 'px';
}


/* ── 主题（一个图标循环切换）──────────────────────────────
 *  用户："占 3 个栏的位置还是太大了，可以改成一个图标，
 *        先是太阳，点一下变成月亮，再点一下变成自动"。
 *  图标用纯字符而不是 emoji：emoji 带变体选择符，不同系统渲染差别大。
 */
var THEME_KEY = 'whale.theme';
var THEME_ORDER = ['light', 'dark', 'auto'];
var THEME_ICON = { light: '☀', dark: '☾', auto: '◐' };
var THEME_NAME = { light: '亮色', dark: '深色', auto: '跟随系统' };

function applyTheme(theme) {
  var name = THEME_ORDER.indexOf(theme) >= 0 ? theme : 'auto';
  var html = document.documentElement;
  if (name === 'dark' || name === 'light') html.setAttribute('data-theme', name);
  else html.removeAttribute('data-theme');
  var icon = $('themeIcon');
  if (icon) icon.textContent = THEME_ICON[name];
  var btn = $('themeBtn');
  if (btn) {
    // 只有图标没有文字：title 和 aria-label 都写**当前**状态，
    // 否则用户记不住这个符号现在代表什么。
    btn.title = '配色：' + THEME_NAME[name] + '（点击切换）';
    btn.setAttribute('aria-label', '配色：' + THEME_NAME[name] + '，点击切换');
  }
}

$('themeBtn').addEventListener('click', function () {
  var cur = 'auto';
  try { cur = localStorage.getItem(THEME_KEY) || 'auto'; } catch (e) { /* 忽略 */ }
  var next = THEME_ORDER[(THEME_ORDER.indexOf(cur) + 1) % THEME_ORDER.length];
  applyTheme(next);
  try { localStorage.setItem(THEME_KEY, next); } catch (e) { /* 隐私模式忽略 */ }
});

var savedTheme = 'auto';
try { savedTheme = localStorage.getItem(THEME_KEY) || 'auto'; } catch (e) { /* 忽略 */ }
applyTheme(savedTheme);

/* ── 可拖动布局 ──────────────────────────────────────────
 *  用户从第一天就想要这个："侧边栏和下边栏不能自由拖动改变大小"。
 *  自己写（不引 split.js）：项目零依赖，两条分隔线不值一个库。
 *  尺寸存 localStorage，否则刷新就还原，等于没做；双击恢复默认。
 */
var LAYOUT_KEY = 'whale.layout';
var SIDEW_MIN = 180, SIDEW_MAX = 620;
var INPUT_MIN = 38, INPUT_MAX = 400;

function readLayout() {
  try { return JSON.parse(localStorage.getItem(LAYOUT_KEY) || '{}') || {}; }
  catch (e) { return {}; }
}

function saveLayout(next) {
  try { localStorage.setItem(LAYOUT_KEY, JSON.stringify(next)); } catch (e) { /* 忽略 */ }
}

function applyLayout(layout) {
  var root = document.documentElement;
  if (layout.sidew) root.style.setProperty('--sidew', layout.sidew + 'px');
  else root.style.removeProperty('--sidew');
  if (layout.inputH) root.style.setProperty('--input-h', layout.inputH + 'px');
  else root.style.removeProperty('--input-h');
  // B73：底部那栏的可拖高度（只在拖过之后才生效）
  if (layout.hintH) root.style.setProperty('--hint-h', layout.hintH + 'px');
  else root.style.removeProperty('--hint-h');
  document.body.classList.toggle('hint-resized', Boolean(layout.hintH));
  // B73：超过 110px 切成“对话占整横 + 功能右下角”的高态
  document.body.classList.toggle('hint-tall', Number(layout.hintH) >= 110);
  autoGrow();
}

function bindSplitter(el, onDrag, onReset) {
  el.addEventListener('mousedown', function (e) {
    e.preventDefault();
    el.classList.add('dragging');
    document.body.classList.add('dragging');
    function move(ev) { onDrag(ev); }
    function up() {
      el.classList.remove('dragging');
      document.body.classList.remove('dragging');
      document.removeEventListener('mousemove', move);
      document.removeEventListener('mouseup', up);
    }
    document.addEventListener('mousemove', move);
    document.addEventListener('mouseup', up);
  });
  el.addEventListener('dblclick', onReset);
}

var layout = readLayout();
applyLayout(layout);

bindSplitter($('vsplit'), function (e) {
  // 侧边栏在右边：拖到哪儿，宽度就是"窗口右边到鼠标"的距离
  var width = Math.round(window.innerWidth - e.clientX);
  width = Math.max(SIDEW_MIN, Math.min(SIDEW_MAX, width));
  layout.sidew = width;
  applyLayout(layout);
}, function () {
  layout.sidew = 0;
  applyLayout(layout);
  saveLayout(layout);
});

bindSplitter($('hsplit'), function (e) {
  // 往上拖 = 输入框变高
  var composerTop = $('cmd').getBoundingClientRect().bottom;
  var height = Math.round(composerTop - e.clientY);
  height = Math.max(INPUT_MIN, Math.min(INPUT_MAX, height));
  layout.inputH = height;
  applyLayout(layout);
}, function () {
  layout.inputH = 0;
  applyLayout(layout);
  saveLayout(layout);
});

document.addEventListener('mouseup', function () {
  if (layout) saveLayout(layout);
});

/* ── 侧边栏收起/展开（1.25）──────────────────────────────
 *  为什么放在 layout 层：它是布局，不是"设置项"，和规则/串口无关。
 *  三条规则（用户 17:40 提的"构想"，对面给的判据）：
 *    1. 收起的**状态要记住**（刷新/重启回来还是收起的），存进 whale.layout
 *    2. **窄屏默认收起**（<900px）：小窗口里那 258px 太金贵
 *    3. 用户手动点过就以用户为准，不再被"窄屏默认"覆盖
 */
var sidebarPulsed = false;      // 只提示一次，resize 引起的收放不再闪
function pulseSidebarToggle() {
  if (sidebarPulsed) return;
  sidebarPulsed = true;
  try {
    if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    var btn = $('sidebarToggle');
    if (!btn) return;
    btn.classList.remove('pulse-hint');
    void btn.offsetWidth;               // 强制重排，动画能重放
    btn.classList.add('pulse-hint');
    setTimeout(function () { btn.classList.remove('pulse-hint'); }, 1600);
  } catch (err) { /* 动不了就不闪 */ }
}

function applySidebar(initial) {
  var defaulted = layout.sideHidden === undefined;   // 系统默认收的（不是用户自己点的）
  var hidden = defaulted ? (window.innerWidth < 900) : !!layout.sideHidden;
  $('sidebar').classList.toggle('collapsed', hidden);
  var btn = $('sidebarToggle');
  btn.textContent = hidden ? '▸ 设置' : '◂ 收起';
  btn.setAttribute('aria-expanded', hidden ? 'false' : 'true');
  btn.title = hidden ? '展开设置栏' : '收起设置栏';
  // H27：默认收起把设置藏起来时，让按钮闪两下提示位置（只本次加载一次）
  if (initial && hidden && defaulted) pulseSidebarToggle();
}

$('sidebarToggle').addEventListener('click', function () {
  layout.sideHidden = !$('sidebar').classList.contains('collapsed');
  saveLayout(layout);
  applySidebar(false);
});

applySidebar(true);
window.addEventListener('resize', function () {
  // 只在用户从没手动选过的时候，跟着窗口宽度自动收/放
  if (layout.sideHidden === undefined) applySidebar(false);
});

/* B73：底部「AI 说话 / 叫醒谁 / 值守」那一栏的高度拖动（可收到很矮，双击复原） */
bindSplitter($('hintSplit'), function (e) {
  // 下限 62px = 正好两行对话框；上限 40vh
  var maxH = Math.max(62, Math.round(window.innerHeight * 0.40));
  var height = Math.round(window.innerHeight - e.clientY);
  layout.hintH = Math.max(62, Math.min(maxH, height));
  applyLayout(layout);
}, function () {
  layout.hintH = 0;
  applyLayout(layout);
  saveLayout(layout);
});
