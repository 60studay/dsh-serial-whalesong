/* 20:15 / 20:40：本工作区启用的场景 —— **一个紧凑按钮 + 浮层**，可多选、可拖动排序。
 *
 * 为什么不用"每个场景一行"：场景多了会把整列撑长（用户原话："不知道得占多少行呢"）。
 * 收起时高度固定 = 普通输入框；点开才弹浮层，最多 6 行，超出内部滚动。
 *
 * 顺序（20:40）只影响显示：页面浮层、按钮上的名字、serial_list 的 scenes 顺序。
 * 不影响解析与门禁。
 */

import { openSceneMenu } from './scenemenu.js';

export function initSceneGate(deps) {
  const { $, api, post, pushEvent, errLine } = deps;
  const button = $('sceneGateBtn');
  const panel = $('sceneGatePanel');
  if (!button || !panel) return null;

  let state = { scenes: [], enabled: [], order: [] };

  function enabledNames() {
    return state.scenes.filter(function (item) { return item.enabled; })
      .map(function (item) { return item.name; });
  }

  /* 收起时：前两个名字 + 「+N」；一个都没有时提示去点开 */
  function paintButton() {
    const names = enabledNames();
    let text = '未启用（点开选择）';
    if (names.length === 1) text = names[0];
    else if (names.length === 2) text = names[0] + '、' + names[1];
    else if (names.length > 2) text = names[0] + '、' + names[1] + ' +' + (names.length - 2);
    button.textContent = text + ' ▾';
    button.title = names.length
      ? '已启用：' + names.join('、')
      : '一个都没启用：也可以直接用端口 + 波特率发命令';
  }


  /* N25：面板顶部的"切回「Y」"（必须在 panel 清空之后再画） */
  function paintBackBar(panel) {
    if (!panel) return;
    const prev = state.prev_scene;
    const node = $('sceneName');
    const current = node ? String(node.textContent || '').replace(/^·\s*/, '') : '';
    if (!prev || prev === current) return;
    const bar = document.createElement('div');
    bar.id = 'sceneBackBar';
    bar.className = 'hint';
    const btn = document.createElement('button');
    btn.className = 'ghost';
    btn.type = 'button';
    btn.textContent = '切回「' + prev + '」';
    btn.addEventListener('click', function () {
      if (typeof window.__sbSwitchScene === 'function') { window.__sbSwitchScene(prev, ''); return; }
      const select = $('sceneSwitch');
      if (select) { select.value = prev; select.dispatchEvent(new Event('change')); }
    });
    bar.appendChild(btn);
    panel.insertBefore(bar, panel.firstChild);
  }

  function paintPanel() {

    panel.textContent = '';
    paintBackBar(panel);
    if (!state.scenes.length) {
      const empty = document.createElement('div');
      empty.className = 'gate-empty';
      empty.textContent = '还没有场景配置。直接给端口 + 波特率也能发。';
      panel.appendChild(empty);
      return;
    }
    state.scenes.forEach(function (item, index) {
      const row = document.createElement('div');
      row.className = 'gate-row';
      row.draggable = true;
      row.dataset.name = item.name;
      row.dataset.index = String(index);

      const handle = document.createElement('span');
      handle.className = 'gate-handle';
      handle.textContent = '≡';
      handle.title = '按住拖动排序（也可以选中后按 ↑/↓）';

      const tick = document.createElement('input');
      tick.type = 'checkbox';
      tick.checked = Boolean(item.enabled);
      tick.addEventListener('change', function () {
        item.enabled = tick.checked;
        submit();
      });

      const label = document.createElement('span');
      label.className = 'gate-name';
      // 22:05：页面上也要能看出"这是示例还是我的"（serial_list 里已经有了）
      label.textContent = item.name + (item.origin === 'user' ? ' [我的]' : ' [示例]');
      label.title = item.name;      // N26：全名放 title（悬停可见）
      const baud = document.createElement('span');
      baud.className = 'gate-baud';
      baud.textContent = item.baud ? ' ' + item.baud : '';

      // N23：一级入口 —— 点一下就切到该场景（不用打开「…」）
      const go = document.createElement('button');
      go.className = 'ghost gate-go';
      go.type = 'button';
      go.textContent = '切到';
      go.title = '切到这个场景（停当前监听/补采，按它重开）';
      go.addEventListener('click', function (event) {
        event.stopPropagation();
        // B18：直接调 doSwitch（下拉那条 dispatchEvent 打空时什么都不发生）
        if (typeof window.__sbSwitchScene === 'function') {
          window.__sbSwitchScene(item.name, '');
          return;
        }
        post('/scene-switch', { scene: item.name }).then(function (data) {
          if (!data || !data.ok) {
            pushEvent('bad', '切换失败：' + errLine(data && data.error));
            return;
          }
          pushEvent('', '已切到场景「' + item.name + '」');
          load();
        });
      });

      const more = document.createElement('button');
      more.className = 'ghost gate-more';
      more.type = 'button';
      more.textContent = '…';
      more.title = '看/改命令表，或删掉这个场景';
      more.addEventListener('click', function (event) {
        event.stopPropagation();
        openSceneMenu({ $, api, post, pushEvent, errLine,
                        reload: function () { load(); } }, item.name);
      });

      row.appendChild(handle);
      row.appendChild(tick);
      row.appendChild(label);
      row.appendChild(baud);
      row.appendChild(go);
      row.appendChild(more);
      row.addEventListener('keydown', onRowKey);
      row.tabIndex = 0;
      panel.appendChild(row);
      wireDrag(row);
    });

    const create = document.createElement('button');
    create.className = 'ghost gate-create';
    create.type = 'button';
    create.textContent = '+ 新建场景…';
    create.addEventListener('click', openCreate);
    panel.appendChild(create);
  }

  /* ── 拖动排序 ─────────────────────────────────────────── */
  let dragFrom = null;

  function wireDrag(row) {
    row.addEventListener('dragstart', function (event) {
      dragFrom = Number(row.dataset.index);
      row.classList.add('dragging');
      try { event.dataTransfer.setData('text/plain', String(dragFrom)); } catch (_) {}
    });
    row.addEventListener('dragend', function () {
      row.classList.remove('dragging');
      dragFrom = null;
    });
    row.addEventListener('dragover', function (event) {
      event.preventDefault();
      row.classList.add('drop-target');
    });
    row.addEventListener('dragleave', function () { row.classList.remove('drop-target'); });
    row.addEventListener('drop', function (event) {
      event.preventDefault();
      row.classList.remove('drop-target');
      const to = Number(row.dataset.index);
      if (dragFrom === null || dragFrom === to) return;
      move(dragFrom, to);
    });
  }

  /* 键盘：选中一行按 ↑/↓ 调位置（浮层里拖拽容易手滑） */
  function onRowKey(event) {
    if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return;
    event.preventDefault();
    const index = Number(event.currentTarget.dataset.index);
    const to = event.key === 'ArrowUp' ? index - 1 : index + 1;
    move(index, to);
  }

  function move(from, to) {
    if (to < 0 || to >= state.scenes.length) return;
    const list = state.scenes.slice();
    const item = list.splice(from, 1)[0];
    list.splice(to, 0, item);
    state.scenes = list;
    paintButton();
    paintPanel();
    submit(true);
  }

  /* ── 新建场景 ─────────────────────────────────────────── */
  function openCreate() {
    const name = window.prompt('新场景叫什么？（最多 ' + MAX_SCENE_CHARS + ' 个字符）');
    if (!name) return;
    if (String(name).length > MAX_SCENE_CHARS) {
      pushEvent('bad', '场景名太长：最多 ' + MAX_SCENE_CHARS + ' 个字符（你输入了 '
        + String(name).length + ' 个）');
      return;
    }
    const baud = window.prompt('波特率？（例如 115200）', '115200');
    if (!baud) return;
    const location = window.prompt('USB 位置或口号（可留空；例如 1-4 或 COM7）', '') || '';
    const protocol = window.prompt('这块设备是什么、发什么命令？（会写进 protocol.md）', '') || '';
    const body = { name: name, baud: Number(baud) || 115200, protocol: protocol };
    if (/^COM\d+$/i.test(location)) body.com = location;
    else if (location) body.match_location = location;
    post('/scene-create', body).then(function (data) {
      if (!data.ok) { pushEvent('bad', '没建成：' + errLine(data.error)); return; }
      pushEvent('', '已新建场景「' + name + '」并启用');
      load();
    });
  }

  /* ── 读写 ─────────────────────────────────────────────── */
  function submit(orderOnly) {
    const names = enabledNames();
    const order = state.scenes.map(function (item) { return item.name; });
    const body = { enabled: names };
    if (orderOnly) body.order = order;
    post('/scene-gate', body).then(function (data) {
      if (!data.ok) { pushEvent('bad', '没保存：' + errLine(data.error)); return; }
      if (!orderOnly) {
        pushEvent('', names.length ? ('已启用场景：' + names.join('、'))
                                   : '已关闭所有场景（只给端口直连）');
      }
      if (data.order) state.order = data.order;
    });
  }

  function load() {
    api('/scene-gate').then(function (data) {
      if (!data || !data.ok) return;
      state = data;
      paintButton();
      paintPanel();
      // 组 3（第 8 件）：两个场景指同一个口时给一句提示
      const hintBox = document.getElementById('sceneGateHint');
      if (hintBox) {
        if (data.same_port_hint) {
          hintBox.textContent = '⚠ ' + data.same_port_hint;
          hintBox.hidden = false;
        } else {
          hintBox.textContent = '';
          hintBox.hidden = true;
        }
      }
    }).catch(function () {});
  }

  button.addEventListener('click', function (event) {
    event.stopPropagation();
    panel.classList.toggle('show');
  });
  document.addEventListener('click', function (event) {
    if (!panel.contains(event.target) && event.target !== button) {
      panel.classList.remove('show');
    }
  });
  panel.addEventListener('click', function (event) { event.stopPropagation(); });

  load();
  // B23：把刷新入口挂到 window —— 切场景那边（initSceneSwitch）作用域里没有 load
  window.__sbReloadSceneGate = load;
  // B24：切换响应里带 old_scene，可直接用它把「切回」文案改掉（不等下一次 load）
  window.__sbSetPrevScene = function (prev) {
    state.prev_scene = String(prev || '');
    paintPanel();
  };
  return { load, state: function () { return state; } };
}

  /* N16-b：顶部"当前场景"下拉 —— 不点「…」也能切场景 */
  const sceneBauds = {};
  export function initSceneSwitch(deps) {
    const { $, api, post, pushEvent, errLine } = deps;
    const select = $('sceneSwitch');
    if (!select) return;
    const current = function () {
      const node = $('sceneName');
      return node ? String(node.textContent || '').trim().replace(/^·\s*/, '') : '';
    };
    api('/scene-gate').then(function (data) {
      // N26：记下每个场景的波特率，乐观更新时横幅一起改
      ((data && data.scenes) || []).forEach(function (item) {
        if (item.name) sceneBauds[item.name] = item.baud || 0;
      });
      const names = ((data && data.scenes) || [])
        .filter(function (item) { return item.enabled; })
        .map(function (item) { return item.name; });
      select.innerHTML = '<option value="">切换场景…</option>';
      names.forEach(function (name) {
        const option = document.createElement('option');
        option.value = name;
        option.textContent = name;
        if (name === current()) { option.selected = true; option.textContent = name + '（当前）'; }
        select.appendChild(option);
      });
    }).catch(function () { /* 拿不到就留空 */ });

    // N21 + N24：先乐观改 UI，再 check 目标口是否被占；被占给三选一
    window.__sbSwitchScene = function (name, mode) { return doSwitch(name, mode); };
    const doSwitch = function (name, mode) {
      const node = $('sceneName');
      const before = { text: node ? node.textContent : '', title: document.title };
      const paint = function () {
        if (node) node.textContent = '· ' + name;
        document.title = '鲸歌 · ' + name;
        if (select.value !== name) select.value = name;
        const pill = $('portPill');
        const baud = sceneBauds[name];
        if (pill && baud) {
          const shown = String(pill.textContent || '');
          if (shown.indexOf('@') > 0) {
            pill.textContent = shown.split('@')[0].replace(/\s+$/, '') + ' @ ' + baud;
          }
        }
      };
      paint();
      let tries = 0;
      const timer = setInterval(function () {
        tries += 1;
        const shown = node ? String(node.textContent || '').replace(/^·\s*/, '') : name;
        if (shown === name || tries > 12) { clearInterval(timer); return; }
        paint();
      }, 250);
      // B70：切换立刻有反馈（下拉禁用 + 一行提示），完成后恢复
      if (select) select.disabled = true;
      pushEvent('', '正在切到「' + name + '」…');
      post('/scene-switch', { scene: name, mode: mode || '' }).then(function (data) {
        if (select) select.disabled = false;
        if (data && data.needs_choice) {
          showChoice(name, data);        // 让用户选：只读 / 强行切 / 取消
          return;
        }
        if (!data || !data.ok) {
          if (select) select.disabled = false;
          clearInterval(timer);
          if (node) node.textContent = before.text;
          document.title = before.title;
          if (typeof window.__sbShowError === 'function') {
            window.__sbShowError('切到「' + name + '」失败：' + errLine(data && data.error));
          }
          pushEvent('bad', '切换失败，已恢复原场景：' + errLine(data && data.error));
          return;
        }
        clearInterval(timer);
        if (data.switch_by === 'ai' || data.switch_by === 'model') {
          pushEvent('', 'AI 把场景切到「' + name + '」（原「' + (data.old_scene || '?') + '」）');
        } else {
          pushEvent('', '已切到场景「' + name + '」');
        }
        if (data.control_note) pushEvent('', data.control_note);
        if (data.readonly) pushEvent('warn', '只读观察：不会占用串口');
        // B24：立刻把「切回」指向旧场景（不等 300ms 那次重拉）
        if (typeof window.__sbSetPrevScene === 'function') {
          window.__sbSetPrevScene(data.old_scene || '');
        }
        // B22：切完重拉一次 /scene-gate —— 否则"切回「Y」"还指着切换前的目标
        setTimeout(function () {
          if (typeof window.__sbReloadSceneGate === 'function') window.__sbReloadSceneGate();
        }, 300);
      });
    };

    const showChoice = function (name, data) {
      const box = document.getElementById('sceneMenu');
      const who = (data.holders || []).map(function (row) { return row.scene; }).join('、');
      if (!box) { pushEvent('warn', '目标口被 ' + who + ' 占用，已取消切换'); return; }
      box.textContent = '';
      box.hidden = false;
      const title = document.createElement('div');
      title.className = 'scene-menu-title';
      title.textContent = '「' + (data.device || '该口') + '」正被 ' + who + ' 使用';
      box.appendChild(title);
      [['readonly', '只读观察（不占口）'], ['force', '强行切（对方会断口）'], ['cancel', '取消']]
        .forEach(function (pair) {
          const btn = document.createElement('button');
          btn.className = 'ghost';
          btn.type = 'button';
          btn.textContent = pair[1];
          btn.addEventListener('click', function () {
            box.hidden = true;
            if (pair[0] === 'cancel') {
              pushEvent('', '取消切换');
              load();
              return;
            }
            doSwitch(name, pair[0]);
          });
          box.appendChild(btn);
        });
    };

    select.addEventListener('change', function () {
      const name = select.value;
      if (!name) return;
      const node = $('sceneName');
      const current = node ? String(node.textContent || '').replace(/^·\s*/, '') : '';
      if (name === current) return;      // B22：切到自己不发请求
      doSwitch(name, '');
    });
  }
