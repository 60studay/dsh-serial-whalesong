/* 12:50：把 renderStatus 的"出错不拖垮整页"包装搬进模块（app.js 行数已到上限）。

## 为什么需要

以前 `renderStatus` 整段直写：任一字段异常（实测是 `countdown is not defined` 的 TDZ）
就让页面停在初始值——页头还是 "·"、端口胶囊空着、控制权开关点了没反应，
用户看不到控制台，只会觉得"页面假死"。

现在：整段 try/catch；出错时
1. `console.error('renderStatus:...', e)` 给开发者
2. 往状态轨道写一行（用户看得见）
3. 单独补渲染控制权那块，保证开关至少是对的
*/

export function renderGuard(data, body, deps) {
  const { pushEvent, $, STATE_LABEL, paintNotes, paintPorts, paintPending } = deps || {};

  if (typeof paintNotes === 'function') {
    try {
      paintNotes(data);
    } catch (exc) {
      if (window.__sbShowError) window.__sbShowError('renderStatus:notes: ' + ((exc && exc.message) || exc));
      console.error('renderStatus:notes', exc);
    }
  }

  if (typeof paintPending === 'function') {
    try {
      paintPending(data);
    } catch (exc) {
      if (window.__sbShowError) window.__sbShowError('renderStatus:pending: ' + ((exc && exc.message) || exc));
      console.error('renderStatus:pending', exc);
    }
  }

  if (typeof paintPorts === 'function') {
    try {
      paintPorts(data);
    } catch (exc) {
      if (window.__sbShowError) window.__sbShowError('renderStatus:ports: ' + ((exc && exc.message) || exc));
      console.error('renderStatus:ports', exc);
    }
  }

  // 第 3 件（观测面板）：一行说清"压缩生效没/省了多少/哪里出过错"。
  // 数据由后端 /status.observe 合成，前端只显示 —— 计算不在页面里做。
  try {
    const obs = data && data.observe;
    const node = $ && $('observeText');
    if (node && obs) {
      node.textContent = obs.line || '观测：—';
      node.dataset.parse = obs.parse || '';
      if (node.setAttribute) {
        node.setAttribute('title', (obs.parse_reason || '') + (obs.mode_source ? ' (' + obs.mode_source + ')' : ''));
      }
    }
  } catch (exc) {
      if (window.__sbShowError) window.__sbShowError('renderStatus:observe: ' + ((exc && exc.message) || exc));
    console.error('renderStatus:observe', exc);
  }

  try {
    body(data);
  } catch (exc) {
      if (window.__sbShowError) window.__sbShowError('renderStatus:body: ' + ((exc && exc.message) || exc));
    console.error('renderStatus:body', exc);
    try {
      if (typeof pushEvent === 'function') {
        pushEvent('bad', '页面渲染出错（' + (exc && exc.message ? exc.message : exc) +
                         '），部分信息可能没更新');
      }
    } catch (_) {}
    try {
      const st = data && data.control;
      const el = $ && $('controlstate');
      if (el && st) {
        el.dataset.state = st;
        el.textContent = (STATE_LABEL && STATE_LABEL[st]) || st;
        if (el.setAttribute) el.setAttribute('aria-checked', st === 'ai' ? 'true' : 'false');
      }
    } catch (_) {}
  }
}
