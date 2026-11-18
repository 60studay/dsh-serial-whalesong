/* 「看原始 / 看处理」切换后**立刻重画**的判据（对面 22:40 要求的"同一行变"）。
 * node web/js/frames-redraw.test.mjs
 *
 * 用最小 stub 跑 frames.js：不需要浏览器，但把 document/window/localStorage 补齐。
 */
const store = new Map();
globalThis.localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
  removeItem: (k) => store.delete(k),
};
if (typeof globalThis.document === 'undefined') {
  globalThis.document = new EventTarget();
  globalThis.window = new EventTarget();
} else {
  globalThis.document = new EventTarget();
  globalThis.window = globalThis.document;
}

const { createFrameView } = await import('./frames.js');

let pass = 0;
const fails = [];
function check(name, cond, detail) {
  if (cond) pass += 1;
  else fails.push(name + (detail === undefined ? '' : ' ' + JSON.stringify(detail)));
}

const lines = [];
const view = createFrameView({
  appendTx: (who, cmd, ts) => lines.push('TX ' + cmd),
  append: (text) => lines.push(text),
  appendNote: (text) => lines.push('NOTE ' + text),
  pushEvent: () => {},
  api: () => Promise.resolve({ ok: true }),
  dispMode: () => 'text',
  divider: () => {},
  onClear: () => { lines.length = 0; },
});

const frame = {
  kind: 'serial',
  ts: 1000,
  tx: 'T1',
  source: 'cli',
  port: 'COM7',
  rx: 'OK TELEM 1\r\n$P,1,0,-1\r\n$M,-1,15,-1300\r\n',
  view: '$M ×1  f3 -1300→-1300 Δ0',
};

// ① 默认（看处理）：画摘要
view.applyPoll({ ok: true, frames: [frame] });
check('① 默认画处理后', lines.some((t) => t.indexOf('$M ×1') === 0), lines);

// ② 切到「看原始」并派发事件 -> 立刻重画成原文
store.set('sb.showRawEcho', '1');
document.dispatchEvent(new Event('whalesong:echo-mode'));
check('② 切换后清屏重画', lines.some((t) => t.indexOf('OK TELEM 1') === 0), lines);
check('② 重画后不再有摘要', !lines.some((t) => t.indexOf('$M ×1') === 0), lines);

// ③ 切回「看处理」-> 又变回摘要
store.set('sb.showRawEcho', '0');
document.dispatchEvent(new Event('whalesong:echo-mode'));
check('③ 切回仍是摘要', lines.some((t) => t.indexOf('$M ×1') === 0), lines);

// ④ 没有 view 的帧（legacy）：两种口径都是原文，不炸
const plain = { kind: 'serial', ts: 2000, tx: 'V', rx: 'OK VER stc8g-lab v5\r\n' };
view.applyPoll({ ok: true, frames: [plain] });
check('④ 无 view 也能画', lines.some((t) => t.indexOf('OK VER') === 0), lines);

const total = pass + fails.length;
console.log('PASS ' + pass + ' / FAIL ' + fails.length + '（共 ' + total + '）');
if (fails.length) {
  fails.forEach((item) => console.log('  · ' + item));
  process.exit(1);
}
