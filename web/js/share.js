/* N17：同口多页面提示（后端 /status.shared_with 给数据，这里负责显示）。 */

export function paintShared($, data) {
  const node = $('shareHint');
  if (!node) return;
  const others = (data && data.shared_with) || [];
  if (!others.length) {
    node.hidden = true;
    node.textContent = '';
    return;
  }
  const who = others.map(function (item) {
    return (item.scene || '另一个页面') + (item.pid ? '，pid ' + item.pid : '');
  }).join('、');
  node.hidden = false;
  node.textContent = '⚠ ' + who + ' 也在用 ' + (data.port || '同一个口')
    + ' —— 两边同时收发会互相干扰';
}

