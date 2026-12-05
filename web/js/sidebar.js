import { tr } from './i18n.js';
/**
 * 侧栏控件（1.26：从 app.js 摘出来，app.js 只剩 105 行余量，再涨 5 行就踩线）
 *
 * 管四件事，全部是"改了之后发一个请求、然后重画"：
 *   ① 控制权按钮（交给AI / 暂停AI / 继续AI / 人类接管）
 *   ② 连接模式（轻模式 / 监视）
 *   ③ 显示模式（文字 / 十六进制）
 *   ④ 定时发送表单 + 暂停/恢复 + 彻底退出
 *
 * 为什么用回调而不是直接 import app.js 的东西：这些动作都要"读当前状态"或"改本文件的状态"
 * （`lastState`、`dispMode`、`pollTimer`）。跨文件去拿那三个变量，等于把 app.js 拆了个寂寞。
 * 所以只收回调：
 *   getRunning()      → 当前后台循环是否在跑（暂停/恢复按钮要按它选动作）
 *   onDispMode(mode)  → 显示模式变了（app.js 要记住并改输入框提示）
 *   tick()            → 立刻轮询一次
 *   stopPolling()     → 彻底退出后停掉轮询
 */

import { $, post, pushEvent, errLine } from './core.js';

export function initSidebar(opts) {
  var o = opts || {};
  var getRunning = o.getRunning || function () { return false; };
  var onDispMode = o.onDispMode || function () {};
  var tick = o.tick || function () {};
  var stopPolling = o.stopPolling || function () {};

  /* ① 控制权：四个按钮共用一套处理，动作在 data-action 上 */
  // 1.112：只绑**带 data-action 的**按钮。状态开关（#controlstate）现在也是 <button>，
  // 一并绑上会发出 action=undefined 的请求（实测报 "/control 需要一个 action 字段"）。

  document.querySelectorAll('#controlbar button[data-action]').forEach(function (btn) {


  btn.addEventListener('click', function () {
      post('/control', { action: btn.dataset.action }).then(function (data) {
        // 控制权变化本身由 renderStatus → 轨道统一显示，这里不再往数据区写
        if (!data.ok) { pushEvent('bad', errLine(data.error)); return; }
        if (data.note) pushEvent('', data.note);
        if (data.port_action === 'released') {
          pushEvent('', '已释放串口，可以打开串口助手了');
        } else if (data.port_action === 'acquired') {
          pushEvent('', '已重新占用串口（监视模式）');
        } else if (typeof data.port_action === 'string' && data.port_action.indexOf('failed') === 0) {
          pushEvent('bad', '串口未能重新占用：' + data.port_action);
        }
        tick();
      });
    });
  });

  /* ② 连接模式 */
  document.querySelectorAll('input[name=wmode]').forEach(function (r) {
    r.addEventListener('change', function () {
      post('/mode', { mode: r.value }).then(function (data) {
        if (!data.ok) { pushEvent('bad', errLine(data.error)); return; }
        pushEvent('', '已切到' + (data.mode === 'watch' ? '监视模式（占口）' : '轻模式（不占口）'));
        tick();
      });
    });
  });

  /* ③ 显示模式：只影响前端怎么显示，不用发请求 */
  document.querySelectorAll('input[name=disp]').forEach(function (r) {
    r.addEventListener('change', function () {
      onDispMode(r.value);
      $('cmd').placeholder = tr(r.value === 'hex'
        ? '十六进制，如 AA 55 01 00，回车发送'
        : '输入指令后回车发送');
    });
  });

  /* ④ 定时发送：任何一个字段变了就整份提交（后端按"没传就不改"合并） */
  function pushWatch() {
    post('/watch', {
      send_enabled: $('sendEnabled').checked,
      check_enabled: $('checkEnabled').checked,
      check_source: $('checkSource').value,
      command: $('watchCommand').value,
      interval_ms: parseInt($('watchInterval').value, 10) || 1000
    }).then(function (data) {
      if (!data.ok) pushEvent('bad', errLine(data.error));
      else tick();
    });
  }
  ['sendEnabled', 'checkEnabled', 'checkSource', 'watchCommand', 'watchInterval']
    .forEach(function (id) {
      var el = $(id);
      if (el) el.addEventListener('change', pushWatch);
    });

  /* ⑤ 暂停 / 恢复 与 彻底退出 分开 */
  $('btnPausePort').addEventListener('click', function () {
    var running = !!getRunning();
    var path = running ? '/port/pause' : '/port/resume';
    post(path, {}).then(function (data) {
      if (!data.ok) { pushEvent('bad', errLine(data.error)); return; }
      if (running) {
        pushEvent('', '已暂停并释放串口（网页仍可用）');
      } else if (data.acquired) {
        pushEvent('', '已重新占用串口');
      } else {
        pushEvent('', '未占用串口：控制权不在 AI 或当前是轻模式');
      }
      tick();
    });
  });

  $('btnExit').addEventListener('click', function () {
    if (!confirm('彻底退出？网页将关闭，串口会释放。\n（只想临时把串口让给别的程序，请用「暂停并释放串口」）')) return;
    post('/shutdown', {}).then(function () {
      document.body.innerHTML =
        '<div style="padding:40px;font:16px/1.8 monospace;color:var(--fg)">' +
        '<h2 style="color:var(--human)">鲸歌已退出</h2>' +
        '<p>HTTP 服务已停止，串口已释放。可以关闭这个标签页。</p>' +
        '<p style="color:var(--muted)">需要时重新运行：python bridge.py web --scene &lt;场景&gt;</p></div>';
      stopPolling();
    });
  });
}


