/* 其他设置（用户 2026-11-18 20:50）：
 *
 * 布局要求是用户原话：「外观设置的按钮太大了…那一横就分成两个按钮，
 * 一个是外观设置，一个是其他设置。以后有什么杂项就往其他设置里的弹窗里面塞」
 *
 * 所以：并排两个等宽按钮；这个模块只负责「其他设置」那个弹窗 ——
 * 保留策略（原始数据上限 / window / trend / 历史）、当前占用、立即清理、删外观图片。
 */
const TEMPLATE = `
  <div class="modal-box" style="max-height:80vh;overflow-y:auto">
    <h3>其他设置</h3>
    <div class="hint">杂项都放这里：保留策略、当前占用、清理动作。改完点保存立即生效。</div>
    <div class="field"><span>原始数据上限（MB，默认 100）</span>
      <input type="number" id="retCapture" min="1" max="10000" step="1"></div>
    <div class="field"><span>压缩视图 window：保留天数 / 最多个数</span>
      <div class="row">
        <input type="number" id="retWindowDays" min="1" max="3650" step="1" style="width:90px">
        <input type="number" id="retWindowMax" min="10" max="100000" step="10" style="width:110px">
      </div></div>
    <div class="field"><span>趋势快照 trend：保留天数</span>
      <input type="number" id="retTrendDays" min="1" max="3650" step="1"></div>
    <div class="field"><span>留言/告警/复盘：保留天数 / 总量上限（MB）</span>
      <div class="row">
        <input type="number" id="retHistoryDays" min="1" max="3650" step="1" style="width:90px">
        <input type="number" id="retHistoryMb" min="1" max="10000" step="1" style="width:90px">
      </div></div>
    <div class="field"><span>语言 / Language</span>
      <div class="row">
        <select id="uiLang" style="flex:0 0 160px">
          <option value="zh">中文</option>
          <option value="en">English (preview)</option>
        </select>
        <span class="hint" style="flex:1">英文覆盖侧栏/顶栏/底栏/弹窗的静态标签；运行时文案仍在补（全量 i18n 已列待办）</span>
      </div></div>
    <div class="hint" id="retUsage">占用读取中…</div>
    <div class="hint" id="budgetLine">读取预算读取中…</div>
    <div class="hint" id="toolUsage">工具使用：读取中…</div>
    <div class="field" style="margin-top:10px"><span>常驻监听（一直听串口，默认关）</span>
      <div class="row" style="gap:8px;align-items:center">
        <label style="display:flex;gap:6px;align-items:center">
          <input type="checkbox" id="listenOn"> 开启
        </label>
        <span class="hint" id="listenState" style="flex:1">—</span>
      </div>
    </div>
    <div class="field" style="margin-top:10px"><span>AI 工具面（改完要重启 DSH 会话）</span>
      <div class="row" style="gap:10px;align-items:center">
        <label><input type="radio" name="toolProfile" value="core"> 精简（默认）</label>
        <label><input type="radio" name="toolProfile" value="full"> 全部</label>
        <label><input type="radio" name="toolProfile" value="custom"> 自定义</label>
        <span class="hint" id="toolProfileNow" style="flex:1">—</span>
      </div>
      <div class="hint" id="toolChecks" style="max-height:150px;overflow:auto;margin-top:6px"></div>
    </div>
    <div class="row" style="justify-content:flex-end;gap:8px;margin-top:10px">
      <button class="ghost" id="btnBudgetReset">清空读取预算</button>
      <button class="ghost" id="btnRetPrune">立即清理</button>
      <button class="ghost" id="btnRetDropTheme">删除外观图片</button>
      <button class="ghost" id="btnRetClose">取消</button>
      <button id="btnRetSave">保存</button>
    </div>
  </div>
`;

const FIELDS = {
  retCapture: 'retention_capture_max_mb',
  retWindowDays: 'retention_window_days',
  retWindowMax: 'retention_window_max',
  retTrendDays: 'retention_trend_days',
  retHistoryDays: 'retention_history_days',
  retHistoryMb: 'retention_history_max_mb',
};

import { setLang, getLang, applyLang } from './i18n.js';

