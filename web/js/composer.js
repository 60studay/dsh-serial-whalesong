/* 1.109/1.112：输入行的「接收方」行为（从 app.js 拆出）。
 *
 * 两件事：
 *   ① 刷新后浏览器会恢复下拉框上次的选择 —— 上次若停在「发给 AI」，
 *      用户再打字就会进状态轨道而不是串口区（实测报过）。所以每次加载显式回到「设备」。
 *   ② 占位文案跟着接收方变化，避免"以为在发串口"。
 */

export function initComposer(deps) {
  const { $, post, pushEvent, errLine } = deps;
  const picker = $('sendTo');
  const box = $('cmd');
  if (!picker) return null;

  const hints = {
    device: '输入指令，回车发送（Shift+回车换行）',
    ai: '给 AI 说一句，回车发送（不会走串口）',
    human: '记一笔（只有人看得到，不走串口）',
  };

  picker.value = 'device';

  function refresh() {
    if (box) box.placeholder = hints[picker.value] || hints.device;
  }

  picker.addEventListener('change', refresh);
  refresh();
  return { refresh };
}
