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
  id: 'dsh-whalesong',
  factory: (require) => {
    try {
      // ← 验收 10 的故意异常请**插在这一行之后**（插在文件第一行任何插件都救不了）
      const React = require('react');
      const h = React.createElement;

      // 挂载 key = 包名（DSH 按包名把这一格派发到插件详情页）
      const PKG = 'dsh-whalesong';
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

  
  [data-ws-embed] { width: 100%; height: 100%; border: 0; }
  [data-ws-embed-empty] { display: flex; flex-direction: column; gap: 10px; align-items: center;
    justify-content: center; height: 100%; padding: 24px; font-size: 13px; }
  [data-ws-embed-msg] { color: var(--dsw-alias-label-tertiary, #8a9099); text-align: center; line-height: 20px; }
  [data-ws-tab-title] { display: inline-flex; align-items: center; gap: 4px; }

  [data-ws-side] {
    display: inline-flex; align-items: center; gap: 6px;
    border: 1px solid var(--dsh-border, rgba(128,128,128,.35));
    background: transparent; color: inherit; cursor: pointer;
    border-radius: 8px; padding: 4px 8px; font: inherit; line-height: 1.2;
  }
  [data-ws-side]:hover { background: var(--dsh-hover, rgba(128,128,128,.16)); }
  [data-ws-side-mark] { font-size: 14px; }
  [data-ws-side-label] { font-size: 12px; }
  @media (max-width: 720px) { [data-ws-side-label] { display: none; } }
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
              const pick = json.scenes.find((item) => item.enabled) || json.scenes[0];
              setScene(pick.name);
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

        const act = async (what) => {
          if (!scene) { setError('先选一个场景'); return; }
          // 同步开一个标签页：await 之后 window.open 会被浏览器拦掉
          let win = null;
          if (what === 'open') {
            try { win = window.open('about:blank', '_blank'); } catch { win = null; }
          }
          setBusy(what);
          setError('');
          try {
            const json = await jpost('/' + what, { scene });
            if (!json || !json.ok) {
              setError((json && json.error) || (what === 'open' ? '起页面失败' : '停页面失败'));
            } else {
              const info = (json && json.data) || {};
              setLastMsg(String(info.note || info.url || (what === 'open' ? '已打开' : '已停止')));
              if (win) {
                try {
                  if (info.url) win.location.href = info.url;
                  else win.close();
                } catch { /* 被拦/已关 */ }
              }
              await refresh(scene);
            }
          } catch (err) {
            setError(String(err?.message || err));
          } finally {
            if (win && win.closed === false && !win.location?.href?.startsWith?.('http')) {
              try { win.close(); } catch { /* 已关 */ }
            }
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
            h('span', { 'data-ws-value': '' },
              '当前：' + ((tools && tools.profile) === 'full' ? '全部'
                : ((tools && tools.profile) === 'custom' ? '自定义' : '精简'))
              + ' · 改完要重启 DSH 会话'),
          ),
          error ? h('div', { 'data-ws-error': '' }, error) : null,
        );
      }


      // ── 侧边栏兼容（sidebar.footer.action）─────────────────────────
      // DSH 的左侧栏底部是 list 槽位（Settings 旁边），收起成窄栏时只占一个图标位。
      // 我们只放一个入口：点开鲸歌页面；不替换整个侧边栏，也不改宽度/折叠逻辑。
      // ── 右侧边栏原型（sidebar.right.pane.tab）──────────────────────
      // 只做原型：把 iframe 塞进右侧栏页签，复用鲸歌网页本身，不重写界面。
      let openRightTab = null;
      const RIGHT_KIND = 'whalesong-page';
      const RIGHT_ID = 'dsh-whalesong/whale-panel';

      function WhalePanel() {
        const [url, setUrl] = React.useState('');
        const [msg, setMsg] = React.useState('正在找鲸歌页面…');
        const load = async () => {
          setMsg('正在找鲸歌页面…');
          let found = '';
          try {
            const ov = await jget('/overview');
            if (ov && ov.ok && ov.page && ov.page.url) found = String(ov.page.url);
          } catch { /* 读不到就用约定端口兜底 */ }
          // 原型兜底：overview 只报“当前选中场景”的页面，实际页面可能属于别的场景；
          // 先按约定端口 8898 直接嵌，嵌不出来就是页面没跑。
          setUrl(found || 'http://127.0.0.1:8898/');
          setMsg(found ? '' : '正在嵌入 8898（如果空白，说明鲸歌页面没在跑）');
        };
        React.useEffect(() => { load(); }, []);
        if (!url) {
          return h('div', { 'data-ws-embed-empty': '' },
            h('div', { 'data-ws-embed-msg': '' }, msg),
            h('button', { type: 'button', 'data-ws-side': '', onClick: load }, '重试'));
        }
        return h('iframe', {
          'data-ws-embed': '',
          src: url,
          title: '鲸歌',
          style: { width: '100%', height: '100%', border: '0', display: 'block', background: 'transparent' },
        });
      }

      function WhaleTabTitle() {
        return h('span', { 'data-ws-tab-title': '' }, '鲸歌');
      }

      function SidebarAction(props) {
        const [busy, setBusy] = React.useState(false);
        const wide = !(props && props.wide === false);
        const openPage = async () => {
          if (busy) return;
          setBusy(true);
          if (typeof openRightTab === 'function') {
            try { openRightTab(); setBusy(false); return; } catch { /* 退回到窗口 */ }
          }
          try {
            let url = '';
            let scene = '';
            try {
              const ov = await jget('/overview');
              if (ov && ov.ok) {
                scene = String(ov.scene || (Array.isArray(ov.scenes) && ov.scenes.length
                  ? (ov.scenes.find((item) => item.enabled) || ov.scenes[0]).name
                  : '') || '');
                if (ov.page && ov.page.url) url = String(ov.page.url);
              }
              if (!url && scene) {
                const r = await jpost('/open', { scene });
                url = String((r && r.data && r.data.url) || '');
              }
            } catch { url = ''; }
            if (url) window.open(url, 'whalesong-page', 'width=980,height=760');
          } finally {
            setBusy(false);
          }
        };
        return h('button', {
          type: 'button',
          'data-ws-side': '',
          title: '鲸歌：打开串口页面',
          'aria-label': '鲸歌',
          disabled: busy,
          onClick: openPage,
        },
          h('span', { 'data-ws-side-mark': '' }, '鲸'),
          wide ? h('span', { 'data-ws-side-label': '' }, '鲸歌') : null);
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
            // 右侧边栏原型：注册页签类型（stage 1）+ 内容/标题（stage 2）
            try {
              const tabRegistry = typeof ctx.get === 'function' ? ctx.get('sidebarRightTabs') : undefined;
              const rightbar = typeof ctx.get === 'function' ? ctx.get('sidebarRight') : undefined;
              if (tabRegistry) {
                ctx.effect(() => tabRegistry.register({
                  id: RIGHT_ID,
                  kind: RIGHT_KIND,
                  title: () => '鲸歌',
                  guide: [{
                    id: 'whalesong',
                    order: 12,
                    title: () => '鲸歌',
                    description: () => '串口操作面板（原型）',
                  }],
                }), 'dsh-whalesong: right sidebar tab type');
                slots.inject('sidebar.right.pane.tab', () => slots.register(
                  { name: 'sidebar.right.pane.tab', key: RIGHT_ID },
                  WhalePanel,
                ));
                slots.inject('sidebar.right.pane.tab.title', () => slots.register(
                  { name: 'sidebar.right.pane.tab.title', key: RIGHT_ID },
                  WhaleTabTitle,
                ));
              }
              if (rightbar && typeof rightbar.openTab === 'function') {
                openRightTab = () => rightbar.openTab(RIGHT_KIND);
              }
            } catch (err) {
              console.warn('[dsh-whalesong] 右侧栏页签注册失败（不影响其它入口）：', err);
            }

            // 侧边栏兼容：Settings 旁边加一个入口（list 槽位，additive，不替换任何东西）
            slots.inject('sidebar.footer.action', () => slots.register(
              { name: 'sidebar.footer.action', id: 'whalesong', order: 20, label: () => '鲸歌' },
              SidebarAction,
            ));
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
