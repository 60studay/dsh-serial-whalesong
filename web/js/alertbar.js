/* 顶部告警条（12:10 从 app.js 搬出来：那边已顶到 700 行结构守卫）

要解决的是"一直闪"：
  ① 同类（同 rule + 同 reason）在 10 秒窗口内只**渲染一次**，只更新计数文本
     —— 反复 add('show')/remove('show') 就是用户看到的闪烁
  ② 静默 10 秒才收起；期间同类继续来只把计时器往后推
  ③ 连续命中 >=20 次（alerts.frequentHint）时，横幅里多一句"规则可能写错"
*/
import { alertKey, frequentHint, MERGE_WINDOW_MS } from './alerts.js';

const OPEN_TS = Date.now() / 1000;   // 页面打开时间（告警水位）
let shownKey = '';
let shownAt = 0;
let timer = null;

export function paintAlertBar(alerts, $) {
  const bar = $ && $('alertbar');
  if (!bar) return;
  const text = $('alertbarText');
  if (!alerts || !alerts.length) {
    bar.classList.remove('show');
    return;
  }
  // G2：只弹本次打开页面之后、且 notify 不为 false 的告警（历史告警不重播）
  const fresh = (alerts || []).filter(function (item) {
    return Number(item.ts || 0) > OPEN_TS - 1 && item.notify !== false;
  });
  const a = fresh[fresh.length - 1];
  if (!a) {
    bar.classList.remove('show');
    return;
  }
  const key = alertKey(a);
  const hint = frequentHint(a);
  if (text) {
    text.textContent = '⚠ ' + (a.time || '') + '  规则「' + (a.rule || '?') + '」触发：' +
      (a.reason || '') + (a.action ? '  → 已执行 ' + a.action : '') +
      ((a.count || 1) > 1 ? '（×' + a.count + '）' : '') +
      (hint ? '。' + hint : '');
  }
  const same = key === shownKey && (Date.now() - shownAt < MERGE_WINDOW_MS);
  if (!same) {
    bar.classList.add('show');
    shownKey = key;
    shownAt = Date.now();
  }
  if (timer) clearTimeout(timer);
  timer = setTimeout(function () {
    bar.classList.remove('show');
    shownKey = '';
    timer = null;
  }, MERGE_WINDOW_MS);
}

export function hideAlertBar($) {
  if (timer) { clearTimeout(timer); timer = null; }
  shownKey = '';
  const bar = $ && $('alertbar');
  if (bar) bar.classList.remove('show');
}
