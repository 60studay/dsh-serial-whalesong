import { $, api, post, errText, errLine, pushEvent, pushEventRaw, nowText } from '../js/core.js';
import { autoGrow } from '../js/layout.js';
import { refillPortControls } from './js/refill.js';
import { paintShared } from './js/share.js';
import { loadRules, onRulesSaved } from './js/rules.js';
import { pollChannel, bindShowAll } from './js/channel.js';
import { startViewerHeartbeat, setProbePorts } from './js/viewer.js';
import { initPortPicker } from './js/pickport.js';
import { initTheme } from './js/theme.js';
import { initSidebar } from './js/sidebar.js';
import { initTips } from './js/tips.js';
import { createConsoleView } from './js/console-view.js';
import { createFrameView } from './js/frames.js';
import { bindEchoToggle } from './js/echo-toggle.js';
import { initOtherSettings } from './js/settings-other.js';
import { initNotes } from './js/notes.js';
import { initComposer } from './js/composer.js';
import { initCommandPalette } from './js/cmdpalette.js';
import { initSceneGate, initSceneSwitch } from './js/scenegate.js';
import { initNotesRead } from './js/notesread.js';
import { initPortChips } from './js/portchips.js';
import { initPending, startWaiting } from './js/pending.js';
import { initAiChat } from './js/aichat.js';
import { createCountdown } from './js/countdown.js';
import { renderGuard } from './js/renderguard.js';
import { initControlToggle } from './js/controltoggle.js';
import { filterAlerts, dismissRule, getDismissedTs, setDismissedTs, alertKey } from './js/alerts.js';
import { paintAlertBar, hideAlertBar } from './js/alertbar.js';

/* 鲸歌网页逻辑 · 收发区 + 规则 + 启动（R2b 第一步之后剩下的部分）。
 * 基础设施在 js/core.js、配色和拖动在 js/layout.js，这里靠 import 用它们。
 * 1.19：看客心跳/失效自救 → js/viewer.js；选口那组动作 → js/pickport.js。
 */
  var consoleEl = $('console');
  var dispMode = 'text';
  var lastState = null;
  var probeResult = null;
  var curPort = '';
  var pageDead = false;
  var pollTimer = null;
  var lastAlertsRaw = [];
var lastAlertLineKey = '';    // 12:10：时间轨道里那条告警对应的 key
var lastAlertLineNode = null;  // 它的文本节点（计数增长时就地改）
var lastChoicePrompt = '';
var controlUntil = null;      // 1.44：人接管到什么时候（epoch 秒）
var controlBy = '';
var countdownTimer = null;
var countdown = null;
var notesRead = null;
var portChips = null;
var pendingBox = null;   // 16:45 B1: 待回答问题那一行   // 16:45 B2: 接了的端口那一行

  var lastStatus = { control: null, port: null, owner: null, alerts: 0, running: null };

  // 回显区行渲染（1.61 搬进 js/console-view.js）：徽章/时间/粘包规则都在那里
  var consoleView = createConsoleView({
    consoleEl: consoleEl,
    nowText: nowText,
    getPort: function () { return curPort; }
  });
  var append = consoleView.append, appendNote = consoleView.appendNote, appendTx = consoleView.appendTx;

  // 帧渲染（1.58/1.59/1.61）：去重记忆、历史载入都在 js/frames.js
  var statusLoaded = false;   // N6：首屏没拿到 /status 之前不画默认值