export function initOtherSettings(deps) {
  const { $, api, post, pushEvent } = deps;
  const modal = document.createElement('div');
  modal.id = 'otherModal';
  modal.className = 'modal';
  modal.innerHTML = TEMPLATE;
  document.body.appendChild(modal);

  // 弹窗用 .modal.show 控制显隐（和 themeModal 同一套 CSS），不是 hidden 属性
  const show = (value) => { modal.classList.toggle('show', !!value); if (value) applyLang(); };
  const close = () => show(false);
  modal.addEventListener('click', function (ev) {
    if (ev.target === modal) close();
  });

  function paintUsage(usage) {
    const line = $('retUsage');
    if (!line || !usage) return;
    const order = ['capture', 'window', 'trend', 'notes', 'alerts', 'review', 'theme'];
    line.textContent = '当前占用：' + order.map((key) => {
      const one = usage[key] || {};
      return `${key} ${one.mb ?? 0}MB`;
    }).join(' · ');
  }

  function load() {
    return post('/retention', { action: 'usage' }).then((data) => {
      if (!data || !data.ok) return;
      const cfg = data.settings || {};
      $('retCapture').value = cfg.capture_max_mb ?? 100;
      $('retWindowDays').value = cfg.window_days ?? 7;
      $('retWindowMax').value = cfg.window_max ?? 500;
      $('retTrendDays').value = cfg.trend_days ?? 30;
      $('retHistoryDays').value = cfg.history_days ?? 180;
      $('retHistoryMb').value = cfg.history_max_mb ?? 20;
      paintUsage(data.usage || {});
      const bl = $('budgetLine');
      if (bl && data.budget) bl.textContent = (data.budget.line || '—') + '（每天 00:00 归零）';
      refreshListen();
    }).catch(() => {});
  }


  function paintListen(state) {
    const box = $('listenOn');
    const line = $('listenState');
    if (box) box.checked = !!state.enabled;
    if (line) line.textContent = state.line || '—';
  }

  function refreshListen() {
    return post('/listen', { action: 'status' }).then((data) => {
      if (data && data.ok && data.listen) paintListen(data.listen);
    }).catch(() => {});
  }

  const button = $('btnOpenOther');
  if (button) {
    button.addEventListener('click', function () { show(true); load(); loadTools(); loadToolUsage(); });
  }
  $('btnRetClose')?.addEventListener('click', close);
  const langSel = $('uiLang');
  if (langSel) {
    langSel.value = getLang();
    langSel.addEventListener('change', function () { setLang(langSel.value); });
  }
  $('listenOn')?.addEventListener('change', function () {
    const on = !!$('listenOn').checked;
    post('/listen', { action: on ? 'on' : 'off' }).then((data) => {
      if (data && data.ok) paintListen(data.listen || {});
      pushEvent('', on ? '常驻监听已开启' : '常驻监听已关闭');
    });
  });


  let TOOL_INFO = null;
  function paintTools(info) {
    TOOL_INFO = info;
    const profile = String(info.profile || 'core');
    document.querySelectorAll('input[name="toolProfile"]').forEach((node) => {
      node.checked = node.value === profile;
    });
    const now = $('toolProfileNow');
    if (now) now.textContent = profile === 'full'
      ? `当前：全部（${info.all.length} 个）`
      : (profile === 'custom'
        ? `当前：自定义 ${info.checked.length} 个`
        : `当前：精简 ${info.core.length} 个`);
    const box = $('toolChecks');
    if (!box) return;
    box.textContent = '';
    info.all.forEach((name) => {
      const label = document.createElement('label');
      label.style.display = 'inline-flex';
      label.style.alignItems = 'center';
      label.style.gap = '4px';
      label.style.marginRight = '10px';
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.value = name;
      cb.className = 'toolCheck';
      cb.checked = profile === 'full' ? true
        : (profile === 'custom' ? info.checked.includes(name) : info.core.includes(name));
      cb.disabled = profile !== 'custom';
      label.appendChild(cb);
      label.appendChild(document.createTextNode(name));
      box.appendChild(label);
    });
  }

  function loadTools() {
    return api('/tools').then((data) => {
      if (data && data.ok) paintTools(data);
    }).catch(() => {});
  }

  document.querySelectorAll('input[name="toolProfile"]').forEach((node) => {
    node.addEventListener('change', function () {
      if (!TOOL_INFO) return;
      const picked = document.querySelector('input[name="toolProfile"]:checked');
      paintTools({ ...TOOL_INFO, profile: picked ? picked.value : 'core' });
    });
  });


  function paintToolUsage(data) {
    const line = $('toolUsage');
    if (!line) return;
    if (!data || !data.ok) { line.textContent = '工具使用：读取失败'; return; }
    const top = data.top || [];
    if (!top.length) { line.textContent = '工具使用：近 7 天还没有记录'; return; }
    line.textContent = '工具使用（近 7 天，共 ' + data.total + ' 次）：'
      + top.map((item) => item.tool + ' ' + item.count).join(' · ');
  }

  function loadToolUsage() {
    return api('/tool-usage').then((data) => paintToolUsage(data)).catch(() => {});
  }

  $('btnRetSave')?.addEventListener('click', function () {
    const patch = {};
    Object.keys(FIELDS).forEach((id) => {
      const node = $(id);
      if (!node) return;
      const value = Number(node.value);
      if (Number.isFinite(value) && value > 0) patch[FIELDS[id]] = Math.trunc(value);
    });
    const picked = document.querySelector('input[name="toolProfile"]:checked');
    const profile = picked ? picked.value : 'core';
    const checked = Array.from(document.querySelectorAll('.toolCheck'))
      .filter((node) => node.checked).map((node) => node.value);
    Promise.all([
      post('/prefs', patch),
      post('/tools', { profile, checked }),
    ]).then(([prefsData, toolData]) => {
      const okBoth = prefsData && prefsData.ok && toolData && toolData.ok;
      if (okBoth) {
        pushEvent('', '已保存（工具面改完要重启 DSH 会话才生效）');
        load();
        loadTools();
      } else {
        pushEvent('bad', '保存失败：' + ((prefsData && prefsData.error && prefsData.error.message)
          || (toolData && toolData.error && toolData.error.message) || '未知'));
      }
    });
  });
  $('btnBudgetReset')?.addEventListener('click', function () {
    post('/retention', { action: 'budget_reset' }).then((data) => {
      const bl = $('budgetLine');
      if (bl && data && data.budget) bl.textContent = data.budget.line;
      pushEvent('', '读取预算已清空');
    });
  });
  $('btnRetPrune')?.addEventListener('click', function () {
    post('/retention', { action: 'run' }).then((data) => {
      if (data && data.ok) {
        paintUsage(data.usage || {});
        pushEvent('', '已清理：' + (data.line || '无需清理'));
      }
    });
  });
  $('btnRetDropTheme')?.addEventListener('click', function () {
    post('/retention', { action: 'drop_theme' }).then((data) => {
      if (data && data.ok) {
        paintUsage(data.usage || {});
        pushEvent('', '已删除外观图片（' + (data.removed || 0) + ' 个文件）');
      }
    });
  });
}
