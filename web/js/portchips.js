/* CHIPS_OFF 16:4x：整块隐藏，保留代码等以后塞状态用。
 * 16:45 B2：「接了的」端口一行 chip。
 *
 * 用户要的：只显示 + 点一下把**口号**填进输入框（不自动发、不改波特率）。
 * 不做：拖拽、分组、搜索。
 */

export function initPortChips(deps) {
  const { $, pushEvent } = deps;
  const box = $('portChips');
  if (!box) return null;

  function paint(data) {
    // 16:4x（用户）：这一块先空着，以后放别的状态用；不再画端口 chip。
    if (box) { box.textContent = ''; box.hidden = true; }
    return;

    // 16:2x：这排平时不占地方 —— 只有"AI 在等你选口"时才出现
    const asking = Boolean(data && data.pending_question);
    const ports = (data && data.ports_detected) || [];
    box.textContent = '';
    if (!asking || !ports.length) {
      box.hidden = true;      // 没在问我就干脆不显示
      return;
    }
    const label = document.createElement('span');
    label.className = 'port-chips-label';
    label.textContent = '接了的：';
    box.appendChild(label);

    ports.forEach(function (item) {
      const chip = document.createElement('button');
      chip.type = 'button';
      chip.className = 'port-chip';
      // 16:60（用户）：这里**只表达用哪个口**，不挂场景/功能语义——
      // "这个口是干嘛的"由人自己说，不由界面替他贴标签。
      chip.textContent = item.location ? (item.device + ' (' + item.location + ')') : item.device;
      chip.title = '点一下 = 用 ' + item.device;
      chip.addEventListener('click', function () {
        const input = $('cmd');
        if (!input) return;
        input.value = item.device;          // 1) 填口号
        input.focus();
        /* 用户 16:1x：**点底下这一排，就是"我要跟 AI 说这个口"**，
           所以发送对象自动切成「发给 AI」，不用再手动点一次下拉。
           （想直接发设备的人自己选回「设备」即可，我们不再强掰） */
        const sel = $('sendTo');
        if (sel && sel.value !== 'ai') {
          sel.value = 'ai';
          sel.dispatchEvent(new Event('change'));
        }
      });
      box.appendChild(chip);
    });
    box.hidden = false;
  }

  return { paint };
}
