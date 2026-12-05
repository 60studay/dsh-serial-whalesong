import { tr } from './i18n.js';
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
  const seenSeq = {};   // B3：按 seq 去重（同一句只画一次）
  let polling = false;   // B3：轮询不并发
  let cap = 20;          // B6：底栏默认保留 20 条
  let drawn = 0;         // B6：本轮总共画过多少条
  // 16:6x（用户选 2）：**只有最新那条问题的按钮可点**，旧的按钮变灰但**留着**
  const rows = [];
  let timer = null;
  const answered = {};

  // 2026-11-14 用户："输入框下面应该是你和我通讯的地方，我不知道是哪一步没的" ——
  // 那块一直在，只是**没有消息时整块是 hidden**，看起来像被删了。
  // 现在：始终占位，空的时候给一行提示，告诉他这里就是对话区。
  const EMPTY_HINT = '这里是你和我的对话：我发给你的话、带选项的问题都会出现在这里。';
  // 超过这个时长的旧消息标灰（不是删掉）：16~17 点那些已经聊完的问题
  // 还顶在最上面、带 ⚠ 和灰按钮，看起来像"当前在等你回答"。
  const OLD_S = 10 * 60;

  function ensurePlaceholder() {
    if (box.querySelector('.ai-chat-row')) {
      const hint = box.querySelector('.ai-chat-empty');
      if (hint) hint.remove();
      return;
    }
    if (box.querySelector('.ai-chat-empty')) return;
    const hint = document.createElement('div');
    hint.className = 'ai-chat-empty';
    hint.textContent = tr(EMPTY_HINT);
    box.appendChild(hint);
  }

  function isOld(note) {
    const ts = Number(note && note.ts);
    if (!ts || !isFinite(ts)) return false;
    return (Date.now() / 1000 - ts) > OLD_S;
  }

  function bubble(note) {
    const mine = note.actor === 'human';
    const row = document.createElement('div');
    row.className = 'ai-chat-row' + (mine ? ' mine' : '');
    const old = isOld(note);
    if (old) row.classList.add('old');

    // B69：时间戳 + 悬停显示完整日期
    const stamp = document.createElement('span');
    stamp.className = 'ai-chat-time';
    const when = new Date((Number(note.ts) || Math.floor(Date.now() / 1000)) * 1000);
    const p2 = (n) => String(n).padStart(2, '0');
    stamp.textContent = p2(when.getHours()) + ':' + p2(when.getMinutes()) + ':' + p2(when.getSeconds());
    stamp.title = when.getFullYear() + '-' + p2(when.getMonth() + 1) + '-' + p2(when.getDate()) +
      ' ' + p2(when.getHours()) + ':' + p2(when.getMinutes()) + ':' + p2(when.getSeconds());
    row.appendChild(stamp);

    // R1-A：谁说的一眼能看出来（你：右对齐灰底；AI：左侧标签 + 色条）
    const who = document.createElement('span');
    who.className = 'ai-chat-who';
    who.textContent = mine ? tr('你') + '：' : 'AI：';
    row.appendChild(who);

    // R1-B：需要动作 ≠ 出错。只给"等你做点什么"用「❗需要你操作」，⚠ 留给真错误
    if (note.need === 'action' && !old) {
      const need = document.createElement('span');
      need.className = 'ai-chat-need';
      need.textContent = '❗需要你操作';
      need.title = '这条消息在等你做点什么（不是报错）';
      row.appendChild(need);
    }

    const text = document.createElement('span');
    text.className = 'ai-chat-text';
    text.textContent = (note.text || '') + (old ? tr('（较早）') : '');
    row.appendChild(text);

    (mine ? [] : (note.options || [])).forEach(function (option) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'ai-chat-option';
      btn.textContent = option;
      if (answered[note.seq] || old) btn.disabled = true;
      btn.addEventListener('click', function () {
        // 16:3x（用户）：点选项 = 把这句话**放进输入框**，跟点「接了的」chip 一样；
        // 不替用户直接回话（他可能还想改一改再说）。
        const input = $('cmd');
        if (!input) return;
        input.value = option;
        input.focus();
        const sel = $('sendTo');
        if (sel && sel.value !== 'ai') {
          sel.value = 'ai';
          sel.dispatchEvent(new Event('change'));
        }
      });
      row.appendChild(btn);
    });

    // R1-C：超过两行折叠 + 「…展开」。行内 span 量不准，临时 display:block 量全文
    try {
      requestAnimationFrame(function () {
        const prev = text.style.display;
        text.style.display = 'block';
        const full = text.scrollHeight;
        text.style.display = prev;
        const line = parseFloat(getComputedStyle(text).lineHeight) || 18;
        if (full > line * 2.4) {
          row.classList.add('clamped');
          const more = document.createElement('button');
          more.type = 'button';
          more.className = 'ai-chat-expand';
          more.textContent = tr('…展开');
          more.title = '点开看全文';
          more.addEventListener('click', function () {
            const on = row.classList.toggle('clamped');
            more.textContent = on ? tr('…展开') : tr('收起');
          });
          row.appendChild(more);
        }
      });
    } catch (e) { /* 量不到就全显示 */ }

    rows.push({ el: row, hasOptions: !mine && Boolean((note.options || []).length) && !old });
    box.appendChild(row);
    // 2026-11-15（用户）：追加后停在最底部
    box.scrollTop = box.scrollHeight;
    drawn += 1;
    while (rows.length > cap) {
      if (rows.length && rows[0].el && rows[0].el.parentNode === box) {
        box.removeChild(rows[0].el);
      }
      rows.shift();
    }
    paintMore();
    // B69：历史全标灰，只高亮真正最新的一条
    const kids = Array.from(box.querySelectorAll('.ai-chat-row'));
    kids.forEach(function (el, idx) {
      if (idx === kids.length - 1) el.classList.remove('old');
      else el.classList.add('old');
    });

    box.hidden = false;
    ensurePlaceholder();
    refreshValidity();
  }

  /** B6：超出上限时在顶部放一行「…还有 N 条更早」，点开就重画更多。 */
  function paintMore() {
    const hidden = Math.max(0, drawn - rows.length);
    let chip = box.querySelector('.ai-chat-more');
    if (!hidden) {
      if (chip) chip.remove();
      return;
    }
    if (!chip) {
      chip = document.createElement('div');
      chip.className = 'ai-chat-more';
      chip.addEventListener('click', function () {
        cap = Math.max(cap, 200);
        drawn = 0;
        rows.length = 0;
        Object.keys(seenSeq).forEach(function (k) { delete seenSeq[k]; });
        lastSeq = 0;
        Array.from(box.querySelectorAll('.ai-chat-row, .ai-chat-more')).forEach(function (el) { el.remove(); });
        ensurePlaceholder();
        poll();
      });
      box.insertBefore(chip, box.firstChild);
    }
    chip.textContent = '…还有 ' + hidden + ' 条更早（点开看）';
  }

  /** 只有"最后一条带选项的消息"的按钮可点；更早的变灰（但保留文字，不删）。 */
  function refreshValidity() {
    let newest = -1;
    for (let i = 0; i < rows.length; i++) if (rows[i].hasOptions) newest = i;
    for (let i = 0; i < rows.length; i++) {
      const row = rows[i];
      if (!row.hasOptions) continue;
      const fresh = (i === newest);
      row.el.classList.toggle('stale', !fresh);
      const buttons = row.el.querySelectorAll('.ai-chat-option');
      for (let k = 0; k < buttons.length; k++) {
        buttons[k].disabled = !fresh;
        buttons[k].title = fresh ? '点一下放进输入框' : '这条已经过期了（我又问过别的问题）';
      }
    }
  }

  function poll() {
    if (polling) return;
    polling = true;
    api('/notes?since=' + lastSeq).then(function (data) {
      if (!data || !data.ok) return;
      (data.notes || []).forEach(function (note) {
        lastSeq = Math.max(lastSeq, note.seq || 0);
        if (note.seq) {
          if (seenSeq[note.seq]) return;
          seenSeq[note.seq] = true;
        }
        const _fromAI = note.actor === 'ai' && note.target === 'human';
        const _fromMe = note.actor === 'human' && note.target === 'ai';
        if (!_fromAI && !_fromMe) return;
        bubble(note);
      });
    }).catch(function () { /* 轮询失败不吵人 */ }).then(function () { polling = false; });
  }

  poll();
  ensurePlaceholder();
  timer = setInterval(function () { poll(); refreshValidity(); ensurePlaceholder(); }, 2500);
  return {
    poll: poll,
    stop: function () { if (timer) clearInterval(timer); timer = null; },
  };
}
