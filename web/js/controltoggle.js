/* 20:50（测试方同步单第 4 件）：控制权开关要真的能点。

坑：`#controlstate` 现在是 `<button role="switch">`，但 `app.js` **只写不绑** ——
每次渲染只改 `textContent` / `data-state`，没有 click 监听，所以点了没反应。

这里只做一件事：点一下在 ai ⇄ 人类 之间切换（`paused` 点一下回 ai）。
文案沿用"暂停"语义：人类接管 = AI 停在这一步，不会重试。
*/

export function initControlToggle(deps) {
  const { $, post, pushEvent, errLine, tick } = deps;
  const pill = $('controlstate');
  if (!pill) return null;

  let busy = false;

  function flip() {
    if (busy) return;
    busy = true;
    const current = pill.getAttribute('data-state') || 'human';
    const next = current === 'ai' ? 'human' : 'ai';
    post('/control', { action: next }).then(function (data) {
      busy = false;
      if (!data.ok) { pushEvent('bad', '切换失败：' + errLine(data.error)); return; }
      if (typeof tick === 'function') tick();
    }).catch(function (exc) {
      busy = false;
      pushEvent('bad', '切换失败：' + (exc && exc.message ? exc.message : exc));
    });
  }

  pill.addEventListener('click', flip);
  pill.addEventListener('keydown', function (event) {
    if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); flip(); }
  });
  // 让"能点"这件事看得出来
  pill.style.cursor = 'pointer';
  pill.title = '点一下切换：人类接管（暂停 AI）⇄ 交给 AI';
  return { flip };
}
