/* 1.100 人机传话的前端（1.106 从 app.js 拆出，给主文件腾行数）。
 *
 * 只做三件：发一条、增量拉、把新消息推进状态轨道。
 * 依赖由调用方注入（$ / post / api / pushEvent / errLine），不直接 import，保持可测。
 */

export function initNotes(deps) {
  const { $, post, api, pushEvent, errLine } = deps;
  let lastSeq = 0;

  function render(note) {
    if (!note || !note.text) return;
    pushEvent(note.target === 'ai' ? '💬→AI' : '💬注释', note.text);
  }

  function send() {
    const box = $('noteText');
    const text = box ? box.value.trim() : '';
    if (!text) return;
    const target = ($('noteTarget') && $('noteTarget').value) || 'ai';
    post('/notes', { text: text, target: target, actor: 'human' }).then(function (data) {
      if (!data.ok) { pushEvent('bad', '没发出去：' + errLine(data.error)); return; }
      if (box) box.value = '';
      lastSeq = Math.max(lastSeq, (data.note && data.note.seq) || 0);
      render(data.note);
    });
  }

  function poll() {
    api('/notes?since=' + lastSeq).then(function (data) {
      if (!data.ok) return;
      (data.notes || []).forEach(function (note) {
        lastSeq = Math.max(lastSeq, note.seq || 0);
        render(note);
      });
    }).catch(function () {});
  }

  /** 启动时把游标对齐到"当前最新一条"，**不重放历史**（1.109）。
   *
   * 用户实测报过：一打开页面，状态轨道里就冒出一堆旧传话（"开始测 A…"这些），
   * 看着像"我刚打的字跑到了状态栏"。其实那是把历史全渲染了一遍。
   * 现在只显示**页面打开之后**新产生的。
   */
  function syncCursor() {
    api('/notes?since=0').then(function (data) {
      if (data && data.ok) lastSeq = data.last_seq || 0;
    }).catch(function () {});
  }

  function bind() {
    // 发送已并入主输入行（接收方选「发给 AI」时由 app.js 调 note 接口），
    // 这里只负责"把别人发的话拉回来显示"。
    syncCursor();
    setInterval(poll, 3000);
  }

  return { bind, send, poll, render };
}
