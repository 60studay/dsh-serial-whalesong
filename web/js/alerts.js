/* 20:15（测试方）：告警条**别刷屏**。
 *
 * 三条规矩：
 *   ① 同一个 rule 在 10 秒内合并成一条（显示 ×N + 最近时间）
 *   ② 用户关掉一次，**这个 rule** 就不再弹；只有新 rule 才重新弹
 *   ③ 老的"按时间戳一刀切"保留当兜底
 */

var MERGE_SECONDS = 10;
var DISMISS_TS_KEY = 'sb.alertDismissedTs';
var DISMISS_RULE_KEY = 'sb.alertDismissedRules';

export function getDismissedTs() {
  try { return parseFloat(localStorage.getItem(DISMISS_TS_KEY) || '0') || 0; }
  catch (e) { return 0; }
}

export function setDismissedTs(value) {
  try { localStorage.setItem(DISMISS_TS_KEY, String(value)); } catch (e) { /* 隐私模式忽略 */ }
}

function dismissedRules() {
  try { return JSON.parse(localStorage.getItem(DISMISS_RULE_KEY) || '{}') || {}; }
  catch (e) { return {}; }
}

export function dismissRule(rule) {
  // 20:15（测试方）：关掉的是"**这个 rule 的这一批**"，不是"当前时间戳之前"。
  // 所以记成"这个 rule 别再弹"，同原因继续被拦也不弹；新 rule 才重新弹。
  var map = dismissedRules();
  map[String(rule || '?')] = true;
  try { localStorage.setItem(DISMISS_RULE_KEY, JSON.stringify(map)); } catch (e) {}
}

export function filterAlerts(raw) {
  var floor = getDismissedTs();
  var dismissed = dismissedRules();
  var kept = [];
  (raw || []).forEach(function (a) {
    var ts = a.ts || 0;
    if (ts <= floor) return;
    var rule = String(a.rule || '?');
    if (dismissed[rule]) return;      // 关过的 rule：再拦也不弹
    var prev = kept.length ? kept[kept.length - 1] : null;
    if (prev && String(prev.rule || '?') === rule && (ts - (prev.ts || 0)) <= MERGE_SECONDS) {
      prev.count = (prev.count || 1) + 1;
      prev.ts = ts;
      prev.time = a.time || prev.time;
      prev.blame = a.blame || prev.blame;
      prev.reason = a.reason || prev.reason;
      return;
    }
    var copy = Object.assign({}, a);
    copy.count = 1;
    kept.push(copy);
  });
  return kept;
}
