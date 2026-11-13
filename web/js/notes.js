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
    pushEvent(note.target === 'ai' ? '💬→AI' : '💬备注', note.text);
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

  function bind() {
    const button = $('btnNoteSend');
    if (button) button.addEventListener('click', send);
    const box = $('noteText');
    if (box) {
      box.addEventListener('keydown', function (event) {
        if (event.key === 'Enter') { event.preventDefault(); send(); }
      });
    }
    setInterval(poll, 3000);
  }

  return { bind, send, poll, render };
}
