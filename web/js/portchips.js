/* 16:45 B2：「接了的」端口一行 chip。
 *
 * 用户要的：只显示 + 点一下把**口号**填进输入框（不自动发、不改波特率）。
 * 不做：拖拽、分组、搜索。
 */

export function initPortChips(deps) {
  const { $, pushEvent } = deps;
  const box = $('portChips');
  if (!box) return null;

  function paint(data) {
    const ports = (data && data.ports_detected) || [];
    box.textContent = '';
    if (!ports.length) {
      box.textContent = '接了的：没检测到设备';
      box.hidden = false;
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
        input.value = item.device;          // 只填口号
        input.focus();
        /* 用户 16:0x：**点了某个口，就等于"我要跟这个口说话"**，
           所以把发送对象拨回「设备」。不这样的话，上一次停在「发给 AI」的人
           打一条命令回车，消息会进状态轨道 —— 他会以为插件没发出去。 */
        const sel = $('sendTo');
        if (sel) {
          sel.value = 'device';
          sel.dispatchEvent(new Event('change'));
        }
      });
      box.appendChild(chip);
    });
    box.hidden = false;
  }

  return { paint };
}
