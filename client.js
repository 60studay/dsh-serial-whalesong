/**
 * dsh-whalesong（鲸歌）—— 浏览器半端。
 *
 * 只做一件事：在 DSH 左侧 → 插件 → 鲸歌串口 → 插件详情页的配置区，放一个
 * 「自动打开网页」开关。改了立刻保存，没有"保存"按钮。
 *
 * 为什么要有这一页：轻度用户不想被弹窗打扰，重度用户又懒得每次自己开——
 * 默认**开**（2026-11-09 用户定的）：用串口就顺手把网页带上，看得见发生了什么；不想要就在这儿关掉。
 *
 * 三条自我约束（吃过白屏的亏）：
 *   ① 整个工厂 + apply 全包 try/catch：客户端挂掉只该让"设置页消失"，绝不能拖垮 DSH。
 *   ② 不碰 plugins.bundle.activation：不做首次引导、不弹任何提示。
 *   ③ 不在这一页放端口/场景/连接状态——那是 8898 网页的事，混进来就长成第二个后台了。
 *
 * 数据从 /api/whalesong/prefs 来（host 侧转给 Python 内核，单一实现、原子写）。
 */
// ── 最外层兜底（1.29-a）────────────────────────────────────────────
// 目的只有一个：**我们这一半出错，绝不能让 DSH 界面白屏**。
// 注意边界：如果异常是在本文件第一行之前抛的（比如有人插在文件最顶部），
// 任何插件都救不了 —— 那是宿主的加载器行为。所以验收插桩请插在下面的标记行之后。
try {
window.__ModuleLoader__.load({
  id: '@stu60day/dsh-whalesong',
  factory: (require) => {
    try {
      // ← 验收 10 的故意异常请**插在这一行之后**（插在文件第一行任何插件都救不了）
      const React = require('react');
      const h = React.createElement;
      // H21：打开页面时先写一个深色占位页（about:blank 会白屏 4~10 秒）。
      // 用 window.open('') + document.write 而不是 data: URL —— about:blank 与宿主同源，
      // 失败时还能把同一个标签改写成"可读错误页 + 重试按钮"，data: URL 做不到。
      const PAGE_CSS = '<style>'
        + 'html,body{margin:0;height:100%;background:#11151c;color:#cfd6e2;'
        + 'font:14px/1.6 system-ui,"Microsoft YaHei",sans-serif;display:flex;'
        + 'align-items:center;justify-content:center;text-align:center}'
        + '.d{display:inline-flex;gap:6px;margin-bottom:12px;justify-content:center}'
        + '.d i{width:8px;height:8px;border-radius:50%;background:#5b8cff;'
        + 'animation:x 1s infinite ease-in-out}'
        + '.d i:nth-child(2){animation-delay:.15s}.d i:nth-child(3){animation-delay:.3s}'
        + '@keyframes x{0%,80%,100%{opacity:.25;transform:translateY(0)}'
        + '40%{opacity:1;transform:translateY(-4px)}}'
        + 'button{margin-top:16px;padding:8px 18px;border-radius:8px;border:1px solid #5b8cff;'
        + 'background:#1c2433;color:#dfe7f5;font:14px system-ui;cursor:pointer}'
        + 'p.reason{max-width:560px;margin:6px auto 0;color:#f3a6a6;word-break:break-all}'
        + '</style>';
      const BTN_CSS = 'button{margin:16px 6px 0;padding:8px 18px;border-radius:8px;'
        + 'border:1px solid #5b8cff;background:#1c2433;color:#dfe7f5;font:14px system-ui;'
        + 'cursor:pointer}button:active{background:#2a3a55}'
        + 'button[disabled]{opacity:.6;cursor:default}';
      const PLACEHOLDER_HTML = '<!doctype html><html><head><meta charset="utf-8">'
        + '<title>鲸歌</title>' + PAGE_CSS + BTN_CSS + '</head><body><div>'
        + '<div class="d"><i></i><i></i><i></i></div>'
        + '<div>正在启动鲸歌…</div></div></body></html>';
      const esc = (text) => String(text == null ? '' : text)
        .replace(/[<>&]/g, (c) => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;' }[c] || c));
      const errorHtml = (reason, retryLabel) => '<!doctype html><html><head><meta charset="utf-8">'
        + '<title>鲸歌 · 打开失败</title>' + PAGE_CSS + BTN_CSS + '</head><body><div>'
        + '<div style="font-size:16px;font-weight:600">打开失败</div>'
        + '<p class="reason">' + esc(reason || '未知错误') + '</p>'
        + '<button onclick="this.disabled=1;this.textContent=\'正在重试…\';window.__wsRetry'
        + '&&window.__wsRetry()">' + esc(retryLabel || '重试') + '</button></div></body></html>';
      // 别的场景页面在跑：给两条明确的出路，而不是只让人反复点“重试”
      const otherSceneHtml = (running, wanted) => '<!doctype html><html><head>'
        + '<meta charset="utf-8"><title>鲸歌 · 已有页面在跑</title>' + PAGE_CSS + BTN_CSS
        + '</head><body><div><div style="font-size:16px;font-weight:600">已有「'
        + esc(running.scene) + '」页面在跑</div><p class="reason">同一时间只能开一个页面。'
        + '可以直接打开它，或者停掉它再启动「' + esc(wanted) + '」。</p>'
        + '<button onclick="this.disabled=1;this.textContent=\'正在打开…\';'
        + 'window.__wsOpenRunning&&window.__wsOpenRunning()">打开「' + esc(running.scene)
        + '」页面</button><button onclick="this.disabled=1;this.textContent=\'正在切换…\';'
        + 'window.__wsSwitch&&window.__wsSwitch()">停掉它，启动「' + esc(wanted) + '」</button>'
        + '</div></body></html>';
      // 挂载 key = 包名（DSH 按包名把这一格派发到插件详情页）
      const PKG = '@stu60day/dsh-whalesong';
      const API = '/api/whalesong';
      const jget = async (p) => (await fetch(API + p, { credentials: 'same-origin' })).json();
      const jpost = async (p, body) => (await fetch(API + p, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(body ?? {}),
      })).json();
      const CSS = `
[data-ws-page]{display:flex;flex-direction:column;gap:8px;padding:4px 2px 8px;max-width:640px;font-size:13px;}
[data-ws-title]{font-size:14px;font-weight:600;}
[data-ws-note]{font-size:12px;line-height:18px;color:var(--dsw-alias-label-tertiary,#8a9099);}
[data-ws-row]{display:flex;align-items:center;gap:10px;min-height:26px;flex-wrap:wrap;}
[data-ws-row] input[type='checkbox']{width:16px;height:16px;accent-color:#3c9a5f;cursor:pointer;flex:none;}
[data-ws-row] input[type='checkbox']:disabled{cursor:default;opacity:.5;}
[data-ws-state]{font-size:12px;min-width:28px;color:var(--dsw-alias-label-secondary,#6b7280);}
[data-ws-saving]{font-size:11px;color:var(--dsw-alias-label-tertiary,#8a9099);}
[data-ws-saved]{font-size:11px;color:#3c9a5f;}
[data-ws-error]{font-size:12px;line-height:18px;color:#d9534f;word-break:break-all;}
  [data-ws-embed-wrap] { position: relative; width: 100%; height: 100%; }
  [data-ws-embed] { width: 100%; height: 100%; border: 0; }
  [data-ws-embed-load] { position: absolute; inset: 0; display: flex; align-items: center;
    justify-content: center; background: var(--dsw-alias-bg, #11151c); color: #cfd6e2;
    font-size: 13px; pointer-events: none; }
  [data-ws-embed-empty] { display: flex; flex-direction: column; gap: 10px; align-items: center;
    justify-content: center; height: 100%; padding: 24px; font-size: 13px; }
  [data-ws-embed-msg] { color: var(--dsw-alias-label-tertiary, #8a9099); text-align: center; line-height: 20px; }
  [data-ws-tab-title] { display: inline-flex; align-items: center; gap: 4px; }
  [data-ws-side] {
    border: 1px solid var(--dsh-border, rgba(128,128,128,.35));
    background: transparent; color: inherit; cursor: pointer;
    border-radius: 8px; padding: 4px 10px; font: inherit; line-height: 1.2;
  }
  [data-ws-side]:hover { background: var(--dsh-hover, rgba(128,128,128,.16)); }
`;
      function Panel() {
        const [value, setValue] = React.useState(null); // null = 还没读出来
        const [busy, setBusy] = React.useState(false);
        const [error, setError] = React.useState('');
        const [saved, setSaved] = React.useState(false);
        React.useEffect(() => {
          let alive = true;
          jget('/prefs')
            .then((json) => {
              if (!alive) return;
              if (json && json.ok && json.data) {
                setValue(json.data.auto_open_browser === true);
              } else {
                // 读不到就说清楚，不要假装是"关"
                setError((json && json.error) || '读不到当前的设置');
              }
            })
            .catch((err) => { if (alive) setError(String(err?.message || err)); });
          return () => { alive = false; };
        }, []);
        const onToggle = async (next) => {
          setBusy(true);
          setError('');
          setSaved(false);
          try {
            const json = await jpost('/prefs', { auto_open_browser: next });
            if (json && json.ok) {
              setValue(next);
              setSaved(true);
            } else {
              // 保存失败必须原地说原因（bili-watch 有过静默丢 patch 的历史）
              setError((json && json.error) || '保存失败（后端没有返回原因）');
            }
          } catch (err) {
            setError(String(err?.message || err));
          } finally {
            setBusy(false);
          }
        };
        return h('div', { 'data-ws-page': '' },
          h('div', { 'data-ws-title': '' }, '自动打开网页'),
          h('div', { 'data-ws-note': '' },
            '关 = AI 起网页时只给你链接，不弹窗口；开 = 自动弹出来，省一次点击'),
          h('div', { 'data-ws-row': '' },
            h('input', {
              type: 'checkbox',
              'data-ws-switch': '',
              checked: value === true,
              disabled: busy || value === null,
              onChange: (event) => { onToggle(event.target.checked); },
            }),
            h('span', { 'data-ws-state': '' },
              value === null ? '读取中…' : (value ? '开' : '关')),
            busy ? h('span', { 'data-ws-saving': '' }, '保存中…') : null,
            saved && !busy ? h('span', { 'data-ws-saved': '' }, '已保存') : null,
          ),
          lastMsg ? h('div', { 'data-ws-value': '' }, '上次操作：' + lastMsg) : null,
          error ? h('div', { 'data-ws-error': '' }, error) : null,
        );
      }
      // ── T2：DSH 设置页里的「鲸歌」一节 ─────────────────────────────
      function Section() {
        const readScene = () => {
          try { return window.localStorage.getItem('dsh-whalesong.scene') || ''; } catch { return ''; }
        };
        const [scene, setScene] = React.useState(readScene);
        const [data, setData] = React.useState(null);
        const [busy, setBusy] = React.useState('');
        const [error, setError] = React.useState('');
        const [lastMsg, setLastMsg] = React.useState('');
        const [prefs, setPrefs] = React.useState(null);
        const [tools, setTools] = React.useState(null);
        const refresh = async (name) => {
          try {
            const json = await jget('/overview' + (name ? '?scene=' + encodeURIComponent(name) : ''));
            if (!json || !json.ok) { setError((json && json.error) || '读不到鲸歌状态'); return; }
            setError('');
            setData(json);
            if (!name && Array.isArray(json.scenes) && json.scenes.length) {
              // 默认对齐“正在跑的页面”的场景：这样「打开页面」会直接复用它，
              // 而不是拿另一个场景去撞“已有页面在跑”。
              const alive = Array.isArray(json.pages) ? json.pages : [];
              const running = alive.find((row) => row && row.scene);
              const pick = (running && json.scenes.find((item) => item.name === running.scene))
                || json.scenes.find((item) => item.enabled) || json.scenes[0];
              setScene(pick.name);
              try { window.localStorage.setItem('dsh-whalesong.scene', pick.name); } catch { /* 隐私模式 */ }
              refresh(pick.name);
            }
          } catch (err) {
            setError(String(err?.message || err));
          }
        };
        React.useEffect(() => { refresh(scene); loadSwitches(); }, []);
        React.useEffect(() => {
          const timer = setInterval(() => refresh(scene), 5000);
          return () => clearInterval(timer);
        }, [scene]);
        const choose = (name) => {
          setScene(name);
          try { window.localStorage.setItem('dsh-whalesong.scene', name); } catch { /* 隐私模式 */ }
        };
        // H21d：同一个标签复用；失败时把标签改写成可读错误页 + 重试按钮。
        let openWin = null;
        const paint = (win, html) => {
          try {
            win.document.open();
            win.document.write(html);
            win.document.close();
          } catch { /* 标签被关/被拦 */ }
        };
        const runOpen = async (win, viaHostBrowser, appMode) => {
          if (!scene) { setError('先选一个场景'); return; }
          setBusy('open');
          setError('');
          try {
            const body = { scene };
            if (viaHostBrowser) body.open_browser = true;
            if (appMode) { body.open_browser = true; body.app_mode = true; }
            const resp = await fetch(API + '/open', {
              method: 'POST',
              headers: { 'content-type': 'application/json' },
              body: JSON.stringify(body),
              credentials: 'same-origin',
            });
            const json = await resp.json().catch(() => null);
            const info = (json && json.data) || {};
            if (resp.status === 409 && json && json.error === 'other_scene_running'
                && json.running && json.running.url) {
              // 已经有一个页面在跑：直接把它打开（同一时间只允许一个）
              if (win) {
                setLastMsg('已有「' + (json.running.scene || '其它场景') + '」页面在跑，已打开它');
                try { win.location.replace(String(json.running.url)); } catch { /* 标签被关 */ }
              } else {
                // 桌面版没有 window.open：宿主已经按 open_browser 开了系统浏览器
                setLastMsg('已有「' + (json.running.scene || '其它场景') + '」页面在跑，已用系统浏览器打开');
              }
              await refresh(scene);
              return;
            }
            if (resp.status === 409 && json && json.error === 'other_scene_running') {
              const running = json.running || {};
              setError(String(json.message || '已有别的场景页面在跑'));
              if (win) {
                paint(win, otherSceneHtml(running, scene));
                try {
                  win.__wsOpenRunning = () => { try { win.location.replace(String(running.url || '')); } catch { /* 关了 */ } };
                  win.__wsSwitch = async () => {
                    try { await jpost('/stop', { scene: running.scene }); } catch { /* 停失败也再试开 */ }
                    await runOpen(win);
                  };
                } catch { /* 跨源被拒 */ }
              }
              return;
            }
            if (!json || !json.ok || !info.url) {
              const err = json && json.error;
              let reason = typeof err === 'string' ? err : ((err && err.message) || '起页面失败');
              if (json && json.message) reason = json.message + (json.hint ? '\n' + json.hint : '');
              setError(reason);
              if (win) paint(win, errorHtml(reason));
              return;
            }
            setLastMsg(String(info.note || (win ? info.url
              : (appMode ? '已在浮窗打开' : '已用系统浏览器打开')) || '已打开'));
            if (win) {
              try { win.location.replace(info.url); } catch { /* 标签被关 */ }
            }
            await refresh(scene);
          } catch (err) {
            const reason = String(err?.message || err);
            setError(reason);
            if (win) paint(win, errorHtml(reason));
          } finally {
            setBusy('');
          }
        };
        const act = async (what) => {
          if (what === 'open' || what === 'app') {
            const wantApp = what === 'app';
            // 桌面版（Electron）里 window.open 会弹出 DSH 自己的浮窗，不该混在“打开网页”里；
            // 统一改由宿主开系统浏览器 / 由「打开浮窗」显式要 --app。
            let isDesktop = !!(data && data.desktop);
            try { isDesktop = isDesktop || /electron/i.test(navigator.userAgent || ''); } catch {}
            if (!isDesktop && !wantApp) {
              // 同步打开（await 之后 window.open 会被拦），随后立刻写占位页
              try { openWin = window.open('', '_blank'); } catch { openWin = null; }
              if (openWin) {
                paint(openWin, PLACEHOLDER_HTML);
                try { openWin.__wsRetry = () => { runOpen(openWin); }; } catch { /* 跨源被拒 */ }
                await runOpen(openWin);
                return;
              }
            }
            await runOpen(null, true, wantApp);
            return;
          }
          if (!scene) { setError('先选一个场景'); return; }
          setBusy(what);
          setError('');
          try {
            const json = await jpost('/' + what, { scene });
            if (!json || !json.ok) {
              const err = json && json.error;
              setError(typeof err === 'string' ? err : ((err && err.message) || '停页面失败'));
            } else {
              setLastMsg(String((json.data && json.data.note) || '已停止'));
              await refresh(scene);
            }
          } catch (err) {
            setError(String(err?.message || err));
          } finally {
            setBusy('');
          }
        };
        const loadSwitches = async () => {
          try {
            const p = await jget('/prefs');
            if (p && p.ok) setPrefs(p.data || {});
          } catch { /* 读不到就空着 */ }
          try {
            const t = await jget('/tools');
            if (t && t.ok) setTools(t);
          } catch { /* 同上 */ }
        };
        const savePref = async (key, value) => {
          try {
            const json = await jpost('/prefs', { [key]: value });
            if (!json || !json.ok) {
              setError((json && json.error) || '保存失败');
              return;
            }
            setError('');
            setLastMsg('已保存：' + key);
            loadSwitches();
          } catch (err) {
            setError(String(err?.message || err));
          }
        };
        const saveProfile = async (profile) => {
          try {
            const json = await jpost('/tools', { profile, checked: (tools && tools.checked) || [] });
            if (!json || !json.ok) {
              setError((json && json.error) || '保存失败');
              return;
            }
            setError('');
            setLastMsg('工具面已保存（重启 DSH 会话后生效）');
            loadSwitches();
          } catch (err) {
            setError(String(err?.message || err));
          }
        };
        const copyUrl = async () => {
          const url = data && data.page && data.page.url;
          if (!url) { setError('页面还没起来，没有可复制的地址'); return; }
          try {
            await navigator.clipboard.writeText(url);
            setError('');
          } catch {
            setError('复制失败（浏览器没给剪贴板权限）');
          }
        };
        const status = (data && data.status) || null;
        const polls = (data && data.polls) || null;
        const page = (data && data.page) || null;
        const control = String((status && status.control) || '');
        const stateText = control === 'ai' ? 'AI 托管'
          : (control === 'human' ? '人工' : (control || '—'));
        const modeText = status && status.mode === 'watch' ? '监视（占口）'
          : (status && status.mode === 'light' ? '轻模式' : '—');
        const scenes = (data && data.scenes) || [];
        return h('div', { 'data-ws-page': '' },
          h('div', { 'data-ws-title': '' }, '鲸歌'),
          h('div', { 'data-ws-note': '' }, '串口网页的状态与开关；详细内容去网页里看。'),
          h('div', { 'data-ws-row': '' },
            h('span', { 'data-ws-label': '' }, '场景'),
            h('select', {
              'data-ws-select': '',
              value: scene,
              disabled: busy !== '',
              onChange: (event) => choose(event.target.value),
            }, scenes.map((item) => h('option', { key: item.name, value: item.name },
              item.name + (item.com ? '（' + item.com + '）' : '')))),
          ),
          h('div', { 'data-ws-row': '' },
            h('span', { 'data-ws-label': '' }, '端口'),
            h('span', { 'data-ws-value': '' },
              status ? ((status.port || '—') + ' @ ' + (status.baud || '—')) : '—'),
            h('span', { 'data-ws-label': '' }, '控制权'),
            h('span', { 'data-ws-value': '' }, stateText),
            h('span', { 'data-ws-label': '' }, '模式'),
            h('span', { 'data-ws-value': '' }, modeText),
          ),
          h('div', { 'data-ws-row': '' },
            h('span', { 'data-ws-label': '' }, '补采'),
            h('span', { 'data-ws-value': '' },
              polls ? ((polls.active ? '运行中' : (polls.stale ? '上次会话（已停）' : '未运行'))
                + ' · ok ' + (polls.ok ?? '—')
                + ' / fail ' + (polls.fail ?? '—')) : '—'),
            h('span', { 'data-ws-label': '' }, '页面'),
            h('span', { 'data-ws-value': '' },
              page ? ('pid ' + (page.pid ?? '?') + (data.page.url ? ' · ' + data.page.url : '')) : '未启动'),
          ),
          h('div', { 'data-ws-row': '' },
            h('button', {
              'data-ws-btn': '', type: 'button',
              disabled: busy !== '' || !scene,
              onClick: () => act('open'),
            }, busy === 'open' ? '正在启动…' : '打开页面'),
            h('button', {
              'data-ws-btn': '', type: 'button',
              disabled: busy !== '' || !scene,
              onClick: () => act('app'),
            }, '打开浮窗'),
            h('button', {
              'data-ws-btn': '', type: 'button',
              disabled: busy !== '' || !scene,
              onClick: () => act('stop'),
            }, busy === 'stop' ? '正在停止…' : '停止页面'),
            h('button', {
              'data-ws-btn': '', type: 'button',
              disabled: busy !== '',
              onClick: copyUrl,
            }, '复制地址'),
          ),
          h('div', { 'data-ws-row': '' },
            h('span', { 'data-ws-label': '' }, '自动打开网页'),
            h('input', { type: 'checkbox', 'data-ws-switch': '',
              checked: !!(prefs && prefs.auto_open_browser),
              onChange: (e) => savePref('auto_open_browser', e.target.checked) }),
            h('span', { 'data-ws-label': '' }, '常驻监听'),
            h('input', { type: 'checkbox', 'data-ws-switch': '',
              checked: !!(prefs && prefs.listen_enabled),
              onChange: (e) => savePref('listen_enabled', e.target.checked) }),
          ),
          h('div', { 'data-ws-row': '' },
            h('span', { 'data-ws-label': '' }, 'AI 工具面'),
            h('select', {
              'data-ws-select': '',
              value: (tools && tools.profile) || 'full',
              onChange: (e) => saveProfile(e.target.value),
            },
              h('option', { value: 'core' }, '精简（10 个）'),
              h('option', { value: 'full' }, '全部（' + ((tools && tools.all && tools.all.length) || 30) + ' 个）'),
              h('option', { value: 'custom' }, '自定义')),
            h('span', { 'data-ws-value': '' }, '当前：' + ((tools && tools.profile) === 'full' ? '全部' : ((tools && tools.profile) === 'custom' ? '自定义' : '精简')) + ' · 改完要重启 DSH 会话'),
          ),
          prefs && prefs.multi_agent_enabled ? h('div', { 'data-ws-note': '' }, '多智能体协作（实验）：已开启（peer_* 工具；名册见 state/agents.json）') : null,
          error ? h('div', { 'data-ws-error': '' }, error) : null,
        );
      }
      // ── 右侧边栏原型（sidebar.right.pane.tab）──────────────────────
      // 只做原型：iframe 嵌入鲸歌页面，复用现成界面，不重写。
      const RIGHT_KIND = 'whalesong-page';
      const RIGHT_ID = 'dsh-whalesong/whale-panel';
      function WhalePanel(props) {
        const [url, setUrl] = React.useState('');
        const [msg, setMsg] = React.useState('检查页面状态…');
        const [busy, setBusy] = React.useState(false);
        const [loading, setLoading] = React.useState(false);
        const sceneRef = React.useRef('');
        const urlRef = React.useRef('');
        const load = async () => {
          let found = '';
          let scene = '';
          try {
            const ov = await jget('/overview');
            if (ov && ov.ok) {
              scene = String(ov.scene || (Array.isArray(ov.scenes) && ov.scenes.length
                ? ((ov.scenes.find((item) => item.enabled) || ov.scenes[0]).name || '')
                : '') || '');
              if (scene) sceneRef.current = scene;
              const pages = Array.isArray(ov.pages) ? ov.pages : [];
              // 先认自己启动过的那个 url（不依赖“当前选中场景”）
              if (urlRef.current && pages.some((item) => item.url === urlRef.current)) {
                found = urlRef.current;
              }
              if (!found) {
                const sameScene = pages.find((item) => item.scene === scene);
                if (sameScene) found = String(sameScene.url);
              }
              // 同一时间只可能有一个页面在跑：就算它属于别的场景，也直接显示它，
              // 不要因为“默认场景不是它”就显示空状态（用户点启动会撞“已有页面在跑”）。
              if (!found && pages.length) found = String(pages[0].url);
              if (!found && ov.page && ov.page.url) found = String(ov.page.url);   // 旧宿主兼容
            }
          } catch { /* 读不到当没跑 */ }
          if (found) {
            if (found !== urlRef.current) setLoading(true);
            urlRef.current = found;
            setUrl(found);
            setMsg('');
          } else {
            // H23：不硬嵌 8898；没在跑就显示空状态 + 启动按钮
            urlRef.current = '';
            setUrl('');
            setMsg('鲸歌页面没在运行');
          }
        };
        const start = async () => {
          if (busy) return;
          setBusy(true);
          try {
            const json = await jpost('/open', { scene: sceneRef.current || '' });
            const info = (json && json.data) || {};
            if (json && json.ok && info.url) {
              setLoading(true);
              urlRef.current = String(info.url);
              setUrl(String(info.url));
              setMsg('');
            } else if (json && json.error === 'other_scene_running'
                       && json.running && json.running.url) {
              // 已有别的场景页面在跑：直接嵌它，不要让用户二选一
              setLoading(true);
              urlRef.current = String(json.running.url);
              setUrl(String(json.running.url));
              setMsg('');
            } else {
              const err = json && json.error;
              setMsg('启动失败：' + (typeof err === 'string' ? err : ((err && err.message) || '未知原因')));
            }
          } catch (err) {
            setMsg('启动失败：' + String(err?.message || err));
          } finally {
            setBusy(false);
          }
        };
        React.useEffect(() => {
          load();
          const timer = setInterval(load, 5000);   // 页面被停掉 -> 5 秒内切回空状态
          return () => clearInterval(timer);
        }, []);
        if (!url) {
          return h('div', { 'data-ws-embed-empty': '' },
            h('div', { 'data-ws-embed-msg': '' }, busy ? '正在启动鲸歌页面…' : msg),
            h('button', { type: 'button', 'data-ws-side': '', disabled: busy, onClick: start },
              busy ? '正在启动…' : '启动页面'));
        }
        const embedUrl = (() => {
          const sep = url.indexOf('?') >= 0 ? '&' : '?';
          // &v= 打破 HTML 缓存；&self= 当前会话 id（面板标「我」并默认发给别人）
          return url + sep + 'surface=sidebar&host=' + encodeURIComponent(location.origin)
            + '&v=' + Date.now() + (props && props.sessionId ? '&self=' + encodeURIComponent(props.sessionId) : '');
        })();
        // 缓冲层：iframe 首帧之前盖一层提示，避免“点了没反应/一片空白”
        return h('div', { 'data-ws-embed-wrap': '' },
          h('iframe', {
            'data-ws-embed': '',
            src: embedUrl,
            title: '鲸歌',
            onLoad: () => setLoading(false),
            style: { width: '100%', height: '100%', border: '0', display: 'block', background: 'transparent' },
          }),
          loading ? h('div', { 'data-ws-embed-load': '' }, '正在加载鲸歌页面…') : null,
        );
      }
      function WhaleTabTitle() {
        return h('span', { 'data-ws-tab-title': '' }, '鲸歌');
      }
      return {
        inject: ['slots'],
        apply(ctx) {
          // 这一层单独 try：样式/槽位出问题也只丢设置页
          try {
            // 安全模式（1.29-b）：面板出过问题时，用 ?ws-safe=1 打开一次，
            // 或控制台执行 localStorage.setItem('dsh-whalesong.safe','1') ——
            // 客户端半端直接不注册，**9 个工具照常可用**。清掉标记就恢复。
            let unsafe = false;
            try {
              unsafe = String(location.search || '').indexOf('ws-safe=1') >= 0
                || window.localStorage.getItem('dsh-whalesong.safe') === '1';
            } catch { /* 隐私模式拿不到 localStorage：当没开启 */ }
            if (unsafe) {
              console.info('[dsh-whalesong] 安全模式：设置面板已跳过（工具不受影响）。'
                + '去掉 ?ws-safe=1 或 localStorage.removeItem("dsh-whalesong.safe") 可恢复。');
              return;
            }
            const style = document.createElement('style');
            style.setAttribute('data-plugin-css', 'dsh-whalesong');
            style.textContent = CSS;
            document.head.appendChild(style);
            if (typeof ctx.effect === 'function') {
              ctx.effect(() => () => { try { style.remove(); } catch { /* 已移除 */ } }, 'dsh-whalesong: 设置页样式');
            }
            const slots = (typeof ctx.get === 'function' ? ctx.get('slots') : undefined) || ctx.slots;
            if (!slots) return;
            slots.inject('plugins.bundle.config', () => slots.register(
              { name: 'plugins.bundle.config', key: PKG },
              Panel,
            ));
            // T2：DSH 设置页左侧多一节「鲸歌」（状态 + 开关）
            slots.inject('settings.section', () => slots.register(
              { name: 'settings.section', id: 'whalesong', order: 40, label: () => '鲸歌' },
              Section,
            ));
            // 右侧边栏（H25：这是**可选增强**，服务缺席绝不能拖垮主 apply）
            // 三级回退：betterSidebar.registerTab -> DSH 原生 sidebarRightTabs + 槽位 -> 什么都不注册
            try {
              const pick = (name) => {
                try { if (ctx && ctx[name]) return ctx[name]; } catch { /* 未注入会抛 */ }
                try { return (typeof ctx.get === 'function') ? ctx.get(name) : undefined; } catch { return undefined; }
              };
              const state = { better: false, disposers: [] };
              const dropNative = () => {
                state.disposers.splice(0).forEach((fn) => {
                  try { if (typeof fn === 'function') fn(); } catch { /* 已经没了 */ }
                });
              };
              const mountBetter = (svc) => {
                if (state.better || !svc || typeof svc.registerTab !== 'function') return false;
                state.better = true;
                dropNative();
                try {
                  state.disposers.push(svc.registerTab({
                    id: RIGHT_KIND,
                    title: () => '鲸歌',
                    description: () => '串口操作面板（测试 demo）',
                    single: true,
                    order: 12,
                    component: (props) => h(WhalePanel, props),
                  }));
                } catch (err) {
                  console.info('[dsh-whalesong] better-sidebar 挂载失败（只影响右侧栏）', err);
                }
                return true;
              };
              const mountNative = () => {
                const tabRegistry = pick('sidebarRightTabs');
                if (!tabRegistry) return false;
                try {
                  state.disposers.push(ctx.effect(() => tabRegistry.register({
                    id: RIGHT_ID,
                    kind: RIGHT_KIND,
                    title: () => '鲸歌',
                    guide: [{
                      id: 'whalesong',
                      order: 12,
                      title: () => '鲸歌',
                      description: () => '串口操作面板（测试 demo）',
                    }],
                  }), 'dsh-whalesong: right sidebar tab type'));
                  state.disposers.push(slots.inject('sidebar.right.pane.tab', () => slots.register(
                    { name: 'sidebar.right.pane.tab', key: RIGHT_ID },
                    WhalePanel,
                  )));
                  state.disposers.push(slots.inject('sidebar.right.pane.tab.title', () => slots.register(
                    { name: 'sidebar.right.pane.tab.title', key: RIGHT_ID },
                    WhaleTabTitle,
                  )));
                } catch (err) {
                  console.info('[dsh-whalesong] 原生右侧栏挂载失败（只影响右侧栏）', err);
                  return false;
                }
                return true;
              };
              // 服务后到时也能补挂：作用域注入不阻塞主 apply
              if (typeof ctx.inject === 'function') {
                try {
                  ctx.inject(['betterSidebar'], (scoped) => {
                    mountBetter((scoped && scoped.betterSidebar) || pick('betterSidebar'));
                    return () => { state.better = false; };
                  });
                } catch { /* 没有作用域注入就只走立即路径 */ }
              }
              if (!state.better) {
                const now = pick('betterSidebar');
                if (!mountBetter(now) && !mountNative()) {
                  console.info('[dsh-whalesong] 右侧栏入口跳过：宿主没有 better-sidebar 也没有原生右侧栏服务'
                    + '（其余功能不受影响）');
                }
              }
            } catch (err) {
              console.info('[dsh-whalesong] 右侧栏入口跳过（只影响这个入口）', err);
            }
          } catch (err) {
            console.warn('[dsh-whalesong] 设置页注册失败（串口功能不受影响）：', err);
          }
        },
      };
    } catch (error) {
      // 兜底：宁可没有设置页，也不能让整个界面白屏
      console.warn('[dsh-whalesong] 客户端加载失败，设置页不可用（串口功能不受影响）：', error);
      return { apply() {} };
    }
  },
});
} catch (fatal) {
  // 连注册都失败（极罕见）：只留一行日志，工具那一半照常
  console.warn('[dsh-whalesong] 客户端半端注册失败（9 个工具不受影响）：', fatal);
}