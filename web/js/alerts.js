/* 20:15（测试方）：告警条**别刷屏**。
 *
 * 三条规矩：
 *   ① 同一个 rule 在 10 秒内合并成一条（显示 ×N + 最近时间）
 *   ② 用户关掉一次，**这个 rule** 就不再弹；只有新 rule 才重新弹
 *   ③ 老的"按时间戳一刀切"保留当兜底
 */

var MERGE_SECONDS = 10;
export var MERGE_WINDOW_MS = 10000;   // 12:10：同类告警的合并/静默窗口
export var FREQUENT_HINT_AT = 20;     // 12:10：连续命中这么多次就提示"规则可能写错"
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

export function frequentHint(alert) {
  // 18:55：服务端给了 streak（整条命中链的长度）就以它为准 ——
  // 前端合并只能看到 /status 返回的那几条，最多 5，永远到不了 20
  var count = Math.max((alert && alert.count) || 1, (alert && alert.streak) || 0);
  if (count < FREQUENT_HINT_AT) return '';
  return '这条规则连续 ' + count + ' 次都命中，可能条件写错了（比如版本号没跟着固件升级）';
}

export function alertKey(alert) {
  if (!alert) return '';
  return String(alert.rule || '?') + '|' + String(alert.reason || '');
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
    // 12:10：合并键改成 rule + reason（不同原因不互相吞），且不再要求两条相邻。
    // 注意要**从后往前**找：同一规则会堆积多条，从前往后会永远匹配到最旧那条，
    // 它的时间戳早就超出窗口了 —— 于是每来一条都新建一行（实测就是这样）。
    var reasonKey = String(a.reason || '');
    var prev = null;
    for (var i = kept.length - 1; i >= 0; i -= 1) {
      if (String(kept[i].rule || '?') === rule && kept[i].reasonKey === reasonKey) {
        prev = kept[i];
        break;
      }
    }
    if (prev && Math.abs(ts - (prev.ts || 0)) <= MERGE_SECONDS) {
      prev.count = (prev.count || 1) + 1;
      prev.ts = ts;
      prev.time = a.time || prev.time;
      prev.blame = a.blame || prev.blame;
      prev.reason = a.reason || prev.reason;
      return;
    }
    var copy = Object.assign({}, a);
    copy.reasonKey = reasonKey;
    copy.count = 1;
    kept.push(copy);
  });
  return kept;
}