var frames = createFrameView({
    appendTx: function (who, cmd, ts) { appendTx(who, cmd, ts); },
    append: function (text, ts, port, fromLog) { append(text, ts, port, fromLog); },
    appendNote: function (text) { appendNote(text); },
    pushEvent: pushEvent,
    api: api,
    dispMode: function () { return dispMode; },
    divider: function (text) { consoleView.divider(text); },
    onClear: function () { consoleEl.textContent = ''; consoleView.resetRx(); }   // 切换重画用
  });

  /* ── 显示 ─────────────────────────────────────────────── */
  function renderPorts(data) {
    var sel = $('portSelect');
    var current = data.port || '';
    sel.innerHTML = '';
    (data.ports || []).forEach(function (p) {
      var opt = document.createElement('option');
      opt.value = p.device;
      opt.textContent = p.device + '  ' + (p.description || '');
      if (p.device === current) opt.selected = true;
      sel.appendChild(opt);
    });
    if (!sel.options.length) {
      var opt = document.createElement('option');
      opt.textContent = '（没有检测到串口）';
      opt.value = '';
      sel.appendChild(opt);
    }
    var bauds = data.bauds || [];
    var bsel = $('baudSelect');
    var curBaud = data.baud || 115200;
    bsel.innerHTML = '';
    bauds.forEach(function (b) {
      var o = document.createElement('option');
      o.value = b; o.textContent = b;
      if (b === curBaud) o.selected = true;
      bsel.appendChild(o);
    });
    if (bauds.indexOf(curBaud) === -1) {
      var o2 = document.createElement('option');
      o2.value = curBaud; o2.textContent = curBaud;
      o2.selected = true;
      bsel.appendChild(o2);
    }
  }

  var // 用户 11-13：人类接管 = 暂停（AI 停在这一步，不会自己重试）
  STATE_LABEL = { human: '暂停中（AI 已停）', ai: 'AI 托管', paused: '已暂停' };

  /* 12:50：出错不拖垮整页 —— 具体包装在 web/js/renderguard.js */
  function renderStatus(data) {
    return renderGuard(data, renderStatusBody, {
      pushEvent: pushEvent, $: $, STATE_LABEL: STATE_LABEL,
      paintNotes: notesRead ? notesRead.paint : null,
      paintPorts: portChips ? portChips.paint : null,
      paintPending: pendingBox ? pendingBox.render : null,
    });
  }

  function renderStatusBody(data) {
    window.__sbStatusRendered = true;   // N6：真正画过一次，index.html 的兜底才让位
    if (data && data.web_watching && data.web_watching.cleaned) {
      pushEvent('', '刚才那个页面实例已退出，记录已清理');
    }
    $('sceneName').textContent = '· ' + (data.scene || '');
    // 传输类型由后端给（transport），以后加 TCP / AI 通道时这里自动跟着变
    var tp = data.transport || {};
    var kindLabel = { serial: '串口', tcp: 'TCP', file: 'AI 通道' }[tp.type] || (tp.type || '串口');
    // 1.79：解析不出来时，页头**不许**装作"连着某个口"
    if (data.port_unresolved) {
      var cand = (data.resolve_candidates || []).join(' / ');
      var kind2 = (data.resolve_error || {}).kind || '';
      $('portPill').textContent = kind2 === 'ambiguous_device'
        ? ('未解析（歧义：' + (cand || '多个同型号口') + '）')
        : ('未解析（' + (kind2 || '没有可用口') + '）');
      $('portPill').dataset.unresolved = '1';
    } else {
      delete $('portPill').dataset.unresolved;
      $('portPill').textContent = kindLabel + ' ' + (data.port || '未连接') + ' @ ' + (data.baud || '?');
    }
    $('portPill').title = tp.frame ? (kindLabel + ' ' + (tp.frame || '')) : kindLabel;
    $('modePill').textContent = data.mode === 'watch' ? '监视模式（占口）' : '轻模式（不占口）';
    document.querySelector('input[name=wmode][value=' + (data.mode || 'light') + ']').checked = true;

    // 1.18：手动选的串口会活过重启，所以必须让它看得见、也必须能一键撤销。
    // 两块同型号板子（都是 CH340）时，用户最容易"不知道现在到底在用哪个"。
    var lock = $('portLock');
    if (lock) {
      var lockedCom = data.override_com || '';
      if (lockedCom) {
        lock.hidden = false;
        var lockText = $('portLockText');
        if (data.override_stale) {
          lockText.className = 'hint bad';
          lockText.textContent = '已锁定的 ' + lockedCom + ' 现在找不到了';
          lockText.title = '设备拔了或换了 USB 口。插上后重试，或点右边回到自动识别。';
        } else {
          lockText.className = 'hint';
          lockText.textContent = '已锁定 ' + lockedCom + '，重启后仍然生效';
          lockText.title = '这是你在页面上选的，不是 config.json 里写的';
        }
      } else {
        lock.hidden = true;
      }
    }

    // 定时节奏：数字全部来自 /status，前端**不自己算**（否则和真实发送会对不上）。
    // 用户上次就是"凭感觉觉得不对"却拿不出数字，这条就是为了让他能自己判。
    var statsEl = $('autoStats');
    if (statsEl) {
      var sent = Number(data.sent_count) || 0;
      var gap = Number(data.avg_gap_ms) || 0;
      var skipped = Number(data.sent_skipped) || 0;
      if (!sent && !skipped) {
        statsEl.textContent = '';
      } else {
        statsEl.textContent = '已发 ' + sent + ' 次' +
          (gap ? ' · 实际 ' + gap + ' ms' : '') +
          (skipped ? ' · 漏 ' + skipped : '');
      }
    }

    // 谁占着这个口。
    // 轻模式下后端**不探测**（打开 CH340 会拉 DTR/RTS，可能给板子来一次复位），
    // 只显示"状态未知"；想知道真答案就点这个胶囊，走 /port/probe 主动试一次。
    var owner = data.port_owner || {};
    refreshWaitButton(data.port_owner);
    var oe = $('portOwner');
    var OWNER_LABEL = { ours: '被本网页占用', other: '被其他程序占用', free: '可用', unknown: '轻模式（不占口）' };
    var shown = owner;
    if (probeResult && (Date.now() - probeResult.at) < 8000) shown = probeResult;
    oe.dataset.owner = shown.owner || 'unknown';
    // 1.68：被别的程序占着时，把"从何时起 / 多久了"直接写在胶囊上 ——
    // 只显示"被其他程序占用"看不出是刚发生还是已经挂了一小时。
    var label = OWNER_LABEL[shown.owner] || '—';
    if (shown.owner === 'other') {
      var sinceTxt = shown.since ? new Date(shown.since * 1000) : null;
      var dur = Number(shown.seconds) || 0;
      var durTxt = dur >= 60 ? (Math.floor(dur / 60) + ' 分钟') : (dur + ' 秒');
      label += '（' + (sinceTxt
        ? ('21'.length && (('0' + sinceTxt.getHours()).slice(-2) + ':' + ('0' + sinceTxt.getMinutes()).slice(-2)))
        : '刚才') + ' 起 · ' + durTxt + '）';
    }
    oe.textContent = label;

    // 1.69：占用 → 释放，两行都进状态轨道（带时长；这期间插件 0 条记录就提示可能被绕过）
    var prevOwner = lastStatus.owner;
    if (shown.owner === 'other' && prevOwner !== 'other') {
      pushEvent('bad', (shown.device || '串口') + ' 被其他程序占用'
        + (shown.since ? '（' + new Date(shown.since * 1000).toLocaleTimeString('zh-CN', { hour12: false }) + ' 起）' : '')
        + (shown.bypass_suspect ? '；这段时间插件没有收发记录（可能是别的串口工具，也可能是 AI 的临时脚本）' : ''));
    } else if (shown.owner !== 'other' && prevOwner === 'other') {
      var rel = Number(shown.released_after) || 0;
      var mm = Math.floor(rel / 60);
      var ss = rel % 60;
      pushEvent('', (shown.released_device || '串口') + ' 已释放（占用 '
        + (mm ? mm + ' 分 ' : '') + ss + ' 秒）'
        + (shown.released_bypass ? '；这段时间插件没有收发记录（别的工具或 AI 的临时脚本可能用过）' : ''));
    }
    lastStatus.owner = shown.owner;
    oe.title = (shown.detail || '')
      + (shown.owner === 'other' ? '\n进程名：' + (shown.process_name || '未知（Windows 不提供占用进程名）') : '')
      + (shown.bypass_suspect ? '\n这段时间插件没有收发记录：可能是别的串口工具，也可能是 AI 的临时脚本直接开了这个口' : '')
      + '\n（点一下检测占用）';
    oe.style.cursor = 'pointer';

    // 暂停/恢复按钮
    var running = !!data.watch_running;
    $('btnPausePort').textContent = running ? '暂停并释放串口' : '恢复占用';
    $('btnPausePort').disabled = false;
    $('pauseHint').textContent = data.hold_released_reason
      ? '已释放：' + data.hold_released_reason
      : (running ? '网页仍可用，只是把串口让给串口助手。' : '当前未占用串口，网页可正常使用。');

    refillPortControls($, data);   // N9：侧栏端口/波特率与顶部一致
    paintShared($, data, pushEvent);   // N17：同口多页面提示（带痕迹）
    var st = data.control || 'human';
    var el = $('controlstate');
    el.dataset.state = st;
    el.textContent = STATE_LABEL[st] || st;
    // 开关语义：AI 托管 = 开（checked），人类接管/暂停 = 关
    if (el.setAttribute) el.setAttribute('aria-checked', st === 'ai' ? 'true' : 'false');
    // 控制权真变了才弹一下（第一次渲染不算）
    if (lastStatus.control !== null && lastStatus.control !== st) pulse(el);
    // 按钮规则：
    //   目标状态 ≠ 当前 → 可用（合法迁移）
    //   目标状态 = 当前 → 也可用，点了给出"已经在你手中"的反馈
    //   其余方向非法 → 禁用并说明原因（不能出现"点了没反应"）
    if ($('btnAi')) $('btnAi').disabled     = false;
    if ($('btnPause')) $('btnPause').disabled = st !== 'ai';
    if ($('btnResume')) $('btnResume').disabled = st !== 'paused';
    if ($('btnHuman')) $('btnHuman').disabled  = false;
    if ($('btnAi')) $('btnAi').title     = st === 'ai' ? '已经是 AI 托管' : '';
    if ($('btnHuman')) $('btnHuman').title  = st === 'human' ? '已经是人工控制' : '';
    if ($('btnPause')) $('btnPause').title = st === 'ai' ? '' : '只有 AI 托管时才能暂停 AI';
    if ($('btnResume')) $('btnResume').title = st === 'paused' ? '' : '只有已暂停时才能继续 AI';

    var CONTROL_HINT = {
      human: '人工控制：AI 不能发命令，你可以直接用串口助手',
      ai: 'AI 托管：AI 可以发命令，人类发任何命令会立刻收回控制权',
      paused: '已暂停：谁都不发，点[继续AI]或[人类接管]恢复'
    };
    var ch = $('controlhint');
    // 用户 11-13 定：人类接管 = **暂停**（AI 停在这一步，不会自己重试）
    if (ch && st === 'human') ch.setAttribute('data-tip',
      '暂停中：AI 已停在这一步，不会重试。点「交给AI」后从下一步继续。');
    if (ch) {
      // 1.23：解释改成角标，文字写进 data-tip（气泡内容）和 aria-label（读屏）
      var tipText = CONTROL_HINT[st] || '';
      ch.setAttribute('data-tip', tipText);
      ch.setAttribute('aria-label', tipText);
    }

    var w = data.watch || {};
    // ⚠️ 用户正在编辑表单时**不许用轮询的值覆盖他**。
    // /status 每 700ms 拉一次，以前这里无条件写回，等于"根本改不了"：
    // 删掉一位数字，0.7 秒后它自己跳回来（用户实测报的 bug）。
    // 只跳过**表单控件**；规则列表、告警、状态胶囊这些只读展示照常刷新，
    // 否则用户改完规则看不到变化。
    var ae = document.activeElement;
    var editingForm = ae && /^(INPUT|SELECT|TEXTAREA)$/.test(ae.tagName);
    if (!editingForm) {
      $('sendEnabled').checked = !!w.send_enabled;
      $('checkEnabled').checked = !!w.check_enabled;
      if (w.command && !$('watchCommand').value) $('watchCommand').value = w.command;
      if (w.interval_ms) $('watchInterval').value = w.interval_ms;
      if (w.check_source) $('checkSource').value = w.check_source;
    }

    var rs = $('ruleState');
    if (data.resolve_error) {
      rs.className = 'rule-state bad';
      rs.textContent = '✕ ' + (data.resolve_error.message || '串口不可用');
    } else if (w.check_enabled) {
      rs.className = 'rule-state ok';
      rs.textContent = '✓ 判定中（' + (w.check_source || 'watch_only') + '）';
    } else {
      rs.className = 'rule-state ok';
      rs.textContent = '— 判定未启用';
    }

    // 告警条：只显示"用户还没关掉"的记录。
    // alerts.jsonl 是历史累积文件，只要有一条就永久显示是不对的（Bug：关不掉）。
    // 关闭时把当前时间记进 localStorage，之后 ts 更旧的都不弹；文件本身不删。
    var rawAlerts = data.alerts || [];
    lastAlertsRaw = rawAlerts;
    var alerts = filterAlerts(rawAlerts);
    // 12:10：渲染搬进 js/alertbar.js（同类合并 / 静默 10 秒 / 连续命中的提示）
    paintAlertBar(alerts, $);

    /* ── 把状态变化写进时间轨道（不混进串口数据区）── */
    if (lastStatus.control !== null && lastStatus.control !== st) {
      pushEvent('ctrl', '控制权 → ' + (STATE_LABEL[st] || st));
    }
    if (lastStatus.port !== null && data.port && lastStatus.port !== data.port) {
      pushEvent('', '串口 → ' + data.port + ' @ ' + (data.baud || '?'));
    }
    var ow = owner.owner || 'unknown';
    if (lastStatus.owner !== null && lastStatus.owner !== ow) {
      var OWNER_TEXT = { ours: '被本网页占用', other: '被其他程序占用', free: '可用', unknown: '轻模式（不占口）' };
      pushEvent(ow === 'other' ? 'bad' : '', '串口' + (OWNER_TEXT[ow] || ow));
    }
    var alertCount = alerts.length;
    if (alertCount) {
      var latest = alerts[alertCount - 1] || {};
      // blame 是人话（"AI 尝试发送「V」被拒（控制权在 human）"），rule 只作兜底
      var label = '告警：' + (latest.blame || latest.rule || '?') +
        ((latest.count || 1) > 1 ? '（×' + latest.count + '）' : '');
      var akey = alertKey(latest);
      // 12:10：同一规则 10 秒内**只占一行**，计数增长时就地改成 ×N（不再逐条刷）
      if (akey === lastAlertLineKey && lastAlertLineNode) {
        lastAlertLineNode.textContent = label;
      } else if (alertCount > (lastStatus.alerts || 0)) {
        pushEvent('warn', label);
        var list = $('timelineList');
        var row = list && list.lastChild;
        lastAlertLineNode = row ? row.lastChild : null;
        lastAlertLineKey = akey;
      }
    }
    var runNow = !!data.watch_running;
    if (lastStatus.running !== null && lastStatus.running !== runNow) {
      pushEvent('', runNow ? '后台循环已启动' : '后台循环已停止');
    }
    lastStatus = { control: st, port: data.port || null, owner: ow,
                   alerts: alertCount, running: runNow };

    lastState = data;
    controlUntil = (typeof data.control_until === 'number') ? data.control_until : null;  // 1.44
    controlBy = data.control_changed_by || data.control_by || '';   // 14:15④ 旧名兼容
    if (countdown) countdown.paint();
    // 1.61：实例/页面过期就提醒一次（改完 HTML/JS 不重启实例也能知道）
    (function () {
      if (staleHintShown) return;
      var stamp = data.static_stamp || {};
      var loadedAt = (window.performance && performance.timeOrigin ? performance.timeOrigin : Date.now()) / 1000;
      var newest = Math.max(0, Number(stamp["index.html"] || 0), Number(stamp["app.js"] || 0),
        Number(stamp["app.css"] || 0));
      if (newest > loadedAt + 1) {
        staleHintShown = true;
        pushEvent('warn', '网页文件更新过，你这个页面是旧的 —— 刷新一次（F5）就能用上');
      }
    })();
    curPort = data.port || '';
    setProbePorts(data.probe_ports);      // 1.27：探测表由后端给，前端不再写死

    // 解析不出串口、但机器上插着好几个 → **问人**，不要自己猜（用户 22:5x 定的方向）。
    // 只在"需要选择"这件事发生变化时说一次，不然每 700ms 刷一条。
    if (data.needs_port_choice && !lastChoicePrompt) {
      // 1.79/1.83：提示里只列**这个场景匹配到的**口，别把 6 个蓝牙虚拟口也倒出来
    var choiceList = (data.resolve_candidates && data.resolve_candidates.length)
      ? data.resolve_candidates : (data.port_choices || []);
    lastChoicePrompt = choiceList.join('、');
      pushEvent('warn', '请选一个串口：' + lastChoicePrompt + '（同型号分不清，需要你定）');
    } else if (!data.needs_port_choice) {
      lastChoicePrompt = '';
    }
    setPageTitle(data.scene, data.port);   // N21：标题跟本次 /status 走
  }

  /** 让某个元素"弹一下"（重置动画再放，否则连续两次不会重播）。 */
  function pulse(el) {
    if (!el) return;
    el.classList.remove('pop');
    void el.offsetWidth;      // 强制重排：动画才能重放
    el.classList.add('pop');
  }

  /** 窗口标题：`鲸歌 · COM7 · 场景名`（1.13）。
   *
   *  为什么要它：用户同时开着好几个鲸歌页面（8898 一块板、8900 蓝牙），
   *  标签栏里一律是"鲸歌"，切窗口时要一个一个点开才知道哪个是哪个。
   *  带上口号和场景，标签栏就能直接认。
   *
   *  `[已失效]` 必须留在**最前面**：死页自救时它是标签栏里唯一的记号。
   */
  function setPageTitle(scene, port) {
    var parts = ['鲸歌'];
    // N21：优先用调用方给的（就是本次 /status 的 data），没有再退回 lastState
    var shownPort = port || curPort;
    var shownScene = scene || (lastState && lastState.scene) || '';
    if (shownPort) parts.push(shownPort);
    if (shownScene) parts.push(shownScene);
    document.title = (pageDead ? '[已失效] ' : '') + parts.join(' · ');
  }

  /* ── 控制权倒计时（1.44）───────────────────────────────
   两种人接管：
     · 发了一条命令 → 3 秒后自动回 ai（显示"剩 N 秒"）
     · 点了「人类接管」→ 永久（显示"不自动恢复"）
   只改文字，不触发轮询；时间到了由后端下一次 /status 翻转，这里只是别显示成负数。 */
