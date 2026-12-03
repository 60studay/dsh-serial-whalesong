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
  // B73：底部「AI 说话 / 叫醒谁 / 值守」那一栏的可拖高度
  if (layout.hintH) {
    root.style.setProperty('--hint-h', layout.hintH + 'px');
    root.style.setProperty('--hint-overflow', 'auto');
  } else {
    root.style.removeProperty('--hint-h');
    root.style.removeProperty('--hint-overflow');
  }
  // B73：只有"拖过"才切换到"对话框吃掉高度"的布局；默认保持原样
  document.body.classList.toggle('hint-resized', Boolean(layout.hintH));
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
function applySidebar() {
  var hidden = (layout.sideHidden !== undefined)
    ? !!layout.sideHidden
    : (window.innerWidth < 900);
  $('sidebar').classList.toggle('collapsed', hidden);
  var btn = $('sidebarToggle');
  btn.textContent = hidden ? '▸ 设置' : '◂ 收起';
  btn.setAttribute('aria-expanded', hidden ? 'false' : 'true');
  btn.title = hidden ? '展开设置栏' : '收起设置栏';
}

$('sidebarToggle').addEventListener('click', function () {
  layout.sideHidden = !$('sidebar').classList.contains('collapsed');
  saveLayout(layout);
  applySidebar();
});

applySidebar();
window.addEventListener('resize', function () {
  // 只在用户从没手动选过的时候，跟着窗口宽度自动收/放
  if (layout.sideHidden === undefined) applySidebar();
});

/* B73：底部那一栏的拖拽（44px ~ 40vh；松手记住，双击复位） */
var HINT_MIN = 44;
bindSplitter($('hintSplit'), function (e) {
  // 最小高度 = 底行（值守/叫醒谁）整行高度 + 一行对话框 —— 底行永远不被裁掉
  var foot = document.querySelector('.hint-foot');
  var footH = foot ? Math.round(foot.getBoundingClientRect().height) : 26;
  var minH = Math.max(HINT_MIN, footH + 62);
  var maxH = Math.max(minH, Math.round(window.innerHeight * 0.40));
  var height = Math.round(window.innerHeight - e.clientY);
  height = Math.max(minH, Math.min(maxH, height));
  layout.hintH = height;
  applyLayout(layout);
}, function () {
  layout.hintH = 0;
  applyLayout(layout);
  saveLayout(layout);
});
