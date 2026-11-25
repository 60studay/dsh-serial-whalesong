/* N17：同口多页面提示（后端 /status.shared_with 给数据，这里负责显示）。 */

let lastText = '';

export function paintShared($, data, pushEvent) {
  const node = $('shareHint');
  if (!node) return;
  const others = (data && data.shared_with) || [];
  if (!others.length) {
    node.hidden = true;
    node.textContent = '';
    lastText = '';
    return;
  }
  const who = others.map(function (item) {
    return (item.scene || '另一个页面') + (item.pid ? '，pid ' + item.pid : '');
  }).join('、');
  const text = '⚠ ' + who + ' 也在用 ' + (data.port || '同一个口')
    + ' —— 两边同时收发会互相干扰';
  node.hidden = false;
  node.textContent = text;
  if (text !== lastText) {
    lastText = text;
    if (typeof pushEvent === 'function') pushEvent('', '[同口提示] ' + text);
  }
}

