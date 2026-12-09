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

  var state = { roster: [], messages: [], board: [], tab: 'messages', timer: null };

  var style = document.createElement('style');
  style.textContent = [
    '#wsTabs{display:flex;gap:6px;align-items:center;padding:4px 8px;border-bottom:1px solid rgba(128,128,128,.2)}',
    '#wsTabs button{border:0;background:transparent;color:var(--muted,#8a9099);font:13px system-ui;',
    'padding:4px 8px;border-radius:6px;cursor:pointer}',
    '#wsTabs button[data-active="1"]{color:var(--fg,#dfe7f5);background:rgba(91,140,255,.16)}',
    '#wsPeerView{display:flex;flex-direction:column;height:100%;min-height:0;overflow-x:hidden}',
    '#wsPeerView[hidden]{display:none}',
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
    '#peerMessages[hidden],#peerComposer[hidden],#peerTo[hidden],#peerBoardView[hidden]{display:none!important}',
    '.peer-msg{border-left:3px solid rgba(91,140,255,.45);padding:2px 6px;font-size:12px;',
    'white-space:pre-wrap;word-break:break-word;max-width:100%}',
    '.peer-msg[data-failed="1"]{border-left-color:#d9534f}',
    '.peer-meta{display:flex;gap:6px;align-items:center;font-size:11px;color:var(--muted,#8a9099);margin-bottom:2px}',
    '.peer-badge{border-radius:4px;padding:0 5px;font-size:10px;line-height:16px;border:1px solid rgba(128,128,128,.4)}',
    '.peer-badge[data-from="lead"]{border-color:#e0b050;color:#e0b050}',
    '.peer-badge[data-from="dev"]{border-color:#5b8cff;color:#9db8ff}',
    '.peer-badge[data-from="panel"]{border-color:#8a9099;color:#c0c6cf}',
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
    '#peerBoard{white-space:pre-wrap;word-break:break-word;font:11px/1.5 ui-monospace,Consolas,monospace;',
    'color:var(--muted,#aab2bd);margin:0}',
    '#peerStatus{font-size:11px;color:var(--muted,#8a9099);padding:0 8px 6px}',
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
        + esc(row.id) + ' · ' + esc(tag) + '</span>';
    }).join('') || '<span class="peer-agent">名册为空</span>';
    var keep = select.value;
    select.innerHTML = list.map(function (row) {
      return '<option value="' + esc(row.id) + '">' + esc(row.id) + '</option>';
    }).join('');
    if (keep) select.value = keep;
  }

  function renderMessages() {
    var box = document.getElementById('peerMessages');
    box.innerHTML = (state.messages || []).slice(-50).map(function (row) {
      var failed = row.status && row.status !== 'delivered' && row.status !== 'blocked';
      var badge = '<span class="peer-badge" data-from="' + esc(row.from) + '">'
        + esc(row.from) + '</span>';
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
        document.getElementById('peerBoard').textContent = state.board.join('\n') || '（看板还是空的）';
      });
  }

  function refreshAll() {
    if (state.tab === 'board') {
      refreshBoard().then(function () { setError(''); })
        .catch(function (error) { setError('看板读取失败：' + String(error && error.message || error)); });
      return;
    }
    Promise.all([refreshRoster(), refreshMessages()]).then(function () { setError(''); })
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
    request('send', { method: 'POST', body: JSON.stringify({ from: 'panel', to: to, kind: 'info', text: text }) })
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
    document.getElementById('peerBoardView').hidden = which !== 'board';
    document.querySelectorAll('#peerSubtabs button').forEach(function (node) {
      node.dataset.active = node.dataset.kind === which ? '1' : '0';
    });
    refreshAll();
  }

  function build() {
    var main = document.querySelector('main');
    if (!main) return;
    var serial = document.createElement('div');
    serial.style.cssText = 'flex:1;min-height:0;display:flex;flex-direction:column;overflow:hidden';
    while (main.firstChild) serial.appendChild(main.firstChild);

    var tabs = document.createElement('div');
    tabs.id = 'wsTabs';
    tabs.innerHTML = '<button type="button" data-kind="serial" data-active="1">串口收发</button>'
      + '<button type="button" data-kind="peer" data-active="0">协作</button>';

    var peer = document.createElement('div');
    peer.id = 'wsPeerView';
    peer.hidden = true;
    peer.innerHTML = [
      '<div id="peerSubtabs">',
      '  <button type="button" data-kind="messages" data-active="1">消息</button>',
      '  <button type="button" data-kind="board" data-active="0">看板</button>',
      '</div>',
      '<div id="peerRoster"></div>',
      '<div id="peerError"></div>',
      '<div id="peerMessages"></div>',
      '<div id="peerBoardView" hidden><pre id="peerBoard"></pre></div>',
      '<div id="peerComposer">',
      '  <textarea id="peerText" placeholder="给另一个智能体发消息（Enter 发送，Shift+Enter 换行）"></textarea>',
      '  <div id="peerTo">发给 <select></select></div>',
      '  <button id="peerSend" type="button">发送</button>',
      '</div><div id="peerStatus"></div>',
    ].join('');
    main.appendChild(tabs);
    main.appendChild(serial);
    main.appendChild(peer);

    tabs.querySelectorAll('button').forEach(function (button) {
      button.addEventListener('click', function () {
        var peerMode = button.dataset.kind === 'peer';
        serial.hidden = peerMode;
        peer.hidden = !peerMode;
        tabs.querySelectorAll('button').forEach(function (node) {
          node.dataset.active = node === button ? '1' : '0';
        });
        if (peerMode) {
          refreshAll();
          if (!state.timer) state.timer = setInterval(refreshAll, 3000);
        } else if (state.timer) {
          clearInterval(state.timer);
          state.timer = null;
        }
      });
    });
    peer.querySelectorAll('#peerSubtabs button').forEach(function (button) {
      button.addEventListener('click', function () { switchPeerView(button.dataset.kind); });
    });
    document.getElementById('peerSend').addEventListener('click', send);
    document.getElementById('peerText').addEventListener('keydown', function (event) {
      if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); send(); }
    });
  }

  function boot() {
    if (document.getElementById('wsTabs')) return;
    // 开关没开就不出现「协作」页签（也不碰主区布局）
    request('roster').then(function (resp) { return resp.json(); }).then(function (data) {
      if (!data || !data.ok || !data.enabled) return;
      build();
      setError('');
      // app.js 是 module（在经典脚本之后执行），可能稍后重建 main：页签被冲掉就重挂一次
      var main = document.querySelector('main');
      if (main && !state.observer) {
        state.observer = new MutationObserver(function () {
          if (!document.getElementById('wsTabs')) { state.observer.disconnect(); state.observer = null; build(); }
        });
        state.observer.observe(main, { childList: true });
      }
    }).catch(function () { /* 宿主没开协作就不显示 */ });
  }

  function scheduleBoot() { setTimeout(boot, 350); }
  if (document.readyState === 'complete') scheduleBoot();
  else window.addEventListener('load', scheduleBoot);
})();