/* 值守按钮（2026-11-14）：点一下开始 30 分钟值守，再点结束。
 * 值守期间 AI 调 serial_close / webctl close / watch stop / daemon stop 都会被拒，
 * 每次工具返回还会带一句 your_job（见 serial_bridge/guard.py）。 */
(function () {
  var btn = document.getElementById('guardBtn');
  if (!btn) return;
  var info = { active: false, minutes_left: 0 };

  // 2026-11-15（用户）：明确的「立即结束值守」——只绑一次，别放进 paint()
  var guardStopBtn = document.getElementById('guardStopBtn');
  if (guardStopBtn) {
    guardStopBtn.addEventListener('click', function () {
      guardStopBtn.disabled = true;
      fetch('/guard', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'stop', via: 'button' }),
      }).then(function (r) { return r.json(); })
        .then(function (data) { apply(data); })
        .catch(function () {})
        .then(function () { guardStopBtn.disabled = false; });
    });
  }

  function paint() {
    var who = info.started_by === 'human' ? '（你开的）'
      : (info.started_by ? '（' + info.started_by + ' 开的）' : '');
    // 显隐：值守中显示「立即结束」，未值守显示「开始值守」
    var stopBtn = document.getElementById('guardStopBtn');
    if (stopBtn) { stopBtn.hidden = !info.active; }

  var extendBtn = document.getElementById('guardExtendBtn');
    if (extendBtn) {
      extendBtn.hidden = !info.active;
      if (info.active) extendBtn.textContent = tr('续时');
    }
    // 2026-11-15（用户）：值守中不靠"再点同一个开关"，而是显示一个明确的「立即结束值守」
    var stopBtn = document.getElementById('guardStopBtn');
    if (stopBtn) { stopBtn.hidden = !info.active; }
    btn.hidden = !!info.active;
    btn.textContent = tr('开始值守');
    btn.title = '点一下：你跟我说话时自动进入值守模式';
    btn.classList.toggle('on', !!info.active);
  }

  var guardUntil = 0;   // 本地的到期时刻（毫秒），每秒自己减

  function paintCountdown() {
    var el = document.getElementById('guardCountdown');
    if (!el) return;
    if (!info.active) { el.hidden = true; el.textContent = ''; return; }
    var left = Math.max(0, Math.round((guardUntil - Date.now()) / 1000));
    var m = Math.floor(left / 60);
    var s = left % 60;
    el.hidden = false;
    el.textContent = (m > 0 ? (m + ':' + String(s).padStart(2, '0')) : (left + ' 秒'));
    el.classList.toggle('low', left <= 30);
    if (left <= 0) { poll(); }
  }

  function apply(data) {
    var g = (data && (data.guard || (data.data && data.data.guard))) || null;
    if (g && typeof g.active === 'boolean') {
      var wasActive = info.active;
      info.active = g.active;
      info.minutes_left = g.minutes_left || 0;
      info.started_by = g.started_by || '';
      // 后端给 seconds_left 时用它校准本地倒计时；否则按 minutes_left 推
      var secs = (typeof g.seconds_left === 'number') ? g.seconds_left : (g.minutes_left || 0) * 60;
      guardUntil = Date.now() + secs * 1000;
      paint();
      paintCountdown();
      if (!wasActive && info.active) { /* 刚开 */ }
    }
  }

  setInterval(paintCountdown, 1000);

  var wakeRows = [];
  var selectedSession = '';
  var filtering = false;   // 用户是否正在用输入框搜索

  function wakeLabel(row) {
    var parts = [String(row.title || String(row.sessionId || '').slice(-6))];
    if (row.updatedAt) {
      var mins = Math.max(0, Math.round((Date.now() - Number(row.updatedAt)) / 60000));
      parts.push(mins < 1 ? '刚刚' : (mins + ' 分钟前'));
    }
    if (row.running) { parts.push('运行中'); }
    return parts.join(' · ');
  }

  function renderWakeList() {
    var list = document.getElementById('wakeList');
    var search = document.getElementById('wakeSearch');
    if (!list) return;
    // 只有"正在打字"才当搜索词；否则输入框里是当前会话标题，不能拿来过滤
    var q = filtering ? String((search && search.value) || '').trim().toLowerCase() : '';
    list.innerHTML = '';
    var shown = wakeRows.filter(function (row) {
      return !q || wakeLabel(row).toLowerCase().indexOf(q) >= 0;
    });
    if (!shown.length) {
      var none = document.createElement('div');
      none.className = 'wake-item';
      none.style.opacity = '.6';
      none.textContent = wakeRows.length ? '没有匹配的会话' : '还没有候选会话';
      list.appendChild(none);
      return;
    }
    shown.forEach(function (row) {
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'wake-item' + (String(row.sessionId) === selectedSession ? ' on' : '');
      btn.textContent = wakeLabel(row);
      btn.addEventListener('click', function () {
        selectedSession = String(row.sessionId || '');
        if (search) { search.value = String(row.title || ''); }
        filtering = false;
        list.hidden = true;
        renderWakeList();
      });
      list.appendChild(btn);
    });
  }

  function fillTargets(data) {
    var rows = (data && data.wake_targets) || [];
    var current = (data && data.wake_target) || '';
    if (rows.length) { wakeRows = rows; }
    else if (current) { wakeRows = [{ sessionId: current, title: '(未知会话)' }]; }
    if (!selectedSession || !wakeRows.some(function (r) { return String(r.sessionId) === selectedSession; })) {
      selectedSession = current || String((wakeRows[0] || {}).sessionId || '');
    }
    var search = document.getElementById('wakeSearch');
    var hit = wakeRows.filter(function (r) { return String(r.sessionId) === selectedSession; })[0];
    if (search && hit && !search.value) { search.value = String(hit.title || ''); }
    renderWakeList();
  }

  (function bindWakePick() {
    var search = document.getElementById('wakeSearch');
    var pick = document.getElementById('wakePickBtn');
    var list = document.getElementById('wakeList');
    if (!search || !pick || !list) return;
    pick.addEventListener('click', function (e) {
      e.stopPropagation();
      list.hidden = !list.hidden;
      if (!list.hidden) {
        filtering = false;          // 展开时先看全部
        renderWakeList();
      }
    });
    search.addEventListener('input', function () {
      filtering = true;             // 开始打字才是搜索
      list.hidden = false;
      renderWakeList();
    });
    search.addEventListener('focus', function () {
      filtering = false;            // 聚焦不筛，输入框里是标题
      list.hidden = false;
      renderWakeList();
    });
    document.addEventListener('click', function (e) {
      if (!list.hidden && !e.target.closest('.wake-pick')) { list.hidden = true; }
    });
  })();

  function poll() {
    fetch('/status').then(function (r) { return r.json(); })
      .then(function (data) { apply(data); fillTargets(data); }).catch(function () {});
  }

  function minutesWanted() {
    var box = document.getElementById('guardMinutes');
    var value = parseInt(box && box.value, 10);
    if (!value || value < 1) return 5;
    return Math.min(600, value);
  }

  // 2026-11-15：这两段必须留在值守 IIFE 里（外面看不见 minutesWanted / btn）
    function showWakeResult() {
    var out = document.getElementById('wakeHint');
    if (!out) return;
    setTimeout(function () {
      fetch('/status').then(function (r) { return r.json(); }).then(function (data) {
        var w = data && data.last_wake;
        if (!w) { return; }
        var sid = String(w.target || '').slice(-6);
        var text = '';
        var who = w.target_title || (w.target ? String(w.target).slice(-6) : '会话');
        if (w.result === 'ok') {
          // 对面 16:30：空闲时当轮就办（steer），忙时排队（queue）—— 要让人看得出来
          text = w.mode === 'queue'
            ? ('AI 正在执行，已排队（' + who + '）')
            : ('已请 AI 回来（' + who + '）');
          if (w.page === 'opened') { text += ' · 页面已起来'; }
        } else if (w.result === 'no_session') {
          text = '叫醒失败：没找到可叫的会话（先调一次串口工具再点）';
        } else if (w.result === 'error') {
          text = '叫醒失败：' + (w.reason || '未知原因');
        }
        if (!text) { return; }
        out.textContent = text;
        out.hidden = false;
        setTimeout(function () { out.hidden = true; }, 12000);
      }).catch(function () {});
    }, 4000);
  }

  var extendBtn = document.getElementById('guardExtendBtn');
  if (extendBtn) {
    extendBtn.addEventListener('click', function () {
      extendBtn.disabled = true;
      fetch('/guard', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'extend', minutes: minutesWanted() }),
      }).then(function (r) { return r.json(); }).then(function (data) {
        if (data && data.ok && data.guard) { apply(data.guard); }
      }).catch(function () {}).then(function () { extendBtn.disabled = false; });
    });
  }

  btn.addEventListener('click', function () {
    // via=button 只有真人点按钮才有；脚本/curl 打这个接口没这个标记 -> 不注入
    var body = { action: info.active ? 'stop' : 'start', minutes: minutesWanted(), via: 'button' };
    if (selectedSession) { body.session = selectedSession; }
    // B70：点击后 200ms 内必须给出"启动中"的反馈，并禁用重复点击
    var wasText = btn.textContent;
    btn.disabled = true;
    btn.classList.add('busy');
    btn.textContent = info.active ? '正在结束值守…' : '正在启动值守…';
    fetch('/guard', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then(function (r) { return r.json(); }).then(function (data) {
      // 2026-11-15（对面 17:20）：必须先 fetch 成功、再显示结果 —— 顺序反了就永远不发请求
      apply(data);
      showWakeResult();
      var g = (data && (data.guard || (data.data && data.data.guard))) || null;
      if (!data || !data.ok) {
        btn.textContent = '失败：' + ((data && data.error && (data.error.message || data.error.kind)) || '未知原因');
        setTimeout(function () { btn.textContent = wasText; btn.classList.remove('busy'); btn.disabled = false; }, 4000);
        return;
      }
      btn.classList.remove('busy');
      btn.disabled = false;
      paint();
    }).catch(function (exc) {
      btn.textContent = '失败：' + ((exc && exc.message) || '网络错误');
      setTimeout(function () { btn.textContent = wasText; btn.classList.remove('busy'); btn.disabled = false; }, 4000);
    });
  });

  paint();
  poll();
  setInterval(poll, 5000);
})();
