/* 命令面板过滤规则的判据（B2）：用 node 直接跑纯函数，不依赖浏览器。

用法：node web/js/cmdpalette-filter.test.mjs
判据对应对面 2026-11-18 06:20 那五条 + 危险命令判定。
*/
import { filterCommands, isDangerous } from './cmdpalette-filter.js';

let pass = 0;
const fails = [];

function check(name, cond, detail) {
  if (cond) pass += 1;
  else fails.push(name + ' ' + (detail === undefined ? '' : JSON.stringify(detail)));
}

const rows = [
  { cmd: 'T1', desc: '遥测 dump', order: 0 },
  { cmd: 'T0', desc: '停止 dump', order: 1 },
  { cmd: 'TXT', desc: '文本模式', order: 2 },
  { cmd: 'text', desc: '文本输入', order: 3 },
  { cmd: 'V', desc: '版本', order: 4 },
  { cmd: 'P', desc: '状态 PING', order: 5 },
  { cmd: 'A', desc: '开始运动', order: 6 },
];

// ① 输入 T -> 所有含 T 的
const t = filterCommands(rows, 'T');
check('① T 命中多条', t.length >= 4, t.length);
check('① V/P/A 不在结果里', !t.some((r) => ['V', 'P', 'A'].includes(r.cmd)), t.map((r) => r.cmd));

// ② 输入 TE -> 只剩含 TE 的（TXT 是 T-X-T，不含 TE，不该出现）
const te = filterCommands(rows, 'TE');
check('② TE 只剩 text', te.length === 1 && te[0].cmd === 'text', te.map((r) => r.cmd));

// ③ 只剩一条时结果长度就是 1（渲染层照长度来，不留空行）
const one = filterCommands(rows, 'V');
check('③ V 只命中 1 条', one.length === 1 && one[0].cmd === 'V', one);

// ④ 0 条 -> 空数组，由渲染层写"没有匹配的命令"
check('④ zzz 无匹配', filterCommands(rows, 'zzz').length === 0);

// ⑤ 大小写不敏感
check('⑤ 小写 text 命中 text/TXT', filterCommands(rows, 'text').length >= 1);
check('⑤ 大写 TEXT 也能命中', filterCommands(rows, 'TEXT').length >= 1);

// ② 排序：前缀命中优先于"命令包含"，再优先于"说明包含"
const sorted = filterCommands(rows, 'P');
check('② 前缀 P 排第一', sorted[0].cmd === 'P', sorted.map((r) => r.cmd));
const byDesc = filterCommands(rows, '版本');
check('② 说明命中也能查到', byDesc.length === 1 && byDesc[0].cmd === 'V', byDesc);

// 同分按协议表顺序（不是字母序）
const same = filterCommands(rows, 'T');   // T1/T0/TXT/text 都是前缀命中
check('② 同分保持协议表顺序',
  same.map((r) => r.cmd).slice(0, 2).join(',') === 'T1,T0', same.map((r) => r.cmd));

// 空输入 -> 全量
check('空输入给全量', filterCommands(rows, '').length === rows.length);

// 危险命令判定
check('危险 A', isDangerous('A') === true);
check('危险 W 100', isDangerous('W 100 100') === true);
check('危险 X', isDangerous('X') === true);
check('不危险 T1', isDangerous('T1') === false);
check('不危险 V', isDangerous('V') === false);
check('不危险 AXX 前缀不算（A 后面接非词边界）', isDangerous('AXIS') === false);

const total = pass + fails.length;
console.log('PASS ' + pass + ' / FAIL ' + fails.length + '（共 ' + total + '）');
if (fails.length) {
  console.log('没通过：');
  fails.forEach((item) => console.log('  · ' + item));
  process.exit(1);
}
