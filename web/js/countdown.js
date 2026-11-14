/* 控制权倒计时（从 app.js 拆出，给主文件腾行数）。
 *
 * ⚠️ 2026-11-14 用户**取消了**"人类发命令 = 自动临时接管"这条机制：
 *    现在发命令不改控制权，`changed_by` 永远不会是 `human-command`，
 *    所以这个倒计时**实际上不会再出现**。代码留着只为兼容旧状态文件
 *    （里面还残留 control_until 的场景），不要把它当成"还在用的功能"。
 *
 * 点「人类接管」是永久（不显示倒计时）。
 */

export function createCountdown(deps) {
  const { getState } = deps;      // () => { control, until }
  const labelOf = deps.labelOf;   // (control) => 文案

  let timer = null;

  function paint() {
    const label = document.getElementById('controlstate');
    if (!label) return;
    const state = getState() || {};
    const base = labelOf ? labelOf(state.control) : (state.control || '');
    const until = Number(state.until) || 0;
    if (!until) { label.textContent = base; return; }
    const left = Math.max(0, Math.round(until - Date.now() / 1000));
    label.textContent = left <= 0 ? base : ('人类控制（剩 ' + left + ' 秒）');
  }

  function start() {
    if (timer) return;
    timer = setInterval(paint, 1000);
  }

  function stop() {
    if (timer) { clearInterval(timer); timer = null; }
  }

  return { paint, start, stop };
}
