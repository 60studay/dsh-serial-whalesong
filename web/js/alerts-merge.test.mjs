/* 告警合并判据（12:10）：同类合并成一条 ×N、不同 rule/不同 reason 互不吞、
   连续命中 >=20 次给"规则可能写错"的提示。

用法：node web/js/alerts-merge.test.mjs
*/
import { filterAlerts, alertKey, frequentHint, FREQUENT_HINT_AT } from './alerts.js';

let pass = 0;
const fails = [];
function check(name, cond, detail) {
  if (cond) pass += 1;
  else fails.push(name + ' ' + (detail === undefined ? '' : JSON.stringify(detail)));
}

const NOW = 1763000000;   // 秒

function alert(rule, reason, ts, extra) {
  return Object.assign({ rule, reason, ts, time: '12:00:00' }, extra || {});
}

// ① 同类（同 rule + 同 reason）5 次 -> 一条，count=5
const burst = [0, 1, 2, 3, 4].map((i) => alert('版本不符', "正则 'OK VER (?!stc8g-lab v4)' 命中", NOW + i));
const merged = filterAlerts(burst);
check('① 合并成一条', merged.length === 1, merged.length);
check('① 计数 5', merged[0].count === 5, merged[0].count);

// ② 不同 rule -> 各自独立
const twoRules = [alert('版本不符', 'x', NOW), alert('设备失联', 'y', NOW + 1)];
const two = filterAlerts(twoRules);
check('② 两个 rule 各自一条', two.length === 2, two.map((a) => a.rule));

// ③ 同 rule 不同 reason -> 不合并（12:10 明确要求按 rule+reason 合并）
const twoReasons = [alert('版本不符', '原因A', NOW), alert('版本不符', '原因B', NOW + 1)];
const reasons = filterAlerts(twoReasons);
check('③ 不同 reason 不合并', reasons.length === 2, reasons.map((a) => a.reason));

// ④ 超出窗口（>10 秒）不合并
const far = [alert('版本不符', 'x', NOW), alert('版本不符', 'x', NOW + 30)];
check('④ 超过 10 秒不合并', filterAlerts(far).length === 2, filterAlerts(far).length);

// ⑤ 非相邻的同类也能合并（中间夹一条别的 rule）
const interleaved = [alert('A', 'r', NOW), alert('B', 'r', NOW + 1), alert('A', 'r', NOW + 2)];
const mixed = filterAlerts(interleaved);
const aRow = mixed.filter((row) => row.rule === 'A')[0];
check('⑤ 非相邻同类也合并', aRow && aRow.count === 2, aRow && aRow.count);

// ⑥ 连续命中 >=20 次 -> 提示"可能条件写错了"
const many = [];
for (let i = 0; i < FREQUENT_HINT_AT; i += 1) many.push(alert('版本不符', 'x', NOW + i));
const row = filterAlerts(many)[0];
check('⑥ 计数达到阈值', row.count === FREQUENT_HINT_AT, row.count);
check('⑥ 给出提示', frequentHint(row).indexOf('可能条件写错') >= 0, frequentHint(row));

// ⑦ 少于阈值 -> 不提示
const few = filterAlerts([alert('版本不符', 'x', NOW), alert('版本不符', 'x', NOW + 1)])[0];
check('⑦ 少量不提示', frequentHint(few) === '', frequentHint(few));

// ⑧ alertKey 区分 rule 与 reason
check('⑧ key 含 rule', alertKey({ rule: 'A', reason: 'r' }).indexOf('A') === 0);
check('⑧ key 区分 reason',
  alertKey({ rule: 'A', reason: 'r1' }) !== alertKey({ rule: 'A', reason: 'r2' }));

const total = pass + fails.length;
console.log('PASS ' + pass + ' / FAIL ' + fails.length + '（共 ' + total + '）');
if (fails.length) {
  console.log('没通过：');
  fails.forEach((item) => console.log('  · ' + item));
  process.exit(1);
}
