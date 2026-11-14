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
      const alias = item.alias || (item.location ? '未命名口(' + item.location + ')' : '');
      chip.textContent = alias ? (alias + ' · ' + item.device) : item.device;
      chip.title = [alias, item.device, item.location ? '(' + item.location + ')' : '',
                    item.last_scene ? '最近归：' + item.last_scene : ''].filter(Boolean).join(' ');
      chip.addEventListener('click', function () {
        const input = $('cmd');
        if (!input) return;
        input.value = item.device;          // 只填口号
        input.focus();
      });
      box.appendChild(chip);
    });
    box.hidden = false;
  }

  return { paint };
}
