/* 16:45 B1：AI 在等人回答「用哪个口」时，页面要看得见、能续、到 0 也不消失。
 *
 * 规矩（测试方定的）：
 *   · 显示一行「⚠ 需你动手：哪个口是这块设备？COM7 / COM11  还有 8 秒  [再等等]」
 *   · 倒计时到 0 → 那行变成「❓ 等你回答：…」，**不消失、不报错**
 *   · 点「再等等」→ 秒数回到 30（POST /question-extend）
 *   · 不做关键词表：人回什么都是 notes 原文，由 AI 自己读
 */

export function initPending(deps) {
  const { $, post, pushEvent, errLine } = deps;
  const box = $('pendingQuestion');   // 16:4x：这一行已从页面移除（和对话区重复）
  const row = $('pendingRow');

  let timer = null;
  let state = null;

  function paintText() {
    if (!box) return;              // 没有那一行就只渲染「等待中」
    if (!state) {
      box.hidden = true;
      if (row) row.hidden = true;
      return;
    }
    box.hidden = false;
    if (row) row.hidden = false;
    const options = (state.options || []).join(' / ');
    const head = state.expired
      ? '❓ 等你回答：'
      : '⚠ 需你动手：';
    const left = state.expired ? '' : ('  还有 ' + state.seconds_left + ' 秒');
    box.textContent = head + (state.question || '') +
      (options ? '（' + options + '）' : '') + left;
    box.classList.toggle('expired', Boolean(state.expired));
  }

  function tick() {
    if (!state || !box) return;
    if (state.expired) return;
    state.seconds_left = Math.max(0, (state.seconds_left || 0) - 1);
    if (state.seconds_left === 0) state.expired = true;
    paintText();
  }

  /** 16:55：用户按下的「等待」也要有可见倒计时，点一下 = 提前结束。 */
  let waitState = null;
  let waitTimer = null;

  const btn = $('waitBtn');
  if (btn) {
    btn.addEventListener('click', function () {
      const active = Boolean(waitState);
      post('/user-wait', active ? { action: 'stop' } : { seconds: 60, note: '等我一下' })
        .then(function (data) {
          if (!data.ok) { pushEvent('bad', '操作失败：' + errLine(data.error)); return; }
          if (active) {
            waitState = null;
            pushEvent('', '已结束等待，AI 可以继续');
          } else {
            waitState = data.user_wait || null;
            pushEvent('', '开始等待（60 秒）—— AI 期间什么都不做');
          }
          paintWait();
        });
    });
  }

  function paintWait() {
    const box2 = $('userWaitLine');
    if (!box2) return;
    const btn2 = $('waitBtn');
    if (btn2) {
      btn2.classList.toggle('active', Boolean(waitState));
      btn2.textContent = waitState ? ('等待中 ' + waitState.seconds_left + 's') : '等待';
    }
    if (!waitState) { box2.hidden = true; return; }
    box2.hidden = false;
    box2.textContent = '⏳ 等待中：还有 ' + waitState.seconds_left + ' 秒（AI 什么都不做）  · 点这里提前结束';
  }

  function tickWait() {
    if (!waitState) return;
    waitState.seconds_left = Math.max(0, (waitState.seconds_left || 0) - 1);
    if (waitState.seconds_left <= 0) { waitState = null; }
    paintWait();
    const btn3 = $('waitBtn');
    if (btn3) btn3.textContent = waitState ? ('等待中 ' + waitState.seconds_left + 's') : '等待';
  }

  function renderWait(data) {
    waitState = (data && data.user_wait) || null;
    paintWait();
    if (!waitTimer) waitTimer = setInterval(tickWait, 1000);
  }

  function render(data) {
    renderWait(data);
    const next = (data && data.pending_question) || null;
    const changed = JSON.stringify(next && next.asked_at) !== JSON.stringify(state && state.asked_at);
    state = next;
    if (!state) {
      box.hidden = true;
      return;
    }
    if (changed) {
      // 新问题：响一声（走视觉提示就够，声音由 need=action 的 note 负责）
      pushEvent('', 'AI 在等你回答：' + (state.question || ''));
    }
    paintText();
    if (!timer) timer = setInterval(tick, 1000);
  }

  // 点这一行 = 再等等（+30 秒）
  function extend() {
    if (!state) return;
    post('/question-extend', { seconds: 30 }).then(function (data) {
      if (!data.ok) { pushEvent('bad', '没能延长：' + errLine(data.error)); return; }
      state = data.question || state;
      paintText();
      pushEvent('', '已延长 30 秒，等你回答');
    });
  }
  if (box) box.addEventListener('click', extend);
  if ($('btnExtend')) $('btnExtend').addEventListener('click', extend);
  box.title = '点一下 = 再等 30 秒';

  const waitBox = $('userWaitLine');
  if (waitBox) {
    waitBox.addEventListener('click', function () {
      post('/user-wait', { action: 'stop' }).then(function () {
        waitState = null;
        paintWait();
        pushEvent('', '已结束等待，AI 可以继续');
      });
    });
  }

  return { render, reloadWait: function () { render({ user_wait: waitState }); } };
}

/* 全局「等待」按钮：点一下 60 秒，AI 停手；再点一次结束。
   16:5x 从 app.js 搬过来（那边逼近 700 行硬线）。 */
  export function startWaiting(deps) {
    var button = $('btnWaitPort');
    if (!button || waitTimer) return;
    var left = 30;
    button.disabled = true;
    button.textContent = '等待中… ' + left + ' 秒';
    pushEvent('', '等占用者松手（最多 30 秒，抢到就停，不杀进程）');
    waitTimer = setInterval(function () {
      left -= 1;
      if (left > 0) button.textContent = '等待中… ' + left + ' 秒';
    }, 1000);
    post('/port/wait', { seconds: 30 }).then(function (data) {
      clearInterval(waitTimer); waitTimer = null;
      button.disabled = false; button.hidden = true;
      if (data.ok) {
        pushEvent('', '已接管（等了 ' + Math.round((data.waited_ms || 0) / 100) / 10 + ' 秒）');
        tick();
      } else {
        pushEvent('bad', '没等到：' + (data.message || (data.error && data.error.message) || data.reason || '超时'));
      }
    }).catch(function () {
      clearInterval(waitTimer); waitTimer = null;
      button.disabled = false; button.hidden = true;
      pushEvent('bad', '等待失败（请求没通）');
    });
  }
