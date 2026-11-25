/* 组 2 第 5/7 件的页面部分：「…」菜单 —— 看/改命令表、删场景。
 *
 * 为什么单独一个文件：`scenegate.js` 只管"启用哪几个"，这里管"这一个场景长什么样"，
 * 两件事分开更好测，也不把浮层逻辑撑大。
 *
 * 依赖注入（$ / post / api / pushEvent / errLine），不直接 import，保持可测。
 */

export function openSceneMenu(deps, sceneName) {
  const { $, api, post, pushEvent, errLine } = deps;
  const box = $('sceneMenu');
  if (!box) return null;

  box.textContent = '';
  box.hidden = false;

  const title = document.createElement('div');
  title.className = 'scene-menu-title';
  title.textContent = sceneName;
  box.appendChild(title);

  const table = document.createElement('div');
  table.className = 'scene-cmd-table';
  box.appendChild(table);

  const addRow = document.createElement('button');
  addRow.className = 'ghost';
  addRow.type = 'button';
  addRow.textContent = '+ 加一条命令';
  box.appendChild(addRow);

  // N16：在这个窗口里切到该场景（不换窗口、不换端口）
  const switchBtn = document.createElement('button');
  switchBtn.className = 'ghost';
  switchBtn.type = 'button';
  switchBtn.textContent = '切到此场景';
  switchBtn.title = '停当前监听/补采，按这个场景重开（标题会跟着变）';
  switchBtn.addEventListener('click', function () {
    const node = $('sceneName');
    const before = { text: node ? node.textContent : '', title: document.title };
    if (node) node.textContent = '· ' + sceneName;      // N21：先改，失败回滚
    document.title = '鲸歌 · ' + sceneName;
    box.hidden = true;
    post('/scene-switch', { scene: sceneName }).then(function (data) {
      if (!data || !data.ok) {
        if (node) node.textContent = before.text;
        document.title = before.title;
        if (typeof window.__sbShowError === 'function') {
          window.__sbShowError('切到「' + sceneName + '」失败：' + errLine(data && data.error));
        }
        pushEvent('bad', '切换失败，已恢复原场景：' + errLine(data && data.error));
        return;
      }
      pushEvent('', '已切到场景「' + sceneName + '」');
      if (typeof deps.reload === 'function') deps.reload();
    });
  });
  box.appendChild(switchBtn);

  const actions = document.createElement('div');
  actions.className = 'scene-menu-actions';
  const save = document.createElement('button');
  save.type = 'button';
  save.textContent = '保存';
  const remove = document.createElement('button');
  remove.className = 'ghost danger';
  remove.type = 'button';
  remove.textContent = '删除';
  const view = document.createElement('button');
  view.className = 'ghost';
  view.type = 'button';
  view.textContent = '查看';
  view.title = '看这个场景的命令表与 protocol.md 原文';

  const close = document.createElement('button');
  close.className = 'ghost';
  close.type = 'button';
  close.textContent = '关闭';
  actions.appendChild(save);
  actions.appendChild(view);
  actions.appendChild(remove);
  actions.appendChild(close);
  box.appendChild(actions);

  let rows = [];

  function cell(value, placeholder) {
    const input = document.createElement('input');
    input.type = 'text';
    input.value = value || '';
    input.placeholder = placeholder;
    return input;
  }

  function paint() {
    table.textContent = '';
    const head = document.createElement('div');
    head.className = 'scene-cmd-row head';
    ['id', '命令', '说明', '期望回应', ''].forEach(function (text) {
      const span = document.createElement('span');
      span.textContent = text;
      head.appendChild(span);
    });
    table.appendChild(head);

    rows.forEach(function (row, index) {
      const line = document.createElement('div');
      line.className = 'scene-cmd-row';
      const idBox = cell(row.id, 'id');
      const cmdBox = cell(row.cmd, 'X');
      const noteBox = cell(row.note, '说明');
      const expectBox = cell(row.expect, 'OK');
      idBox.addEventListener('input', function () { row.id = idBox.value; });
      cmdBox.addEventListener('input', function () { row.cmd = cmdBox.value; });
      noteBox.addEventListener('input', function () { row.note = noteBox.value; });
      expectBox.addEventListener('input', function () { row.expect = expectBox.value; });
      const del = document.createElement('button');
      del.className = 'ghost';
      del.type = 'button';
      del.textContent = '×';
      del.title = '删掉这一行';
      del.addEventListener('click', function () {
        rows.splice(index, 1);
        paint();
      });
      [idBox, cmdBox, noteBox, expectBox, del].forEach(function (node) {
        line.appendChild(node);
      });
      table.appendChild(line);
    });
    if (!rows.length) {
      const empty = document.createElement('div');
      empty.className = 'scene-cmd-empty';
      empty.textContent = '还没有命令表。加一条，AI 下次就知道该发什么了。';
      table.appendChild(empty);
    }
  }

  function load() {
    post('/scene-commands', { scene: sceneName }).then(function (data) {
      if (!data.ok) { pushEvent('bad', '读不到命令表：' + errLine(data.error)); return; }
      rows = (data.commands || []).map(function (item) {
        return { id: item.id || '', cmd: item.cmd || '', note: item.note || '', expect: item.expect || '' };
      });
      paint();
    }).catch(function (exc) {
      pushEvent('bad', '读不到命令表：' + (exc && exc.message ? exc.message : exc));
    });
  }

  addRow.addEventListener('click', function () {
    rows.push({ id: '', cmd: '', note: '', expect: '' });
    paint();
  });

  save.addEventListener('click', function () {
    const clean = rows.filter(function (row) {
      return String(row.id || '').trim() || String(row.cmd || '').trim();
    });
    post('/scene-update', { scene: sceneName, commands: clean }).then(function (data) {
      if (!data.ok) { pushEvent('bad', '没保存：' + errLine(data.error)); return; }
      rows = (data.commands || []).map(function (item) {
        return { id: item.id || '', cmd: item.cmd || '', note: item.note || '', expect: item.expect || '' };
      });
      paint();
      pushEvent('', '已保存「' + sceneName + '」的命令表（' + rows.length + ' 条）');
    });
  });

  remove.addEventListener('click', function () {
    if (!window.confirm('删除场景「' + sceneName + '」？示例场景会被拒绝（需要先复制成我的）。')) return;
    post('/scene-delete', { scene: sceneName }).then(function (data) {
      if (!data.ok) { pushEvent('bad', '删不掉：' + errLine(data.error)); return; }
      pushEvent('', '已删除场景「' + sceneName + '」（放进 .trash，7 天后可清理）');
      box.hidden = true;
      if (deps.reload) deps.reload();
    });
  });

  view.addEventListener('click', function () {
    // 16:35 B3：查看 = 命令表（已有）+ protocol.md 原文
    post('/scene-commands', { scene: sceneName }).then(function (data) {
      if (!data.ok) { pushEvent('bad', '读不到：' + errLine(data.error)); return; }
      const lines = (data.commands || []).map(function (row) {
        return row.id + '  ' + row.cmd + '  ' + (row.note || '') + '  ' + (row.expect || '');
      });
      window.alert('「' + sceneName + '」命令表（' + lines.length + ' 条）\n\n'
        + (lines.join('\n') || '（还没有命令表）')
        + (data.protocol ? '\n\n---- protocol.md ----\n' + String(data.protocol).slice(0, 1200) : ''));
    });
  });

  close.addEventListener('click', function () { box.hidden = true; });

  load();
  return { load, paint };
}
