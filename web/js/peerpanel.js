/* E3 v0 侧边栏「协作」页签（只在 ?surface=sidebar 且多智能体开关打开时出现）。
 *
 * 形态（lead 2026-12-10 定）：
 *   · 主区变成两个页签：串口收发 | 协作（切换即返回，不需要覆盖层/退回键）
 *   · 协作内部二级切换：消息（默认）/ 看板（只读 channel board.jsonl）
 *   · 消息带来源徽标；失败内联红条；320~420px 不横向滚动
 * 数据：页面同源 /peer/*（Python 侧代理到宿主 /api/whalesong/peer/*）
 */
(function () {
  'use strict';
  if ((document.documentElement.getAttribute('data-surface') || '').toLowerCase() !== 'sidebar') return;
  var params = new URLSearchParams(location.search);
  var host = (params.get('host') || '').replace(/\/+$/, '');
  if (!host) {
    try { host = new URL(document.referrer || '').origin; } catch (error) { host = ''; }
  }
  if (!/^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(host)) host = '';

  function peerUrl(path) {
    return '/peer/' + path + (path.indexOf('?') >= 0 ? '&' : '?') + 'host=' + encodeURIComponent(host);
  }

  var state = { roster: [], messages: [], board: [], drafts: [], tab: 'messages', timer: null, editing: '' };
  // &self= 由侧栏客户端从 DSH 会话拿（client.js 拼 iframe URL 时带上）
  var selfSession = String(params.get('self') || '');

  function isSelf(row) {
    return Boolean(selfSession && row && row.session && row.session === selfSession);
  }

  function selfAgent() {
    return (state.roster || []).find(isSelf) || null;
  }

  var style = document.createElement('style');
  style.textContent = [
    '#panePeer{display:flex;flex-direction:column;height:100%;min-height:0;overflow-x:hidden}',
    '#panePeer[hidden]{display:none!important}',
    // 协作页签占满整行：隐藏右侧「串口设置」栏，否则窄栏里只剩一百多像素
    'html[data-peer-pane="1"] #sidebar{display:none!important}',
    '#peerBadge{margin-left:4px;font-size:10px;border-radius:999px;padding:0 5px;background:rgba(224,176,80,.25);color:#e0b050}',
    '#peerSubtabs{display:flex;gap:6px;padding:6px 8px 2px}',
    '#peerSubtabs button{border:0;background:transparent;color:var(--muted,#8a9099);font:12px system-ui;',
    'padding:3px 8px;border-radius:6px;cursor:pointer}',
    '#peerSubtabs button[data-active="1"]{color:var(--fg,#dfe7f5);background:rgba(128,128,128,.18)}',
    '#peerRoster{display:flex;flex-wrap:wrap;gap:4px;padding:4px 8px;max-width:100%}',
    '.peer-agent{border:1px solid rgba(128,128,128,.35);border-radius:999px;padding:1px 7px;font-size:11px;white-space:nowrap}',
    '.peer-agent[data-running="1"]{border-color:#5b8cff;color:#9db8ff}',
    '#peerError{display:none;color:#ffd7d7;background:rgba(217,83,79,.18);border:1px solid rgba(217,83,79,.5);',
    'border-radius:6px;margin:2px 8px;padding:4px 8px;font-size:12px;white-space:pre-wrap}',
    '#peerError[data-on="1"]{display:block}',
    '#peerMessages{flex:1;min-height:0;overflow-y:auto;overflow-x:hidden;padding:4px 8px;display:flex;',
    'flex-direction:column;gap:6px}',
    '#peerMessages[hidden],#peerComposer[hidden],#peerTo[hidden],#peerBoardView[hidden],',
    '#peerDraftsBar[hidden],#peerDrafts[hidden]{display:none!important}',
    '.peer-msg{border-left:3px solid rgba(91,140,255,.45);padding:2px 6px;font-size:12px;',
    'white-space:pre-wrap;word-break:break-word;max-width:100%}',
    '.peer-msg[data-failed="1"]{border-left-color:#d9534f}',
    '.peer-meta{display:flex;gap:6px;align-items:center;font-size:11px;color:var(--muted,#8a9099);margin-bottom:2px}',
    '.peer-badge{border-radius:4px;padding:0 5px;font-size:10px;line-height:16px;border:1px solid rgba(128,128,128,.4)}',
    '.peer-badge[data-from="lead"]{border-color:#e0b050;color:#e0b050}',
    '.peer-badge[data-from="dev"]{border-color:#5b8cff;color:#9db8ff}',
    '.peer-badge[data-from="panel"]{border-color:#8a9099;color:#c0c6cf}',
    '.peer-badge[data-from="human"]{border-color:#8a9099;color:#c0c6cf}',
    '#peerComposer{display:flex;flex-wrap:wrap;gap:6px;padding:6px 8px 8px;border-top:1px solid rgba(128,128,128,.2)}',
    '#peerText{flex:1 1 100%;min-height:46px;max-height:110px;resize:vertical;border-radius:8px;',
    'border:1px solid rgba(128,128,128,.35);background:transparent;color:inherit;padding:6px;font:12px/1.5 system-ui}',
    '#peerTo{display:flex;gap:4px;align-items:center;font-size:12px;color:var(--muted,#8a9099);min-width:0}',
    '#peerTo select{max-width:120px;border-radius:6px;border:1px solid rgba(128,128,128,.35);',
    'background:transparent;color:inherit;padding:3px 4px;font:12px system-ui}',
    '#peerSend{border-radius:8px;border:1px solid rgba(91,140,255,.6);background:rgba(91,140,255,.18);',
    'color:inherit;padding:4px 12px;font:12px system-ui;cursor:pointer}',
    '#peerSend[disabled]{opacity:.5;cursor:default}',
    '#peerBoardView{flex:1;min-height:0;overflow:auto;padding:4px 8px}',
    '.peer-board-item{border:1px solid rgba(128,128,128,.25);border-radius:8px;padding:4px 8px;margin-bottom:6px;font-size:12px}',
    '.peer-board-item .claim{white-space:pre-wrap;word-break:break-word}',
    '.peer-board-item details{margin-top:2px;color:var(--muted,#8a9099);font-size:11px}',
    '.peer-board-item pre{white-space:pre-wrap;word-break:break-word;margin:2px 0 0}',
    '#peerBoard{font:inherit;color:inherit;margin:0}',
    '#peerStatus{font-size:11px;color:var(--muted,#8a9099);padding:0 8px 6px}',
    '#peerDraftsBar{display:flex;align-items:center;gap:6px;padding:2px 8px}',
    '#peerDraftsBadge{font-size:11px;border:1px solid rgba(224,176,80,.6);color:#e0b050;',
    'border-radius:999px;padding:1px 8px}',
    '#peerDraftsBadge[data-on="0"]{border-color:rgba(128,128,128,.35);color:var(--muted,#8a9099)}',
    '#peerNewDraft{margin-left:auto;border:1px solid rgba(91,140,255,.5);background:transparent;',
    'color:inherit;border-radius:6px;padding:2px 8px;font:11px system-ui;cursor:pointer}',
    '#peerDrafts{display:flex;flex-direction:column;gap:6px;padding:2px 8px;max-height:34%;overflow:auto}',
    '.peer-draft{border:1px solid rgba(224,176,80,.45);border-radius:8px;padding:6px 8px;font-size:12px}',
    '.peer-draft .title{font-weight:600;margin-bottom:2px}',
    '.peer-draft .line{color:var(--muted,#8a9099);font-size:11px;white-space:pre-wrap;word-break:break-word}',
    '.peer-draft .acts{display:flex;gap:6px;margin-top:4px;flex-wrap:wrap}',
    '.peer-draft .acts button{border:1px solid rgba(128,128,128,.4);background:transparent;color:inherit;',
    'border-radius:6px;padding:1px 8px;font:11px system-ui;cursor:pointer}',
    '.peer-draft .acts button[data-act="approve"]{border-color:rgba(91,140,255,.6)}',
    '.peer-draft .acts button[data-act="discard"]{border-color:rgba(217,83,79,.5);color:#f3a6a6}',
    '.peer-draft textarea,.peer-draft input{width:100%;box-sizing:border-box;border-radius:6px;',
    'border:1px solid rgba(128,128,128,.35);background:transparent;color:inherit;padding:3px 5px;',
    'font:11px/1.5 system-ui;margin-top:2px}',
    '.peer-draft textarea{min-height:42px;resize:vertical}',
    '#peerDraftForm{display:flex;flex-direction:column;gap:4px;padding:4px 8px;border:1px dashed rgba(91,140,255,.4);border-radius:8px;margin:0 8px}',
    '#peerDraftForm[hidden]{display:none!important}',
    '#peerDraftForm input,#peerDraftForm textarea,#peerDraftForm select{border:1px solid rgba(128,128,128,.35);',
    'background:transparent;color:inherit;border-radius:6px;padding:3px 5px;font:11px system-ui}',
    '#peerDraftForm textarea{min-height:42px;resize:vertical}',
  ].join('');
  document.head.appendChild(style);

  function esc(text) {
    return String(text == null ? '' : text).replace(/[<>&]/g, function (ch) {
      return { '<': '&lt;', '>': '&gt;', '&': '&amp;' }[ch] || ch;
    });
  }

  function setError(text) {
    var bar = document.getElementById('peerError');
    if (!bar) return;
    bar.textContent = text || '';
    bar.dataset.on = text ? '1' : '0';
  }

  function request(path, options) {
    return fetch(peerUrl(path), Object.assign({
      credentials: 'omit', headers: { 'content-type': 'application/json' },
    }, options || {}));
  }

  function renderRoster(rows) {
    var box = document.getElementById('peerRoster');
    var select = document.querySelector('#peerTo select');
    var list = rows || [];
    box.innerHTML = list.map(function (row) {
      var tag = row.running ? '在跑' : (row.bound ? '空闲' : '未绑定');
      return '<span class="peer-agent" data-running="' + (row.running ? '1' : '0') + '">'
        + esc(row.id) + (isSelf(row) ? '（我）' : '') + ' · ' + esc(tag) + '</span>';
    }).join('') || '<span class="peer-agent">名册为空</span>';
    // 发送目标默认选“非自己”的第一个（把自己标出来，但默认不选自己）
    var others = list.filter(function (row) { return !isSelf(row); });
    var keep = select.value;
    select.innerHTML = others.map(function (row) {
      return '<option value="' + esc(row.id) + '">' + esc(row.id) + '</option>';
    }).join('');
    if (keep && others.some(function (row) { return row.id === keep; })) select.value = keep;
    else if (others.length) select.value = others[0].id;
  }

  function renderMessages() {
    var box = document.getElementById('peerMessages');
    box.innerHTML = (state.messages || []).slice(-50).map(function (row) {
      var failed = row.status && row.status !== 'delivered' && row.status !== 'blocked';
      var label = row.from === 'human' || row.from === 'panel' ? '人' : row.from;
      var badge = '<span class="peer-badge" data-from="' + esc(row.from) + '">'
        + esc(label) + '</span>';
      return '<div class="peer-msg" data-failed="' + (failed ? '1' : '0') + '">'
        + '<div class="peer-meta">' + badge + '→ ' + esc(row.to) + ' · ' + esc(row.kind)
        + (row.deliver_mode && row.deliver_mode !== 'queue' ? ' · ' + esc(row.deliver_mode) : '')
        + ' · ' + esc(row.status || '') + '</div>' + esc(row.text) + '</div>';
    }).join('') || '<div class="peer-meta">还没有消息</div>';
    box.scrollTop = box.scrollHeight;
  }

  function refreshRoster() {
    return request('roster').then(function (resp) { return resp.json(); }).then(function (data) {
      if (!data || !data.ok) throw new Error((data && data.error) || '名册读取失败');
      state.roster = data.rows || [];
      renderRoster(state.roster);
      fillDraftTargets();
      document.getElementById('peerStatus').textContent =
        '名册 ' + state.roster.length + ' 个 · ' + (data.enabled ? '协作已开启' : '协作未开启');
    });
  }

  function refreshMessages() {
    return request('messages?since=0&limit=200').then(function (resp) { return resp.json(); })
      .then(function (data) {
        if (!data || !data.ok) throw new Error((data && data.error) || '消息读取失败');
        state.messages = data.rows || [];
        renderMessages();
      });
  }

  function refreshBoard() {
    return fetch(peerUrl('board?lines=120')).then(function (resp) { return resp.json(); })
      .then(function (data) {
        if (!data || !data.ok) throw new Error((data && data.error) || '看板读取失败');
        state.board = data.lines || [];
        var box = document.getElementById('peerBoard');
        box.innerHTML = state.board.map(function (line) {
          var row = null;
          try { row = JSON.parse(line); } catch (error) { row = null; }
          if (!row || typeof row !== 'object') {
            return '<div class="peer-board-item"><div class="claim">' + esc(line) + '</div></div>';
          }
          var type = String(row.type || row.kind || 'note');
          var from = String(row.from || row.source || '');
          var claim = String(row.claim || row.text || row.title || row.message || row.summary || '');
          var time = row.ts ? new Date(Number(row.ts) * 1000).toLocaleString() : '';
          return '<div class="peer-board-item"><div class="peer-meta">'
            + '<span class="peer-badge" data-from="' + esc(from) + '">' + esc(type) + '</span>'
            + esc(from) + (time ? ' · ' + esc(time) : '') + '</div>'
            + '<div class="claim">' + esc(claim) + '</div>'
            + '<details><summary>原文</summary><pre>' + esc(line) + '</pre></details></div>';
        }).join('') || '<div class="peer-board-item"><div class="claim">（看板还是空的）</div></div>';
      });
  }

  function renderDrafts() {
    var badge = document.getElementById('peerDraftsBadge');
    var count = state.drafts.length;
    badge.textContent = '待派工 ' + count;
    badge.dataset.on = count ? '1' : '0';
    var tabBadge = document.getElementById('peerBadge');
    if (tabBadge) {
      tabBadge.textContent = count ? String(count) : '';
      tabBadge.hidden = !count;
    }
    var box = document.getElementById('peerDrafts');
    box.innerHTML = state.drafts.map(function (draft) {
      var editing = state.editing === draft.id;
      var head = '<div class="peer-draft" data-id="' + esc(draft.id) + '">'
        + '<div class="title">' + esc(draft.title) + '</div>'
        + '<div class="line">目标：' + esc(draft.target)
        + (draft.why ? ' · ' + esc(draft.why.slice(0, 60)) : '') + '</div>';
      if (editing) {
        head += '<input data-field="title" value="' + esc(draft.title) + '" />'
          + '<input data-field="why" value="' + esc(draft.why) + '" placeholder="为什么派" />'
          + '<input data-field="accept" value="' + esc(draft.accept) + '" placeholder="验收标准" />'
          + '<textarea data-field="body" placeholder="正文">' + esc(draft.body) + '</textarea>';
      } else if (draft.body) {
        head += '<div class="line">' + esc(draft.body.slice(0, 160)) + '</div>';
      }
      var acts = editing
        ? '<button data-act="save">保存</button><button data-act="cancel">取消</button>'
          + '<button data-act="approve">保存并发送</button>'
        : '<button data-act="approve">发送</button><button data-act="edit">编辑</button>'
          + '<button data-act="discard">丢弃</button>';
      return head + '<div class="acts">' + acts + '</div></div>';
    }).join('');
  }

  function refreshDrafts() {
    return request('drafts?status=pending').then(function (resp) { return resp.json(); })
      .then(function (data) {
        if (!data || !data.ok) throw new Error((data && data.error) || '草稿读取失败');
        state.drafts = data.rows || [];
        renderDrafts();
      });
  }

  function draftPost(path, payload) {
    return request(path, { method: 'POST', body: JSON.stringify(payload || {}) })
      .then(function (resp) { return resp.json(); });
  }

  function fieldsOf(card) {
    var fields = {};
    card.querySelectorAll('[data-field]').forEach(function (node) { fields[node.dataset.field] = node.value; });
    return fields;
  }

  function draftAction(act, id, card) {
    setError('');
    if (act === 'edit') { state.editing = id; renderDrafts(); return; }
    if (act === 'cancel') { state.editing = ''; renderDrafts(); return; }
    var done = function (data) {
      if (!data || !data.ok) throw new Error((data && (data.error || data.code)) || '操作失败');
      state.editing = '';
      return Promise.all([refreshDrafts(), refreshMessages()]);
    };
    var fail = function (error) { setError('派工操作失败：' + String(error && error.message || error)); };
    if (act === 'discard') {
      draftPost('dispatch/' + encodeURIComponent(id) + '/discard', { by: 'panel' }).then(done).catch(fail);
      return;
    }
    if (act === 'save') {
      draftPost('dispatch/' + encodeURIComponent(id) + '/update', fieldsOf(card)).then(done).catch(fail);
      return;
    }
    // approve：编辑态先保存字段，再带最新 body 发送
    var fields = card ? fieldsOf(card) : null;
    var chain = fields && Object.keys(fields).length
      ? draftPost('dispatch/' + encodeURIComponent(id) + '/update', fields)
      : Promise.resolve({ ok: true });
    chain.then(function (saved) {
      if (saved && saved.ok === false) throw new Error(saved.error || '保存失败');
      return draftPost('dispatch/' + encodeURIComponent(id) + '/approve',
        { by: 'panel', body: fields && fields.body !== undefined ? fields.body : undefined });
    }).then(done).catch(fail);
  }

  function fillDraftTargets() {
    var select = document.getElementById('draftTarget');
    if (!select) return;
    var others = state.roster.filter(function (row) { return !isSelf(row); });
    var keep = select.value;
    select.innerHTML = others.map(function (row) {
      return '<option value="' + esc(row.id) + '">' + esc(row.id) + '</option>';
    }).join('');
    if (keep && others.some(function (row) { return row.id === keep; })) select.value = keep;
    else if (others.length) select.value = others[0].id;
  }

  function createDraftFromForm() {
    var title = String(document.getElementById('draftTitle').value || '').trim();
    var target = String(document.getElementById('draftTarget').value || '').trim();
    if (!title || !target) { setError('派工至少要有目标与标题'); return; }
    draftPost('draft', {
      from: 'human', target: target, title: title,
      why: document.getElementById('draftWhy').value,
      accept: document.getElementById('draftAccept').value,
      body: document.getElementById('draftBody').value,
    }).then(function (data) {
      if (!data || !data.ok) throw new Error((data && data.error) || '建草稿失败');
      ['draftTitle', 'draftWhy', 'draftAccept', 'draftBody'].forEach(function (id) {
        document.getElementById(id).value = '';
      });
      document.getElementById('peerDraftForm').hidden = true;
      return Promise.all([refreshDrafts(), refreshMessages()]);
    }).catch(function (error) { setError('建草稿失败：' + String(error && error.message || error)); });
  }

  function refreshAll() {
    if (state.tab === 'board') {
      refreshBoard().then(function () { setError(''); })
        .catch(function (error) { setError('看板读取失败：' + String(error && error.message || error)); });
      return;
    }
    Promise.all([refreshRoster(), refreshMessages(), refreshDrafts()]).then(function () { setError(''); })
      .catch(function (error) {
        setError('协作页签连不上宿主：' + String(error && error.message || error)
          + (host ? '' : '\n（没有 host 来源：请从 DSH 右侧栏打开）'));
      });
  }

  function send() {
    var textEl = document.getElementById('peerText');
    var toEl = document.querySelector('#peerTo select');
    var text = String(textEl.value || '').trim();
    var to = String(toEl.value || '').trim();
    if (!to) { setError('先选一个目标智能体'); return; }
    if (!text) { setError('消息不能为空'); return; }
    setError('');
    var button = document.getElementById('peerSend');
    button.disabled = true;
    request('send', { method: 'POST', body: JSON.stringify({ from: 'human', to: to, kind: 'info', text: text }) })
      .then(function (resp) { return resp.json(); })
      .then(function (data) {
        if (!data || !data.ok) throw new Error((data && (data.error || data.code)) || '发送失败');
        textEl.value = '';
        return refreshMessages();
      })
      .catch(function (error) { setError('发送失败：' + String(error && error.message || error)); })
      .finally(function () { button.disabled = false; });
  }

  function switchPeerView(which) {
    state.tab = which;
    document.getElementById('peerMessages').hidden = which !== 'messages';
    document.getElementById('peerComposer').hidden = which !== 'messages';
    document.getElementById('peerTo').hidden = which !== 'messages';
    document.getElementById('peerDraftsBar').hidden = which !== 'messages';
    document.getElementById('peerDrafts').hidden = which !== 'messages';
    document.getElementById('peerDraftForm').hidden = true;
    document.getElementById('peerBoardView').hidden = which !== 'board';
    document.querySelectorAll('#peerSubtabs button').forEach(function (node) {
      node.dataset.active = node.dataset.kind === which ? '1' : '0';
    });
    refreshAll();
  }

  function build() {
    var tabsBar = document.getElementById('tabs');
    var paneChannel = document.getElementById('paneChannel');
    var paneSerial = document.getElementById('paneSerial');
    if (!tabsBar || !paneChannel || !paneSerial || document.getElementById('panePeer')) return;

    // 1) 把「协作」追加进现有 #tabs（和串口收发/AI 通道同一个容器，沿用 .tab 样式）
    var button = document.createElement('button');
    button.className = 'tab';
    button.type = 'button';
    button.dataset.pane = 'peer';
    button.textContent = '协作';
    var tabBadge = document.createElement('span');
    tabBadge.id = 'peerBadge';
    tabBadge.hidden = true;
    button.appendChild(tabBadge);
    tabsBar.appendChild(button);

    // 2) 内容做成 #panePeer（#paneSerial / #paneChannel 的兄弟），不做浮动/固定定位
    var pane = document.createElement('div');
    pane.id = 'panePeer';
    pane.className = 'pane';
    pane.hidden = true;
    pane.innerHTML = [
      '<div id="peerSubtabs">',
      '  <button type="button" data-kind="messages" data-active="1">消息</button>',
      '  <button type="button" data-kind="board" data-active="0">看板</button>',
      '</div>',
      '<div id="peerDraftsBar">',
      '  <span id="peerDraftsBadge" data-on="0">待派工 0</span>',
      '  <button id="peerNewDraft" type="button">+ 新建派工</button>',
      '</div>',
      '<div id="peerDrafts"></div>',
      '<div id="peerDraftForm" hidden>',
      '  <select id="draftTarget"></select>',
      '  <input id="draftTitle" placeholder="标题（一句话）" />',
      '  <input id="draftWhy" placeholder="为什么派（可选）" />',
      '  <input id="draftAccept" placeholder="验收标准（可选）" />',
      '  <textarea id="draftBody" placeholder="正文（可选）"></textarea>',
      '  <div style="display:flex;gap:6px">',
      '    <button id="draftSave" type="button">建草稿</button>',
      '    <button id="draftCancel" type="button">取消</button>',
      '  </div>',
      '</div>',
      '<div id="peerRoster"></div>',
      '<div id="peerError"></div>',
      '<div id="peerMessages"></div>',
      '<div id="peerBoardView" hidden><div id="peerBoard"></div></div>',
      '<div id="peerComposer">',
      '  <textarea id="peerText" placeholder="给另一个智能体发消息（Enter 发送，Shift+Enter 换行）"></textarea>',
      '  <div id="peerTo">发给 <select></select></div>',
      '  <button id="peerSend" type="button">发送</button>',
      '</div><div id="peerStatus"></div>',
    ].join('');
    paneChannel.parentNode.insertBefore(pane, paneChannel.nextSibling);

    var showPane = function () {
      paneSerial.hidden = true;
      paneChannel.hidden = true;
      pane.hidden = false;
      document.documentElement.dataset.peerPane = '1';
      [].forEach.call(tabsBar.querySelectorAll('.tab'), function (tab) {
        tab.classList.toggle('active', tab === button);
      });
      refreshAll();
      if (!state.timer) state.timer = setInterval(refreshAll, 3000);
    };
    var hidePane = function () {
      pane.hidden = true;
      delete document.documentElement.dataset.peerPane;
      if (state.timer) { clearInterval(state.timer); state.timer = null; }
    };
    button.addEventListener('click', showPane);
    tabsBar.addEventListener('click', function (event) {
      var tab = event.target.closest ? event.target.closest('.tab') : null;
      if (tab && tab !== button) hidePane();
    });

    pane.querySelectorAll('#peerSubtabs button').forEach(function (sub) {
      sub.addEventListener('click', function () { switchPeerView(sub.dataset.kind); });
    });
    document.getElementById('peerSend').addEventListener('click', send);
    document.getElementById('peerText').addEventListener('keydown', function (event) {
      if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); send(); }
    });
    document.getElementById('peerNewDraft').addEventListener('click', function () {
      var form = document.getElementById('peerDraftForm');
      form.hidden = !form.hidden;
      if (!form.hidden) document.getElementById('draftTitle').focus();
    });
    document.getElementById('draftCancel').addEventListener('click', function () {
      document.getElementById('peerDraftForm').hidden = true;
    });
    document.getElementById('draftSave').addEventListener('click', createDraftFromForm);
    document.getElementById('peerDrafts').addEventListener('click', function (event) {
      var action = event.target.closest('button[data-act]');
      if (!action) return;
      var card = action.closest('.peer-draft');
      draftAction(action.dataset.act, card.dataset.id, card);
    });
    // &tab=peer 直接落到协作页签（窄屏截图/深链用）
    if (params.get('tab') === 'peer') showPane();
  }

  function boot() {
    if (document.getElementById('panePeer')) return;
    // 开关没开就不出现「协作」页签（也不碰现有页签/主区）
    request('roster').then(function (resp) { return resp.json(); }).then(function (data) {
      if (!data || !data.ok || !data.enabled) return;
      build();
      setError('');
      // app.js 是 module（在经典脚本之后执行），可能稍后重建 main：页签被冲掉就重挂一次
      var main = document.querySelector('main');
      if (main && !state.observer) {
        state.observer = new MutationObserver(function () {
          if (!document.getElementById('panePeer')) {
            state.observer.disconnect(); state.observer = null; build();
          }
        });
        state.observer.observe(main, { childList: true });
      }
    }).catch(function () { /* 宿主没开协作就不显示 */ });
  }

  function scheduleBoot() { setTimeout(boot, 350); }
  if (document.readyState === 'complete') scheduleBoot();
  else window.addEventListener('load', scheduleBoot);
})();