function renewWhileComposing() {
  var box = document.getElementById('cmd');
  if (!box) return;
  var composing = document.activeElement === box && box.value.trim() !== '';
  if (!composing || !controlUntil) return;
  if (controlBy !== 'human-command') return;
  post('/control', { action: 'renew', actor: 'human' }).catch(function () {});
}

/* ── 轮询 ─────────────────────────────────────────────── */
  // 页面刚做过一次"选口 / 回到自动识别"：下一次重建下拉框要用这个值。
  // 于是下拉框会把刚选好的项又改回去（用户看到"点了又跳回旧口"）。
  var preferredPort = null;

  function refreshPorts() {
    return api('/ports').then(function (data) {
      if (!data.ok) return;
      renderPorts({ ports: data.ports, bauds: data.bauds,
                    port: preferredPort || (lastState && lastState.port),
                    baud: lastState && lastState.baud });
      preferredPort = null;
    });
  }

  // 帧游标（1.17）：页面按 since 读，**不消费**帧，别的看客（测试脚本/另一个标签）
  // 也能各自看到同样的事件。以前 /poll 取走即清空，谁先轮询谁拿到。
  // 1.57：首屏用 -1 = "只从现在开始"，不要把整圈历史当成刚发生的事画出来。
var frameCursor = -1;
// 1.61：页面是不是旧的（网页静态文件在"我这次加载之后"被改过）
var staleHintShown = false;
var startedOnce = false;

  // 把一次 /poll 的结果画出来并推进游标。tick 和「读一次」共用一份，
  // 免得两处各写一遍、后来只改了一处（这类"一半对一半错"最费排查时间）。
  // 2026-11-15（对面）：轮询失败只记账，不抛给全局 —— 页头显示「连接中…」，
  // 服务回来自动恢复；一直连不上才变成可点的「连接断开，点这里重试」。
  var connFails = 0;
  function connState(failed) {
    var pill = document.getElementById('connPill');
    if (!pill) return;
    if (!failed) {
      connFails = 0;
      pill.hidden = true; pill.textContent = ''; pill.onclick = null; pill.style.cursor = '';
      return;
    }
    connFails += 1;
    if (connFails < 3) return;              // 700ms 一轮，2 秒内自愈的不打扰
    var down = connFails >= 12;
    pill.hidden = false;
    pill.textContent = down ? '连接断开，点这里重试' : '连接中…（重试 ' + connFails + '）';
    pill.style.cursor = down ? 'pointer' : '';
    pill.onclick = down ? function () { window.location.reload(); } : null;
  }

  function tick() {

    var statusReq = api('/status').then(function (data) {
      if (data && data.ok) { statusLoaded = true; connState(false); renderStatus(data); }
      else {
        // N6：拿不到状态就明说，不把默认值当成真实状态画出去
        connState(true);
        var scene = $('sceneName');
        if (scene && !statusLoaded) scene.textContent = '连不上（重试中）';
        var mode = $('ctrlMode');
        if (mode && !statusLoaded) mode.textContent = '加载中';
      }
    }, function () { connState(true); });
    var pollReq = api('/poll?since=' + frameCursor).then(function (data) {
      // 游标推进必须留在这里（1.61 把渲染搬进 frames.js 时丢了这段，
      // 于是 frameCursor 永远是 -1、每轮都"只从现在开始"→ 一条都不显示）
      if (data && typeof data.cursor === 'number' && data.cursor > frameCursor) {
        frameCursor = data.cursor;
      }
      frames.applyPoll(data);
    }, function () { /* 下一轮再试；状态由 /status 那条统一报 */ });
    return Promise.all([statusReq, pollReq]);
  }

  /* B25-③：单飞 + 退避 + 后台标签降频（原来 setInterval 700ms 硬打，多标签互相拖慢） */
  var pollInFlight = false;
  var pollSlow = 0;
  var pollDelay = 700;

  function pollDelayNow() {
    return document.hidden ? Math.max(pollDelay, 5000) : pollDelay;
  }

  function pollLoop() {
    if (pollInFlight) { pollTimer = setTimeout(pollLoop, pollDelayNow()); return; }
    pollInFlight = true;
    var started = Date.now();
    var done = function () {
      pollInFlight = false;
      var cost = Date.now() - started;
      if (cost > 800) { pollSlow += 1; } else { pollSlow = 0; }
      pollDelay = (pollSlow >= 2) ? 2000 : 700;
      pollTimer = setTimeout(pollLoop, pollDelayNow());
    };
    try {
      Promise.resolve(tick()).then(done, done);
    } catch (error) { done(); }
  }

  function startPolling() {
    if (pollTimer) return;
    window.__sbBooted = true;   // N6：告诉 index.html 里的兜底脚本"正式逻辑已接手"
    pollLoop();
  }

  /* 服务死了：标题加 `[已失效]` 前缀（最前面，标签栏里才认得出）。
     标题的拼法只有 setPageTitle 一处，所以这里改状态再重画，不手拼字符串。 */
  function markPageDead() {
    pageDead = true;
    setPageTitle();
  }

  /* ── 事件 ─────────────────────────────────────────────── */
  // 1.89：显示/发送编码。选择存在 localStorage，发送时带 encoding（后端按次生效）。
  function textEncoding() {
    var sel = document.getElementById('encSel');
  var ENC_KEY = 'sb.textEncoding';   // 编码偏好（localStorage 的键）
    return sel && sel.value ? sel.value : (localStorage.getItem(ENC_KEY) || 'auto');
  }

  // 1.90：等别的程序松手。上限 30 秒、抢到就停、绝不杀进程。
  var waitTimer = null;
  function refreshWaitButton(owner) {
    var button = $('btnWaitPort');
    if (!button) return;
    var occupied = owner && owner.owner === 'other';
    if (occupied && !waitTimer) {
      button.hidden = false;
      button.textContent = '等它松手，自动接管（最多 30 秒）';
    } else if (!occupied) {
      button.hidden = true;
    }
  }

  function send() {
    var raw = $('cmd').value;
    if (!raw.trim()) return;
    // 输入框是多行的，但**换行不原样发出去**：串口命令的结尾由场景的 newline
    // 统一加，手工塞进去的换行会变成命令的一部分。
    // hex 模式本来就允许用空格分隔字节，所以这里统一按空格合并。
    var text = raw.replace(/[\r\n]+/g, ' ').trim();
    $('cmd').value = '';
    autoGrow();
    // 先发，成功了才把这条命令打到回显区。
    // 否则被拒绝（控制权/被占用/格式错）时界面也显示成"发过了"，看起来像成功了（Bug 9b）。
    // 1.108：一行输入 + 接收方。选「设备」才走串口；其余两条只写 notes（绝不走串口）
    var sendTo = ($('sendTo') && $('sendTo').value) || 'device';
    if (sendTo !== 'device') {
      notesRead.sendTo(sendTo, text);
      return;
    }
    post('/send', {
    client: 'page', text: text, mode: dispMode, actor: 'human',
    encoding: textEncoding() }).then(function (data) {
      if (!data.ok) {
        pushEvent('bad', '发送失败：' + errLine(data.error));
        return;
      }
      appendTx('human', text);
      if (data.rx_text || data.rx_hex) {
        if (dispMode === 'hex') append(data.rx_hex + '\n');
        else if (data.rx_text) append(data.rx_text);
      }
    });
  }

  $('cmd').addEventListener('input', autoGrow);

  $('sendBtn').addEventListener('click', send);

  // 清空：回显 + 状态轨道 + 告警，一起清。
  // 用户测试时告警一直弹，"清空"只清回显等于没清（14:35 需求 3）。
  if ($('btnHistory')) {
    $('btnHistory').addEventListener('click', function () { frames.loadHistory(50); });
  }

  // 21:50（用户）：回显区内容切换 —— 「看原始」↔「看处理」
  bindEchoToggle({ $: $, pushEvent: pushEvent }); initOtherSettings({ $: $, api: api, post: post, pushEvent: pushEvent });

  $('btnClear').addEventListener('click', function () {
    consoleEl.textContent = '';
    consoleEl.scrollTop = 0;
    consoleView.resetRx();
    // 1.59：清空 = 忘掉"已经画过哪些帧"，否则再点「载入历史」会被去重挡成
    // "没有新的历史可载入"（用户实测：清空后载入历史什么都不出来）。
    frames.reset();
    $('timelineList').textContent = '';
    hideAlertBar($);
    post('/alerts/clear', {}).then(function (data) {
      if (!data.ok) { pushEvent('bad', '清空告警失败：' + errLine(data.error)); return; }
      pushEvent('', '已清空回显/状态轨道/告警' +
        (typeof data.cleared === 'number' ? '（告警 ' + data.cleared + ' 条）' : ''));
    });
  });

  // 关闭告警条：记下"已看到这里"，比它旧的不再弹（日志文件不动）
  $('alertbarClose').addEventListener('click', function () {
    var latestTs = 0;
    (lastAlertsRaw || []).forEach(function (a) { latestTs = Math.max(latestTs, a.ts || 0); });
    var nowTs = Date.now() / 1000;
    setDismissedTs(Math.max(latestTs, nowTs));
    (lastAlertsRaw || []).forEach(function (a) { dismissRule(a.rule, nowTs); });
    hideAlertBar($);
    pushEvent('', '已关闭告警提示（日志仍保留）');
  });
  $('cmd').addEventListener('keydown', function (e) {
    // 回车发送、Shift+回车换行 —— 聊天软件的通用约定，不用教。
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      send();
    }
  });

  /* ── 选口那组动作（1.19 移进 js/pickport.js）──────────────
     那边只负责"点按钮之后发什么请求"；刷新下拉框和跑轮询留在这里，
     因为它们要读 lastState —— 那是本文件的状态，不该跨文件去拿。 */
  // 侧栏控件 / 角标：都在 js/ 里（1.26 拆的）
  initTips();
  initSidebar({
    getRunning: function () { return !!(lastState && lastState.watch_running); },
    onDispMode: function (mode) { dispMode = mode; },
    tick: tick,
    stopPolling: function () { if (pollTimer) clearInterval(pollTimer); }
  });

  initPortPicker({
    onPicked: function (port) { preferredPort = port; },
    onProbe: function (result) { probeResult = result; },
    refreshPorts: refreshPorts,
    tick: tick
  });

  /* ── 启动 ─────────────────────────────────────────────── */
  var CHANNEL_ENABLED = true;   // F4 打开；要再关掉：置 false（标签在 index.html 里）

  function startChannel() {
    if (!CHANNEL_ENABLED) return;
    bindShowAll();          // S4：勾「显示全部」时清空重拉
    pollChannel();
    setInterval(pollChannel, 2000);
  }

  // N6：两条链各自独立，互不拖累（tick 仍放在 countdown 之后，别提前）
  api('/status').then(function (data) {
    if (data && data.ok) { statusLoaded = true; renderStatus(data); }
  }).catch(function (error) { pushEvent('bad', '拿状态失败：' + errText(error)); });

  api('/ports').then(function (data) {
    if (data && data.ok) renderPorts({ ports: data.ports, bauds: data.bauds,
                                       port: lastState && lastState.port,
                                       baud: lastState && lastState.baud });
    onRulesSaved(tick);
    loadRules();
  const notes = initNotes({ $, post, api, pushEvent, errLine, pushEventRaw });
  initCommandPalette({ $, post, api, pushEvent });
initComposer({ $, post, pushEvent, errLine });
  initSceneGate({ $, api, post, pushEvent, errLine });
  initSceneSwitch({ $, api, post, pushEvent, errLine });
  notesRead = initNotesRead({ $: $, post: post, pushEvent: pushEvent, errLine: errLine });
  try { initAiChat({ $: $, api: api, post: post, pushEvent: pushEvent, errLine: errLine }); }
  catch (exc) { console.error('initAiChat', exc); }
  portChips = initPortChips({ $, pushEvent });
  try {
    pendingBox = initPending({ $, post, pushEvent, errLine });
    if ($('waitBtn')) $('waitBtn').addEventListener('click', function () {
      startWaiting({ $: $, post: post, pushEvent: pushEvent, errLine: errLine });
    });
  } catch (e) { console.error('initPending', e); }
  countdown = createCountdown({
    getState: function () { return { control: lastState && lastState.control, until: controlUntil }; },
    labelOf: function (c) { return STATE_LABEL[c] || c || ''; },
  });
  initControlToggle({ $, post, pushEvent, errLine,
    tick: function () { tick(); } });
  consoleView.setupFontZoom();
  notesRead.bind();
  (function bindWait() {
    var button = $('btnWaitPort');
  })();
  (function initEncoding() {
    var sel = document.getElementById('encSel');
    if (!sel) return;
    var saved = localStorage.getItem(ENC_KEY);
    if (saved) sel.value = saved;
    sel.addEventListener('change', function () {
      try { localStorage.setItem(ENC_KEY, sel.value); } catch (e) {}
      // 同时写进 ui-prefs，工具侧（CLI / AI）也跟着用
      post('/prefs', { text_encoding: sel.value }).catch(function () {});
    });
  })();
    if (countdown) countdown.start();
    setInterval(renewWhileComposing, 4000);
    startViewerHeartbeat({ onDead: markPageDead });
    initTheme(); startChannel(); tick(); startPolling();   // N9：成功分支也要起轮询
  }).catch(function () {
    onRulesSaved(tick);
    loadRules();
    tick();
    startPolling();
    startViewerHeartbeat({ onDead: markPageDead });
    initTheme();
  });
