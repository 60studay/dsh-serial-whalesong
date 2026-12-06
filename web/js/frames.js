/** 帧渲染 + 历史载入（1.58 / 1.59 / 1.61）。
 *
 *  为什么单独一个文件：app.js 已经逼近 700 行硬上限（1.61 那次改动直接顶到 703）。
 *  这里只放"把 /poll 的帧画出来"和"载入历史"两件事，都是纯渲染，不碰控制权/表单。
 *
 *  去重记忆由本模块持有（key = ts|tx），于是：
 *    · 连点「载入历史」不会重复追加（1.58）
 *    · 「清空」调 reset() 忘掉记忆，历史才能重新画出来（1.59）
 */
import { showRawEcho, echoTextOf } from './echo-mode.js';

var PAGE_SOURCES = { human: 1, web: 1, 'page-user': 1, 'page-script': 1, manual: 1 };
var AI_SOURCES = { ai: 1, agent: 1, session: 1, cli: 1, external: 1 };

/** B72：把帧的 source 归成 page / ai / poll 三类（未知当页面）。 */
export function sourceKind(src) {
  var key = String(src || '').toLowerCase();
  if (key === 'log') return 'page';   // 磁盘历史：原始来源已丢，按设备线显示（清空后能载回）
  if (PAGE_SOURCES[key]) return 'page';
  if (AI_SOURCES[key]) return 'ai';
  if (key) return 'poll';
  return 'page';
}

