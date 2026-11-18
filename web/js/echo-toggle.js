/* 「看原始 / 看处理」按钮的接线（21:50 从 app.js 搬出来：那边贴着 700 行守卫）。
 *
 * 按钮放在「载入历史」旁边；点一下切换回显区的显示口径：
 *   看原始 = 设备回包原文（frame.rx / rx_text_raw）
 *   看处理 = 处理后（frame.view / rx_text，processed 模式下才有）
 */
import { showRawEcho, setShowRawEcho, toggleLabel } from './echo-mode.js';

export function bindEchoToggle(deps) {
  const $ = deps.$;
  const pushEvent = deps.pushEvent;
  const button = $('btnRawToggle');
  if (!button) return;

  const sync = function () {
    button.textContent = toggleLabel(showRawEcho());
    button.classList.toggle('on', showRawEcho());
  };
  sync();

  button.addEventListener('click', function () {
    setShowRawEcho(!showRawEcho());
    sync();
    try { document.dispatchEvent(new CustomEvent('whalesong:echo-mode')); } catch (e) {}
    pushEvent('', showRawEcho()
      ? '回显：之后的内容按「原始回包」显示'
      : '回显：之后的内容按「处理后」显示（字段摘要）');
  });
}
