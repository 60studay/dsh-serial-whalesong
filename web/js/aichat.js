/* 16:2x：输入框下面那块，从「接了的端口」改成**你和我对话的位置**。
 *
 * 用户的设想：
 *   · 「接了的」那排只在"我找不到口要问他"时才有用，平时占地方
 *   · 那条位置改成对话区：我发给他的话显示在这儿（**不占状态轨道**）
 *   · 我的话里可以带选项，他点一下就等于回我
 *
 * 数据还是走 notes（AI → human 的那些），只是渲染在这里而不是状态轨道：
 *   · 只显示 actor=ai / target=human 的消息（人自己发的不重复显示）
 *   · 带 options 的渲染成按钮；点了就回一条 notes（target=ai），按钮变灰不可再点
 *   · 只保留最近 5 条，超出的自然被挤掉
 */

export function initAiChat(deps) {
  const { $, api, post, pushEvent, errLine } = deps;
  const box = $('aiChat');
  if (!box) return null;

  let lastSeq = 0;
  let timer = null;
  const answered = {};

  function bubble(note) {
    const row = document.createElement('div');
    row.className = 'ai-chat-row';

    const text = document.createElement('span');
    text.className = 'ai-chat-text';
    text.textContent = (note.need === 'action' ? '⚠ ' : '') + (note.text || '');
    row.appendChild(text);

    (note.options || []).forEach(function (option) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'ai-chat-option';
      btn.textContent = option;
      if (answered[note.seq]) btn.disabled = true;
      btn.addEventListener('click', function () {
        if (btn.disabled) return;
        btn.disabled = true;
        answered[note.seq] = option;
        post('/notes', { text: option, target: 'ai', actor: 'human' }).then(function (data) {
          if (!data.ok) {
            btn.disabled = false;
            if (pushEvent) pushEvent('bad', '没回上去：' + (errLine ? errLine(data.error) : ''));
            return;
          }
          row.classList.add('answered');
        });
      });
      row.appendChild(btn);
    });

    box.appendChild(row);
    while (box.children.length > 5) box.removeChild(box.firstChild);
    box.hidden = false;
  }

  function poll() {
    api('/notes?since=' + lastSeq).then(function (data) {
      if (!data || !data.ok) return;
      (data.notes || []).forEach(function (note) {
        lastSeq = Math.max(lastSeq, note.seq || 0);
        if (note.actor !== 'ai' || note.target !== 'human') return;
        bubble(note);
      });
    }).catch(function () { /* 轮询失败不吵人 */ });
  }

  poll();
  timer = setInterval(poll, 2500);
  return {
    poll: poll,
    stop: function () { if (timer) clearInterval(timer); timer = null; },
  };
}
