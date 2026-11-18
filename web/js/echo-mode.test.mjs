/* 回显内容切换的判据（2026-11-18 21:50）
 * node web/js/echo-mode.test.mjs
 */
import { echoTextOf, toggleLabel } from './echo-mode.js';

let pass = 0;
const fails = [];
function check(name, cond, detail) {
  if (cond) pass += 1;
  else fails.push(name + (detail === undefined ? '' : ' ' + JSON.stringify(detail)));
}

const frame = { rx: '$P,1,0,-1\r\n$M,-1,15,-1300\r\n', view: '$M ×2  f3 -1300→-1299 Δ+1' };

// ① 看处理（raw=false）：优先 view
check('① 处理后取 view', echoTextOf(frame, false) === frame.view, echoTextOf(frame, false));

// ② 看原始（raw=true）：一定取 rx
check('② 原始取 rx', echoTextOf(frame, true) === frame.rx, echoTextOf(frame, true));

// ③ 没有 view 时回落到 rx（legacy 模式）
const plain = { rx: 'OK PONG\r\n' };
check('③ 无 view 回落 rx', echoTextOf(plain, false) === plain.rx, echoTextOf(plain, false));

// ④ 空帧不炸
check('④ 空帧返回空串', echoTextOf(null, false) === '' && echoTextOf({}, true) === '');

// ⑤ 按钮文案说的是"点下去会变成什么"
check('⑤ 现在是处理后 -> 按钮写"看原始"', toggleLabel(false) === '看原始', toggleLabel(false));
check('⑤ 现在是原始 -> 按钮写"看处理"', toggleLabel(true) === '看处理', toggleLabel(true));

const total = pass + fails.length;
console.log('PASS ' + pass + ' / FAIL ' + fails.length + '（共 ' + total + '）');
if (fails.length) {
  fails.forEach((item) => console.log('  · ' + item));
  process.exit(1);
}