export function createFrameView(opts) {  var appendTx = opts.appendTx;
  var append = opts.append;
  var appendNote = opts.appendNote;
  var pushEvent = opts.pushEvent;
  var api = opts.api;
  var dispMode = opts.dispMode;
  var divider = opts.divider || function () {};
  var seen = {};
  var rendered = [];        // 22:50：已经画过的内容（供「看原始/看处理」切完立刻重画）
  var onClear = opts.onClear || function () {};
  var filter = 'page';
  try { filter = localStorage.getItem('whale.frameFilter') || 'page'; } catch (e) {}
  var filteredCount = 0;   // G4：被过滤掉的帧数（给顶部提示用）
  function keepSource(src) {
    return filter === 'all' || sourceKind(src) === 'page';
  }

  function remember(entry) {
    rendered.push(entry);
    if (rendered.length > 400) rendered.shift();
  }

  /** 按当前口径把已经画过的内容重画一遍（切换按钮用）。 */
  function redraw() {
    if (!rendered.length) return;
    onClear();
    rendered.forEach(function (entry) {
      if (entry.kind === 'tx') {
        appendTx(entry.who, entry.cmd, entry.ts);
        return;
      }
      if (entry.note) { appendNote(entry.note); return; }
      if (entry.frame) {
        // 有原始帧就**按当前口径重算**（这才是"同一行变原文"）
        append(echoTextOf(entry.frame, showRawEcho()), entry.ts, entry.port, entry.fromLog);
        return;
      }
      if (entry.text) append(entry.text, entry.ts, entry.port, entry.fromLog);
    });
  }



  /** 把错误 kind 翻成人话（只列常见的几种，其余落回 message）。 */
  function reasonText(kind) {
    var map = {
      location_changed_maybe: '设备换了个 USB 口',
      port_busy: '串口正被占用',
      control_blocked: 'AI 已停在这一步（人类在操作）',
      scene_not_enabled: '这个场景配置没启用',
      no_device: '这个口上没有设备',
      no_response: '',
    };
    return map[kind] || '';
  }

  function frameKey(f) {
    return String((f && f.ts) || '') + '|' + String((f && f.tx) || '');
  }

  function frameSeen(f) {
    var key = frameKey(f);
    if (seen[key]) return true;
    seen[key] = true;
    return false;
  }

  /** 清空之后重新允许载入（1.59）。 */
  /** B72：来源过滤 —— 一个按钮，点一下在两个模式间切换 */
  function buildFilter() {
    var host = document.querySelector('#timeline .tl-actions');
    if (!host || document.getElementById('frameFilter')) return;
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.id = 'frameFilter';
    btn.className = 'ghost frame-filter-btn';
    function paint() {
      btn.textContent = filter === 'page' ? '显示本页面' : '显示全部';
      btn.title = filter === 'page'
        ? '当前只显示本页面的收发；点一下改成显示全部（含 AI / CLI / 补采）'
        : '当前显示全部（含 AI / CLI / 补采）；点一下改回只看本页面';
      btn.classList.toggle('on', filter !== 'page');
    }
    btn.addEventListener('click', function () {
      filter = filter === 'page' ? 'all' : 'page';
      try { localStorage.setItem('whale.frameFilter', filter); } catch (e) {}
      paint();
      // T1（对面 10:10）：切过滤不清空、不重置 seen —— 已显示的历史保留，
      // 只对之后的数据生效；想看历史请再点「载入历史」（会按当前过滤补）。
      if (pushEvent) {
        pushEvent('', '过滤已切到「' + (filter === 'page' ? '显示本页面' : '显示全部') +
          '」，只对之后的数据生效；已显示的历史保留');
      }
    });
    paint();
    host.insertBefore(btn, host.firstChild);   // 放在「载入历史」左边；清空仍在最右
  }


  /** G4：被过滤的帧 >0 时，在收发区顶部放一行可点提示（点一下 = 切到显示全部 + 重载历史）。 */
  function paintFilterHint() {
    var box = document.getElementById('console');
    if (!box) return;
    var el = document.getElementById('frameFilterHint');
    if (filter !== 'page' || filteredCount <= 0) {
      if (el && el.parentNode) el.parentNode.removeChild(el);
      return;
    }
    if (!el) {
      el = document.createElement('div');
      el.id = 'frameFilterHint';
      el.className = 'frame-filter-hint';
      el.title = '点这里改成显示全部（含 AI / CLI / 补采）';
      el.addEventListener('click', function () {
        filteredCount = 0;
        var btn = document.getElementById('frameFilter');
        if (btn) btn.click();          // 复用现有切换逻辑（持久化 + 按钮文案 + 状态轨道提示）
        if (el.parentNode) el.parentNode.removeChild(el);
        if (typeof loadHistory === 'function') loadHistory(50);
      });
      box.insertBefore(el, box.firstChild);
    }
    el.textContent = '当前只显示本页面的收发；AI/补采的 ' + filteredCount +
      ' 条被过滤了 —— 点这里看全部';
  }

  function reset() {
    seen = {};
  }

  function applyPoll(data) {
    if (!data.ok) return;
    (data.frames || []).forEach(function (f) {
      if (frameSeen(f)) return;
      // 2026-11-15 00:50（对面抓的）：note 帧是"人/AI 说的话"，也带 rx 字段，
      // 以前被当成串口回显渲染 -> 用户看到"我说的话出现在串口内容里"。
      // system 帧同理：它属于状态轨道，不该进回显区。
      // 2026-11-15：note 帧是「人/AI 的话」，只属于对话区（aichat.js 从 /notes 渲染）。
      // 串口回显区的 appendNote 是另一种东西（对回显的淡色说明），不能拿来装对话。
      if (f.kind === 'note') return;
      if (f.kind === 'system') { pushEvent('bad', f.tx || f.rx || ''); return; }
      if (!keepSource(f.source || 'auto')) { filteredCount += 1; paintFilterHint(); return; }
      appendTx(f.source || 'auto', f.tx, f.ts);
      remember({ kind: 'tx', who: f.source || 'auto', cmd: f.tx, ts: f.ts });
      if (dispMode() === 'hex') {
        if (f.hex) append(f.hex + '\n', f.ts, f.port);
      } else if (f.rx) {
        // 21:50：按「看原始 / 看处理」选择显示哪一份（view 由服务端在 processed 下给出）
        var body = echoTextOf(f, showRawEcho());
        remember({ kind: 'text', text: body, ts: f.ts, port: f.port, frame: f });
        append(body, f.ts, f.port);
      } else if (f.error && f.error.kind) {
      // 组 1（23:20）：被拦的帧说清原因，别一律写"设备没回话"
      appendNote('被拦：' + (reasonText(f.error.kind) || f.error.message || f.error.kind));
    } else if (!f.rx_pending) {
        // 轻模式**同步**收发：这一帧空了就是设备真没回话
        appendNote('（设备没回话）');
      }
    });
    if (dispMode() === 'hex') {
      if (data.rx_hex) append(data.rx_hex + '\n');
    } else if (data.rx_text) {
      // 21:50：「看原始」时优先用服务端给的原文（rx_text_raw），否则用处理后的 rx_text
      var shown = showRawEcho() ? (data.rx_text_raw || data.rx_text) : data.rx_text;
      remember({ kind: 'text', text: shown });
      append(shown);
    }
  }

  /** 载入最近 N 条历史：**先内存环，再磁盘日志**（1.80）。
   *
   *  为什么两处都要：内存环只留实时（页面没开就丢），磁盘日志才是留档。
   *  用户实测过"CLI 里配了蓝牙，页面打开什么都没有" —— 那些命令只在日志里。
   */
  function loadHistory(limit, opts) {
    // 用户 23:19：**打开页面不自动载入**（看着不干净）。这里保留 auto 只是为了
    // 调用方显式要“补一段并打分隔线”时可用（目前没有调用方）。
    var auto = !!(opts && opts.auto);
    return Promise.all([
      api('/poll?since=0').catch(function () { return { ok: true, frames: [] }; }),
      api('/history?lines=' + (limit || 50)).catch(function () { return { ok: false }; })
    ]).then(function (results) {
      var memory = (results[0] && results[0].frames) || [];
      var disk = (results[1] && results[1].frames) || [];
      var merged = memory.concat(disk).sort(function (a, b) { return (a.ts || 0) - (b.ts || 0); });
      return finishHistory(merged, limit, disk.length, auto);
    });
  }

  function finishHistory(framesAll, limit, diskCount, auto) {
    var frames = (framesAll || []).slice(-(limit || 50));
    var added = 0;
    var firstLogRow = null;
    frames.forEach(function (f) {
      // 过滤掉的帧**不要**标记 seen：切到「显示全部」再载入时还能补出来
      if (!keepSource(f.source || 'auto')) { filteredCount += 1; paintFilterHint(); return; }
      if (frameSeen(f)) return;
      // 2026-11-15：note / system 帧不进串口回显区（历史重放也一样）
      if (f.kind === 'note') return;   // 对话内容不进串口区
      if (f.kind === 'system') return;
      // 自动补的那一段先打一条分隔线，明确"以下是页面打开前发生的"
      if (auto && f.from_log && !firstLogRow) {
        firstLogRow = true;
        divider('以下是页面打开前的记录（来自日志）');
      }
      added += 1;
      appendTx(f.from_log ? 'log' : (f.source || 'auto'), f.tx, f.ts);
      if (dispMode() === 'hex') { if (f.hex) append(f.hex + '\n', f.ts, f.port, f.from_log); }
      else if (f.rx) append(echoTextOf(f, showRawEcho()), f.ts, f.port, f.from_log);
    });
    if (!auto) {
      // 1.83：条数口径写清（去重后 / 原始）
      pushEvent('', added
        ? ('已载入 ' + added + ' 条' + (diskCount ? '（去重后；日志原始 ' + diskCount + ' 条）' : '') )
        : '没有新的历史可载入（都已在上面）');
    }
    return true;
  }

  function _oldLoadHistoryRemoved(limit) {
    return api('/poll?since=0').then(function (data) {
      if (!data || !data.ok) return;
      var frames = (data.frames || []).slice(-(limit || 50));
      if (!frames.length) { pushEvent('', '没有历史帧'); return; }
      var added = 0;
      frames.forEach(function (f) {
        if (frameSeen(f)) return;
        // 2026-11-15：note / system 帧不进串口回显区（历史重放也一样）
        if (f.kind === 'note') return;   // 对话内容不进串口区
        if (f.kind === 'system') return;
        added += 1;
        appendTx(f.source || 'auto', f.tx, f.ts);
        if (dispMode() === 'hex') { if (f.hex) append(f.hex + '\n', f.ts, f.port); }
        else if (f.rx) append(echoTextOf(f, showRawEcho()), f.ts, f.port);
      });
      pushEvent('', added
        ? '已载入 ' + added + ' 条历史（重复的已跳过）'
        : '没有新的历史可载入（都已在上面）');
    });
  }

  document.addEventListener('whalesong:echo-mode', redraw);
  window.addEventListener('whalesong:echo-mode', redraw);

  buildFilter();
  return { applyPoll: applyPoll, loadHistory: loadHistory, reset: reset, redraw: redraw };
}
