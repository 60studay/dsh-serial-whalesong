/* 1.100 人机传话的前端（1.106 从 app.js 拆出，给主文件腾行数）。
 *
 * 只做三件：发一条、增量拉、把新消息推进状态轨道。
 * 依赖由调用方注入（$ / post / api / pushEvent / errLine），不直接 import，保持可测。
 */

export function initNotes(deps) {
  const { $, post, api, pushEvent, errLine, pushEventRaw } = deps;
  let lastSeq = 0;

  /* 11:50 第 7 件：need="action" = 需要人动手。
     · 两声短提示（Web Audio，不加载音频文件）；浏览器不允许"没交互就播"→ 静默降级
     · 行标签「需你动手」+ 标题加 ●；点那行 = 已完成（回一条 note 给 AI） */
  let audioCtx = null;
  let userTouched = false;
  document.addEventListener('click', function () { userTouched = true; }, { once: true });

  function beepTwice() {
    if (!userTouched) return;
    if (localStorage.getItem('beepOff') === '1') return;
    try {
      audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
      const now = audioCtx.currentTime;
      [[880, 0], [1320, 0.2]].forEach(function (pair) {
        const osc = audioCtx.createOscillator();
        const gain = audioCtx.createGain();
        osc.frequency.value = pair[0];
        gain.gain.value = 0.4;
        osc.connect(gain);
        gain.connect(audioCtx.destination);
        osc.start(now + pair[1]);
        osc.stop(now + pair[1] + 0.12);
      });
    } catch (_) { /* 播放失败就算了，视觉提示还在 */ }
  }

  let lastActionSeq = 0;

  /* 16:45：下拉里的「等待」= "我还在弄，别催" -> 也进 notes（target=ai, need=wait），
     页面不把问题行收掉（让它继续显示❓）。不做关键词判断。 */
  /** 非设备目标统一入口（16:45）：ai=发给 AI，human=注释，wait=我还在弄。 */
  function sendTo(target, text) {
    const body = String(text || '').trim();
    if (target === 'wait') {
      // 16:55：不只是"说一句"，而是开一个**可见倒计时**（默认 120 秒），AI 期间停手
      post('/user-wait', { seconds: 120, note: body || '等我一下' })
        .then(function (data) {
          if (!data.ok) { pushEvent('bad', '没能开始等待：' + errLine(data.error)); return; }
          pushEvent('', '已开始等待（120 秒）—— AI 期间什么都不做');
          if (deps.reloadWait) deps.reloadWait();
        });
      return;
    }
    if (!body) return;
    post('/notes', { text: body, target: target, actor: 'human', need: 'info' })
      .then(function (data) {
        if (!data.ok) { pushEvent('bad', '没发出去：' + errLine(data.error)); return; }
        render(data.note);
      });
  }

  function sendWait() {
    post('/notes', { text: '等待', target: 'ai', actor: 'human', need: 'wait' })
      .then(function () { pushEvent('', '已告诉 AI：还在处理'); });
  }

  function render(note) {
    if (!note || !note.text) return;
    if (note.need === 'action' && note.actor === 'ai') {
      if (note.seq !== lastActionSeq) {
        lastActionSeq = note.seq;
        beepTwice();
        document.title = '● ' + document.title.replace(/^● /, '');
      }
      const done = document.createElement('span');
      done.className = 'note-action';
      done.textContent = '⚠ 需你动手：' + note.text + '（点这行 = 已完成）';
      done.title = '点一下表示你做完了，AI 会收到一条"已完成"';
      done.addEventListener('click', function () {
        if (done.classList.contains('ok')) return;
        done.classList.add('ok');
        done.textContent = '✔ 已完成：' + note.text;
        document.title = document.title.replace(/^● /, '');
        post('/notes', { text: '已完成：' + note.text.slice(0, 20), target: 'ai', actor: 'human' });
      });
      pushEventRaw(done);
      return;
    }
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

  return { bind, send, poll, render, sendWait, sendTo };
}
