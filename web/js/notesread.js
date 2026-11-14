/* 11:50 第 8 件：让用户知道 AI 到底读没读他的留言（从 app.js 拆出，给主文件腾行数）。
 *
 * <1 分钟 → 刚刚；>10 分钟 → 变灰并提示"它现在没在看串口"；从没读过 → 还没读过。
 */

export function initNotesRead(deps) {
  const { $, post, pushEvent, errLine } = deps;


  /** 18:30：页面把一句话发给 AI / 记成注释 —— app.js 调的就是这个函数。
   *  以前 app.js 调 `notesRead.sendTo`，而这里只导出 `paint`，于是必 TypeError。 */
  function sendTo(target, text) {
    const body = String(text || '').trim();
    if (!body) return;
    post('/notes', { text: body, target: target, actor: 'human' })
      .then(function (data) {
        if (!data.ok) {
          if (pushEvent) pushEvent('bad', '没发出去：' + (errLine ? errLine(data.error) : ''));
          return;
        }
        if (pushEvent) {
          pushEvent('', (target === 'ai' ? '💬→AI ' : '💬注释 ') + body);
        }
      })
      .catch(function (exc) {
        if (pushEvent) pushEvent('bad', '没发出去：' + ((exc && exc.message) || exc));
      });
  }

  function paint(data) {
    const box = $('notesReadHint');
    if (!box) return;
    const stamp = Number(data && data.notes_last_read_at) || 0;
    const now = Date.now() / 1000;
    const minutes = stamp ? Math.floor((now - stamp) / 60) : -1;

    // 16:4x（用户）：这一行改成**"我能不能看见你的话"的小状态灯**，字越短越好
    let mark = '○';
    let text = 'AI 没在看窗口';
    let cls = 'stale';
    if (minutes >= 0 && minutes < 2) {
      mark = '●'; text = 'AI 在看'; cls = 'live';
    } else if (minutes >= 0 && minutes < 10) {
      mark = '◐'; text = 'AI ' + minutes + ' 分钟前看过'; cls = 'warm';
    } else if (minutes >= 10) {
      mark = '○'; text = 'AI ' + minutes + ' 分钟前看过'; cls = 'stale';
    }
    box.textContent = mark + ' ' + text;
    box.className = 'notes-read-hint ' + cls;
    box.title = stamp
      ? '我上次读你的留言：' + (minutes < 1 ? '刚刚' : minutes + ' 分钟前')
      : '我还没读过你的留言';
    box.hidden = false;
  }

  return { paint, sendTo };
}
