/* 19:50：本工作区启用的场景（多选）。
 *
 * 为什么是"多选"而不是"下拉单选"：一个工作区可能同时用两块设备
 * （例如车 + 视觉模块），各自有自己的一套串口参数与协议说明。
 *
 * 规则：**默认一个都不启用**，只给端口直连；勾上才出现在 serial_list 与
 * serial_send(scene=) 的可选范围里。
 */

export function initSceneGate(deps) {
  const { $, api, post, pushEvent, errLine } = deps;
  const box = $('sceneGateList');
  if (!box) return null;

  function render(data) {
    if (!data || !data.ok) return;
    box.textContent = '';
    (data.scenes || []).forEach(function (item) {
      const row = document.createElement('label');
      row.className = 'gate-row';
      const tick = document.createElement('input');
      tick.type = 'checkbox';
      tick.checked = Boolean(item.enabled);
      tick.value = item.name;
      tick.addEventListener('change', submit);
      const text = document.createElement('span');
      text.textContent = item.name + (item.baud ? '  ' + item.baud : '');
      row.appendChild(tick);
      row.appendChild(text);
      box.appendChild(row);
    });
    if (!(data.scenes || []).length) {
      box.textContent = '还没有场景配置。直接给端口 + 波特率也能发命令。';
    }
  }

  function load() {
    api('/scene-gate').then(render).catch(function () {});
  }

  function submit() {
    const names = Array.prototype.slice
      .call(box.querySelectorAll('input[type=checkbox]'))
      .filter(function (tick) { return tick.checked; })
      .map(function (tick) { return tick.value; });
    post('/scene-gate', { enabled: names }).then(function (data) {
      if (!data.ok) { pushEvent('bad', '没保存：' + errLine(data.error)); return; }
      pushEvent('', names.length ? ('已启用场景：' + names.join('、')) : '已关闭所有场景（只给端口直连）');
    });
  }

  load();
  return { load };
}
