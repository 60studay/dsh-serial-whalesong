/* 16:45 B1：AI 在等人回答「用哪个口」时，页面要看得见、能续、到 0 也不消失。
 *
 * 规矩（测试方定的）：
 *   · 显示一行「⚠ 需你动手：哪个口是车底盘？COM7 / COM11  还有 8 秒  [再等等]」
 *   · 倒计时到 0 → 那行变成「❓ 等你回答：…」，**不消失、不报错**
 *   · 点「再等等」→ 秒数回到 30（POST /question-extend）
 *   · 不做关键词表：人回什么都是 notes 原文，由 AI 自己读
 */

export function initPending(deps) {
  const { $, post, pushEvent, errLine } = deps;
  const box = $('pendingQuestion');
  if (!box) return null;

  let timer = null;
  let state = null;

  function paintText() {
    if (!state) {
      box.hidden = true;
      return;
    }
    box.hidden = false;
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
    if (!state) return;
    if (state.expired) return;
    state.seconds_left = Math.max(0, (state.seconds_left || 0) - 1);
    if (state.seconds_left === 0) state.expired = true;
    paintText();
  }

  function render(data) {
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
  box.addEventListener('click', function () {
    if (!state) return;
    post('/question-extend', { seconds: 30 }).then(function (data) {
      if (!data.ok) { pushEvent('bad', '没能延长：' + errLine(data.error)); return; }
      state = data.question || state;
      paintText();
      pushEvent('', '已延长 30 秒，等你回答');
    });
  });
  box.title = '点一下 = 再等 30 秒';

  return { render };
}
