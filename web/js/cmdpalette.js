/* 命令面板（B2，2026-11-18 06:20 对面派工）

## 为什么要有
用户在输入框里打 "T" 想看到所有含 T 的命令，再打 "E" 缩到 TE；只剩一个就只显示一个。
以前靠 datalist：既不能增量过滤，也不能"双击直发"。

## 规则（写死，避免歧义）
1. 每次输入都从**该场景全部命令**重新过滤（不是在上次结果里减，避免漏）
2. 排序：前缀命中 > 命令包含 > 说明包含；同分按协议表顺序
3. 只剩 1 条时只渲染 1 行；0 条时显示灰字"没有匹配的命令"
4. 大小写不敏感
5. 单击 = 填入输入框（焦点留在输入框，回车即发）
   双击 = 直接发出；危险命令要求再点一次确认

## 半透明
面板用 --panel 的 rgba + 随 --panel-alpha 变化（外观里改透明度，下拉跟着变）；
选中行用更实的底色，否则看不清选中项。
*/


import { filterCommands, isDangerous } from './cmdpalette-filter.js';

export function initCommandPalette(deps) {
  const { $, post, api, pushEvent } = deps || {};
  if (typeof $ !== 'function' || typeof post !== 'function') return;

  const input = $('cmd');
  if (!input || input.dataset.paletteReady === '1') return;
  input.dataset.paletteReady = '1';

  const panel = document.createElement('div');
  panel.id = 'cmdPalette';
  panel.hidden = true;
  input.parentNode.insertBefore(panel, input.nextSibling);

  let rows = [];          // 该场景全部命令 [{cmd, desc, danger}]
  let shown = [];         // 当前过滤结果
  let active = -1;        // 键盘选中项
  let loadedFor = '';     // 已经加载过哪个场景
  let enabled = true;     // 08:25 的可开关：关掉后输入框就是普通输入框
  let prefLoaded = false;
  let source = 'commands'; // 'commands'（场景有命令表）/ 'whitelist'（回退白名单）
  const VISIBLE_ROWS = 4;  // 11:00：面板固定显示 4 行，其余滚动

  // 开关状态从后端偏好读（/status.prefs），切换时立刻写回，不需要刷新页面
  function loadPref() {
    if (typeof api !== 'function') return Promise.resolve();
    return api('/status').then(function (st) {
      const value = st && st.prefs ? st.prefs.cmdpalette_enabled : true;
      enabled = value !== false;
      prefLoaded = true;
      const box = $('cmdpaletteEnabled');
      if (box) box.checked = enabled;
      if (!enabled) hide();
    }).catch(function () { prefLoaded = true; });
  }

  function bindToggle() {
    const box = $('cmdpaletteEnabled');
    if (!box || box.dataset.bound === '1') return;
    box.dataset.bound = '1';
    box.addEventListener('change', function () {
      enabled = !!box.checked;
      if (typeof post === 'function') {
        post('/prefs', { cmdpalette_enabled: enabled }).catch(function () {});
      }
      if (!enabled) hide();
      if (typeof pushEvent === 'function') {
        pushEvent('', '命令面板已' + (enabled ? '打开' : '关闭'));
      }
    });
  }

  loadPref().then(bindToggle);

  function sendToDevice() {
    const sel = $('sendTo');
    return !sel || String(sel.value || 'device') === 'device';
  }

  function sceneName() {
    const node = $('sceneName');
    return node ? String(node.textContent || '').trim().replace(/^·\s*/, '') : '';
  }

  function load(force) {
    // P1-b：所有启用场景的命令，按场景分组（只认 /scene-gate 里 enabled 的那些）
    if (!force && loadedFor === 'all-scenes') return Promise.resolve();
    const fallback = function () {
      if (typeof api !== 'function') return Promise.resolve();
      return api('/status').then(function (st) {
        const allowed = (st && st.watch && st.watch.allowed_auto_commands) || [];
        rows = allowed.map(function (cmd, index) {
          return { cmd: String(cmd), desc: '自动命令白名单', scene: '', order: index };
        });
      }).catch(function () { /* 保持空 */ });
    };
    return api('/scene-gate').then(function (gate) {
      const names = ((gate && gate.scenes) || [])
        .filter(function (item) { return item.enabled; })
        .map(function (item) { return item.name; });
      if (!names.length) { rows = []; source = 'whitelist'; return fallback(); }
      return Promise.all(names.map(function (name) {
        return post('/scene-commands', { scene: name }).then(function (data) {
          return { name: name, list: (data && data.commands) || [] };
        }).catch(function () { return { name: name, list: [] }; });
      })).then(function (groups) {
        rows = [];
        groups.forEach(function (group) {
          group.list.forEach(function (item, index) {
            const cmd = String(item.cmd || item.command || '').trim();
            if (!cmd) return;
            rows.push({ cmd: cmd, desc: String(item.desc || item.note || ''),
                        scene: group.name, order: index });
          });
        });
        loadedFor = 'all-scenes';
        source = rows.length ? 'commands' : 'whitelist';
        if (!rows.length) return fallback();
      });
    }).catch(function () { rows = []; });
  }

  // ① 每次从全量重新过滤；② 前缀 > 命令包含 > 说明包含；⑤ 大小写不敏感
  // 具体规则在 cmdpalette-filter.js（纯函数，能单测）
  function filter(text) {
    return filterCommands(rows, text);
  }

  function paint() {
    panel.innerHTML = '';
    active = -1;
    // 16:20：面板自己滚动（CSS: #cmdPalette{overflow-y:auto} + 头/脚 sticky）。
    // 内层 list 只是个分组容器，不参与滚动。
    const list = document.createElement('div');
    list.className = 'palette-list';
    // 11:00：顶部固定一行说明"这是全部还是兜底"——
    // 用户在 某个只有白名单的场景看到 6 条会以为坏了，其实是该场景没有命令表、回退到白名单
    const head = document.createElement('div');
    head.className = 'palette-source';
    if (source === 'commands') {
      // P1-c：说清来源与条数 —— 备选只来自"当前场景"，不是所有启用场景的总和
      head.textContent = '「' + (loadedFor || '当前场景') + '」的命令 ' + rows.length
        + ' 条（只列当前场景，不含其它已启用场景）';
    }
    if (source === 'whitelist') {
      head.textContent = '这个场景没有命令表，显示白名单里的 ' + rows.length + ' 条（点这里去写命令表）';
      head.classList.add('is-fallback');
      head.addEventListener('mousedown', function (ev) { ev.preventDefault(); });
      head.addEventListener('click', function () {
        const button = $('sceneGateBtn');
        if (button) button.click();      // 跳到右侧场景配置
        hide();
      });
    } else {
      const groupCount = new Set(rows.map(function (row) { return row.scene; })).size;
      head.textContent = rows.length + ' 条命令 · ' + groupCount + ' 个场景';
    }
    panel.appendChild(head);
    panel.appendChild(list);
    if (!shown.length) {
      const empty = document.createElement('div');
      empty.className = 'palette-empty';
      empty.textContent = '没有匹配的命令';
      list.appendChild(empty);
      panel.hidden = false;
      return;
    }
    // ③ 只剩一个就只显示一个（不留空行、不留"还有更多"）
    let lastScene = null;
    shown.forEach(function (row, index) {
      if (row.scene && row.scene !== lastScene) {
        lastScene = row.scene;
        const groupHead = document.createElement('div');
        groupHead.className = 'palette-group';
        groupHead.textContent = row.scene;
        list.appendChild(groupHead);
      }
      const line = document.createElement('div');
      line.className = 'palette-row';
      line.dataset.index = String(index);
      if (index === 0) line.classList.add('best');
      const cmd = document.createElement('span');
      cmd.className = 'palette-cmd';
      cmd.textContent = row.cmd;
      const desc = document.createElement('span');
      desc.className = 'palette-desc';
      // B2（14:30）：命令与说明之间要有分隔，否则读起来像 "A进 RUNNING"
      if (row.desc) {
        const sep = document.createElement('span');
        sep.className = 'palette-sep';
        sep.textContent = '—';
        line.appendChild(cmd);
        line.appendChild(sep);
        desc.textContent = row.desc;
        line.appendChild(desc);
      } else {
        desc.textContent = row.desc || '';
        line.appendChild(cmd);
        line.appendChild(desc);
      }
      if (isDangerous(row.cmd)) {
        const flag = document.createElement('span');
        flag.className = 'palette-danger';
        flag.textContent = '危险';
        line.appendChild(flag);
      }
      line.addEventListener('mousedown', function (ev) {
        ev.preventDefault();          // 别让 textarea 丢焦点
      });
      line.addEventListener('click', function () { pick(row); });
      line.addEventListener('dblclick', function () { fire(row, line); });
      list.appendChild(line);
    });
    // 11:00：超过可见 4 行时，右下角提示"还有 N 条"（滚动条也会常显）
    if (shown.length > VISIBLE_ROWS) {
      const more = document.createElement('div');
      more.className = 'palette-more';
      more.textContent = '↕ 还有 ' + (shown.length - VISIBLE_ROWS) + ' 条（共 ' + shown.length + ' 条）· 可滚';
      // B4（用户：截图要能看到竖条）——原生滚动条在 chromium 是 overlay、截不到。
      // 把一根实实在在的竖条放进**常显的页脚**里，截图一定看得到。
      const rail = document.createElement('span');
      rail.className = 'palette-rail';
      rail.title = '可以滚动';
      // 放在文字**前面**：页脚是右对齐的，放后面会被裁到面板外
      more.insertBefore(rail, more.firstChild);
      list.appendChild(more);
    }
    // 16:20（用户实测"还是划不动"）：不再自绘竖条，也不再做"外层转发给内层"。
    // 根因：#cmdPalette 是 overflow:hidden + 内层 .palette-list 根本没写 CSS，
    // 内容整体被裁掉 —— 谁也滚不动。现在让**面板自己滚**（CSS: overflow-y:auto），
    // 头部/页脚用 sticky 固定，滚轮与方向键都是浏览器原生行为。
    panel.hidden = false;
  }

  function hide() {
    panel.hidden = true;
    active = -1;
  }

  // 单击：填入 + 焦点留在输入框（回车即发）
  function pick(row) {
    input.value = row.cmd;
    input.focus();
    hide();
  }

  // 双击：直接发；危险命令再确认一次
  function fire(row, line) {
    if (isDangerous(row.cmd) && !line.classList.contains('armed')) {
      line.classList.add('armed');
      const warn = document.createElement('button');
      warn.className = 'palette-confirm';
      warn.textContent = '危险命令：再点一次才发';
      warn.addEventListener('click', function (ev) {
        ev.stopPropagation();
        reallySend(row);
      });
      line.appendChild(warn);
      if (typeof pushEvent === 'function') pushEvent('bad', '危险命令 ' + row.cmd + '：再点一次确认');
      return;
    }
    reallySend(row);
  }

  function reallySend(row) {
    input.value = row.cmd;
    hide();
    const button = $('sendBtn');
    if (button) button.click();      // 复用页面既有的发送路径（含控制权/危险校验）
  }

  function refresh() {
    shown = filter(input.value);
    paint();
  }

  input.addEventListener('focus', function () {
    // ④ 获得焦点且为空时才自动展开；一开始打字就按输入过滤
    // 08:25：开关关着 / 不是发给设备时，一律不弹
    if (!enabled || !sendToDevice()) return;
    load(false).then(function () {
      if (!enabled || !sendToDevice()) return;
      if (!String(input.value || '').trim()) refresh();
    });
  });

  input.addEventListener('input', function () {
    if (!enabled || !sendToDevice()) return;
    // 先按当前值**立刻**过滤一次（不等异步加载），再补一次（拿全量后用同一份值过滤）
    refresh();
    load(false).then(refresh);
  });

  input.addEventListener('keyup', function (ev) {
    // 有些输入法/自动化工具只发 keyup 不发 input，补一条同样的过滤
    if (!enabled || !sendToDevice()) return;
    if (ev.key === 'ArrowUp' || ev.key === 'ArrowDown' ||
        ev.key === 'Enter' || ev.key === 'Escape') return;
    refresh();
  });

  input.addEventListener('blur', function () {
    // 留一点时间给 click/dblclick（它们用 mousedown 阻止了默认行为）
    setTimeout(hide, 120);
  });

  input.addEventListener('keydown', function (ev) {
    // 08:25 判据 4：关着的时候**不许抢 Enter/↑↓**，否则会"回车不发"
    if (!enabled || !sendToDevice()) return;
    if (panel.hidden) return;
    const nodes = panel.querySelectorAll('.palette-row');
    if (!nodes.length) {
      if (ev.key === 'Escape') hide();
      return;
    }
    if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
      ev.preventDefault();
      active = ev.key === 'ArrowDown'
        ? Math.min(nodes.length - 1, active + 1)
        : Math.max(0, active - 1);
      nodes.forEach(function (node, index) {
        node.classList.toggle('active', index === active);
      });
      // 用户实测：只能选到可见的那几行，往下按没反应 —— 选中项要自动滚进视野
      const cur = nodes[active];
      if (cur && cur.scrollIntoView) cur.scrollIntoView({ block: 'nearest' });
      return;
    }
    if (ev.key === 'Enter' && active >= 0) {
      ev.preventDefault();
      const row = shown[active];
      if (ev.shiftKey) { pick(row); return; }   // Shift+Enter = 只填入
      if (isDangerous(row.cmd)) { fire(row, nodes[active]); return; }
      reallySend(row);
    }
    if (ev.key === 'Escape') { ev.preventDefault(); hide(); }
  });

  // 场景变了就重新加载
  document.addEventListener('whalesong:scene-changed', function () {
    loadedFor = '';
    load(true);
  });
}
