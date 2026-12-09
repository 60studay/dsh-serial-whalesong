/* 设置页的 HTTP 端点（鲸歌）
 *
 * GET  /api/whalesong/prefs        读偏好
 * POST /api/whalesong/prefs        改 auto_open_browser
 * GET  /api/whalesong/overview?scene=名字
 *      场景列表 + 当前场景状态（端口/波特率/模式/补采 ok-fail/页面 pid+地址）
 * POST /api/whalesong/open         {scene} 起页面（webctl --action open）
 * POST /api/whalesong/stop         {scene} 停页面（webctl --action close）
 *
 * 三条防线照旧：没有 webServer 就跳过；同路径只注册一份；异常回 500 + 原因。
 */

import { randomUUID } from 'node:crypto';
import { promises as fsp } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROUTE = '/api/whalesong';
const MAX_BODY = 8 * 1024;
// H31-b：设置页 5 秒刷一次 overview；scan/页面 /status 都要轻缓存，
// 否则同一个页面状态被反复起 CLI、反复等串口。
const overviewCache = { scan: null, scanAt: 0, scanning: false, pending: null };

/** scan 的 stale-while-revalidate：第一次同步，之后永远用旧值 + 后台刷新。 */
async function overviewScan(runCli) {
  const now = Date.now();
  if (!overviewCache.scan) {
    if (!overviewCache.pending) {
      overviewCache.pending = Promise.resolve()
        .then(() => runCli(['scan']))
        .then((fresh) => { overviewCache.scan = fresh; overviewCache.scanAt = Date.now(); return fresh; })
        .catch(() => overviewCache.scan)
        .finally(() => { overviewCache.pending = null; });
    }
    return overviewCache.pending;
  }
  if (!overviewCache.scanning && now - overviewCache.scanAt > 15000) {
    overviewCache.scanning = true;
    Promise.resolve()
      .then(() => runCli(['scan']))
      .then((fresh) => { overviewCache.scan = fresh; overviewCache.scanAt = Date.now(); })
      .catch(() => { /* 后台刷新失败就继续用旧值 */ })
      .finally(() => { overviewCache.scanning = false; });
  }
  return overviewCache.scan;
}

const REGISTRY_KEY = Symbol.for('dsh-whalesong.prefs-api');
import { loadRoster, readMessages, sendMessage, extensionNotes, boardPathFor, multiAgentEnabled } from './peer_channel.js';
import { readDrafts, pendingCount, createDraft, updateDraft, approveDraft, discardDraft, draftsPath, dispatchAutonomy } from './dispatch.js';

function registry() {
  if (!globalThis[REGISTRY_KEY]) globalThis[REGISTRY_KEY] = { live: null };
  return globalThis[REGISTRY_KEY];
}

async function readJson(file) {
  try {
    return JSON.parse(await fsp.readFile(file, 'utf8'));
  } catch {
    return null;
  }
}

/** 找一个场景的网页实例记录（state/*.web.json 里的 scene 字段对得上） */
async function findPage(runtimeRoot, scene) {
  if (!runtimeRoot || !scene) return null;
  const dir = path.join(runtimeRoot, 'state');
  let names = [];
  try {
    names = await fsp.readdir(dir);
  } catch {
    return null;
  }
  for (const name of names) {
    if (!name.endsWith('.web.json')) continue;
    const info = await readJson(path.join(dir, name));
    if (info && info.scene === scene && info.url) {
      return { url: info.url, pid: info.pid ?? null, port: info.port ?? null };
    }
  }
  return null;
}


/** 页面 URL 还活着吗（800ms 探活；连不上/超时都算死）。 */
async function urlAlive(url) {
  if (!url) return false;
  try {
    const resp = await fetch(String(url) + '/ping', { signal: AbortSignal.timeout(400) });
    return resp.ok;
  } catch (error) {
    return false;
  }
}

/** 把死掉的页面条目从 pages.json / *.web.json 里清掉，返回清了几条。 */
async function pruneDead(runtimeRoot, scene) {
  if (!runtimeRoot) return 0;
  const stateDir = path.join(runtimeRoot, 'state');
  let removed = 0;
  try {
    const rows = await readJson(path.join(stateDir, 'pages.json'));
    if (Array.isArray(rows)) {
      const keep = [];
      for (const row of rows) {
        if (!row || !row.url) continue;
        const alive = await urlAlive(row.url);
        if (alive) keep.push(row);
        else removed += 1;
      }
      if (removed) {
        const file = path.join(stateDir, 'pages.json');
        await fsp.writeFile(file + '.tmp', JSON.stringify(keep), 'utf8');
        await fsp.rename(file + '.tmp', file);
      }
    }
  } catch (error) { /* pages.json 坏了就跳过 */ }
  try {
    const names = await fsp.readdir(stateDir);
    for (const name of names) {
      if (!name.endsWith('.web.json')) continue;
      const file = path.join(stateDir, name);
      const info = await readJson(file);
      if (!info || !info.url) continue;
      if (scene && info.scene && info.scene !== scene) continue;
      if (!(await urlAlive(info.url))) {
        await fsp.unlink(file).catch(() => {});
        removed += 1;
      }
    }
  } catch (error) { /* 没有 state 目录就算了 */ }
  return removed;
}

/** 列出所有活着的页面（H23）：侧栏不能只看“当前选中场景”的 page，
 *  否则默认场景不是它要嵌的那个时会一直判成“没在跑”。 */
async function listAlivePages(runtimeRoot) {
  const out = [];
  try {
    const rows = await readJson(path.join(runtimeRoot, 'state', 'pages.json'));
    if (Array.isArray(rows)) {
      for (const row of rows) {
        if (!row || !row.url) continue;
        if (await urlAlive(row.url)) {
          out.push({ scene: String(row.scene || ''), url: String(row.url), pid: row.pid ?? null });
        }
      }
    }
  } catch (error) { /* 读不到就当没有 */ }
  return out;
}

/** 按 scene 找活的页面实例：只复用**同场景**的登记（H24），再退回 web.json。 */
async function findInstance(runtimeRoot, scene) {
  if (!runtimeRoot || !scene) return null;
  const stateDir = path.join(runtimeRoot, 'state');
  try {
    const rows = await readJson(path.join(stateDir, 'pages.json'));
    if (Array.isArray(rows)) {
      for (const row of rows) {
        if (!row || !row.url) continue;
        // H24：打开 A 场景绝不能复用 B 场景的页面；不同场景直接跳过
        if (String(row.scene || '') !== scene) continue;
        if (await urlAlive(row.url)) {
          return { url: String(row.url), pid: row.pid ?? null, scene };
        }
      }
      // 该场景没有活条目；顺手清死条目（按行判断，不按传进来的 scene）
      await pruneDead(runtimeRoot, scene);
    }
  } catch (error) { /* 读不到就退回 web.json */ }
  return findPage(runtimeRoot, scene);
}

export function registerPrefsApi(ctx, { runCli, runtimeRoot = '', config = {} }) {
  if (typeof ctx.inject !== 'function') return;

  ctx.inject(['webServer'], (scoped) => {
    const reg = registry();
    if (reg.live) {
      try { reg.live(); } catch { /* 旧的已经没了 */ }
      reg.live = null;
    }

    const handler = async (req, res) => {
      try {
        const url = new URL(String(req.url ?? '/'), 'http://127.0.0.1');
        // E3：侧边栏 iframe 跑在鲸歌页面（127.0.0.1:8898），宿主在 DSH 端口 —— 跨端口同站。
        // 只对 /peer/* 放开 CORS，且只允许本机来源；其它接口维持原来的防跨站。
        if (url.pathname.startsWith(`${ROUTE}/peer/`)) {
          const origin = String(req.headers?.origin || '');
          const local = !origin || /^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(origin);
          if (local) {
            res.setHeader('Access-Control-Allow-Origin', origin || '*');
            res.setHeader('Access-Control-Allow-Headers', 'content-type');
            res.setHeader('Access-Control-Allow-Methods', 'GET,POST,OPTIONS');
            res.setHeader('Vary', 'origin');
          }
          if (req.method === 'OPTIONS') return send(res, 204, {});
        }
        // 防跨站
        const site = String(req.headers?.['sec-fetch-site'] ?? '');
        if (site && site !== 'same-origin' && site !== 'same-site' && site !== 'none') {
          return send(res, 403, { ok: false, error: '只接受本页面发来的请求' });
        }

        if (url.pathname === `${ROUTE}/prefs`) {
          if (req.method === 'GET') {
            const data = await runCli(['prefs']);
            if (data && typeof data === 'object') {
              data.multi_agent_enabled = multiAgentEnabled(config, runtimeRoot);
            }
            return send(res, 200, { ok: true, data });
          }
          if (req.method !== 'POST') {
            return send(res, 405, { ok: false, error: '只支持 GET / POST' });
          }
          const body = await readJsonBody(req);
          if (body === undefined) {
            return send(res, 400, { ok: false, error: '请求体必须是 JSON 对象' });
          }
          const boolKeys = ['auto_open_browser', 'listen_enabled'];
          const picked = boolKeys.filter((key) => typeof body[key] === 'boolean');
          if (!picked.length) {
            return send(res, 400, {
              ok: false,
              error: '要 at least one of: auto_open_browser / listen_enabled (true/false)',
            });
          }
          const sets = picked.map((key) => `${key}=${body[key] ? 'true' : 'false'}`);
          const data = await runCli(['prefs', '--set', ...sets]);
          return send(res, 200, { ok: true, data });
        }

        if (url.pathname === `${ROUTE}/overview`) {
          const scene = String(url.searchParams.get('scene') || '');
          // H31-b：设置页 5 秒刷新一次。scan 走 stale-while-revalidate：
          // 有旧值就立刻用，过期了后台重算（否则每 15 秒会有一刷卡 1~2 秒）。
          const scan = await overviewScan(runCli);
          let status = null;
          let statusError = '';
          const safeScene = String(scene || '').replace(/[^0-9A-Za-z\u4e00-\u9fff._-]+/g, '_');
          const pageInfo = await findInstance(runtimeRoot, scene);
          // 页面在答就用页面的 /status；页面忙/超时就当“暂时读不到”，
          // 不再 runCli status 二次等待（那会让 refresh 越堆越慢）。
          if (scene && pageInfo && pageInfo.url) {
            try {
              const resp = await fetch(pageInfo.url + '/status', {
                signal: AbortSignal.timeout(600),
              });
              if (resp.ok) status = await resp.json();
            } catch (error) {
              statusError = '页面忙（/status 超时），稍后自动重试';
            }
          }
          if (scene && !status && !(pageInfo && pageInfo.url)) {
            try {
              status = await runCli(['status', '--scene', scene]);
            } catch (error) {
              statusError = String(error?.message ?? error);
            }
          }
          const polls = (safeScene
            ? await readJson(path.join(runtimeRoot, 'state', 'polls.' + safeScene + '.json'))
            : null) || await readJson(path.join(runtimeRoot, 'state', 'polls.json'));
          // H20：polls 状态文件由页面进程写。页面换了/死了以后文件还留着，
          // 设置页会显示“补采 运行中 ok 0 / fail 8260”，其实是上一次会话的账 —— 用户以为还在采。
          // 判定：polls.pid 与当前页面 pid 不一致就当作过期，不当“运行中”展示。
          const pollsPid = Number(polls?.pid || 0);
          const pagePidNow = Number(pageInfo?.pid || 0);
          const pollsStale = Boolean(polls && pollsPid && pagePidNow && pollsPid !== pagePidNow);
          const alivePages = await listAlivePages(runtimeRoot);
          return send(res, 200, {
            ok: true,
            scenes: (scan?.scenes || []).map((item) => ({
              name: item.name,
              com: item.resolved?.device || item.com || '',
              baud: item.baud ?? 0,
              enabled: item.enabled !== false,
            })),
            scene,
            status,
            statusError,
            polls: polls && (!scene || polls.scene === scene) ? {
              active: Boolean(polls.active) && !pollsStale,
              stale: pollsStale,
              device: polls.device || '',
              ok: pollsStale ? null : (polls.ok_count ?? null),
              fail: pollsStale ? null : (polls.fail_count ?? null),
              lastError: pollsStale ? '' : (polls.last_err || ''),
            } : null,
            page: pageInfo,
            pages: alivePages,
            // H26：桌面版（Electron）里 window.open 会变成 DSH 自己的浮窗，
            // 客户端据此把“打开页面”改走宿主系统浏览器
            desktop: Boolean(process.versions && process.versions.electron),
          });
        }

        // E3 v0 正式三组接口（协作面板与工具共用同一份事实）。
        if (url.pathname === `${ROUTE}/peer/roster`) {
          const roster = loadRoster(runtimeRoot);
          let sessions = new Map();
          try {
            const svc = ctx.get('sessionController');
            const listed = await svc.list({}, AbortSignal.timeout(8000));
            sessions = new Map((listed.items || []).map((row) => [String(row.sessionId), row]));
          } catch (error) { sessions = new Map(); }
          const rows = roster.rows.map((row) => {
            const live = row.session ? sessions.get(row.session) : null;
            return { ...row, bound: Boolean(row.session),
              running: Boolean(live && live.running),
              agentAvailable: Boolean(live && live.agentAvailable) };
          });
          return send(res, 200, { ok: true, file: roster.file, created: roster.created,
            enabled: multiAgentEnabled(config, runtimeRoot),
            notes: extensionNotes(roster.rows), rows });
        }

        if (url.pathname === `${ROUTE}/peer/messages`) {
          const since = Math.max(0, Math.trunc(Number(url.searchParams.get('since')) || 0));
          const limit = Math.min(200, Math.max(1, Math.trunc(Number(url.searchParams.get('limit')) || 50)));
          return send(res, 200, { ok: true, ...readMessages(runtimeRoot, since, limit) });
        }

        if (url.pathname === `${ROUTE}/peer/send`) {
          if (req.method !== 'POST') return send(res, 405, { ok: false, error: '只支持 POST' });
          const body = await readJsonBody(req);
          if (body === undefined) return send(res, 400, { ok: false, error: '请求体必须是 JSON 对象' });
          const roster = loadRoster(runtimeRoot);
          const result = await sendMessage({
            hostCtx: ctx, runtimeRoot, rows: roster.rows,
            from: String(body.from || 'human-panel'), to: body.to,
            kind: body.kind, mode: body.mode, text: body.text, reply_to: body.reply_to, id: body.id,
            logBoard: Boolean(body.log_board),
            boardPath: boardPathFor(String(body.cwd || '')) || boardPathFor(process.cwd()),
          });
          return send(res, result.ok ? 200 : 400, {
            ok: Boolean(result.ok), duplicate: Boolean(result.duplicate),
            code: result.code || '', error: result.error || '',
            message: result.message || null, delivered: result.delivered || null,
          });
        }

        // E3 派工草稿：建/改/发/丢都在面板里做，AI 只有 serial_peer_draft
        if (url.pathname === `${ROUTE}/peer/drafts`) {
          const status = String(url.searchParams.get('status') || '');
          const rows = readDrafts(runtimeRoot, status);
          return send(res, 200, {
            ok: true, pending: pendingCount(runtimeRoot), rows,
            autonomy: dispatchAutonomy(config, runtimeRoot),
            file: draftsPath(runtimeRoot),
          });
        }
        if (url.pathname === `${ROUTE}/peer/draft`) {
          if (req.method !== 'POST') return send(res, 405, { ok: false, error: '只支持 POST' });
          const body = await readJsonBody(req);
          if (body === undefined) return send(res, 400, { ok: false, error: '请求体必须是 JSON 对象' });
          const result = createDraft(runtimeRoot, {
            from: String(body.from || 'panel'), target: body.target, title: body.title,
            why: body.why, accept: body.accept, body: body.body,
          });
          return send(res, result.ok ? 200 : 400, { ...result, pending: pendingCount(runtimeRoot) });
        }
        const dispatchMatch = url.pathname.match(new RegExp('^' + ROUTE + '/peer/dispatch/([^/]+)/(approve|update|discard)$'));
        if (dispatchMatch && req.method === 'POST') {
          const draftId = decodeURIComponent(dispatchMatch[1]);
          const action = dispatchMatch[2];
          const body = (await readJsonBody(req)) || {};
          const roster = loadRoster(runtimeRoot);
          if (action === 'approve') {
            const result = await approveDraft({
              runtimeRoot, hostCtx: ctx, rows: roster.rows, id: draftId,
              body: body.body, by: String(body.by || 'panel'),
              boardPath: boardPathFor(String(body.cwd || '')) || boardPathFor(process.cwd()),
            });
            return send(res, result.ok ? 200 : 400, { ...result, pending: pendingCount(runtimeRoot) });
          }
          if (action === 'update') {
            const result = updateDraft(runtimeRoot, draftId, body);
            return send(res, result.ok ? 200 : 400, { ...result, pending: pendingCount(runtimeRoot) });
          }
          const result = discardDraft(runtimeRoot, draftId, String(body.by || 'panel'));
          return send(res, result.ok ? 200 : 400, { ...result, pending: pendingCount(runtimeRoot) });
        }

        if (url.pathname === `${ROUTE}/open` || url.pathname === `${ROUTE}/stop`) {
          if (req.method !== 'POST') {
            return send(res, 405, { ok: false, error: '只支持 POST' });
          }
          const body = await readJsonBody(req);
          if (body === undefined) {
            return send(res, 400, { ok: false, error: '请求体必须是 JSON 对象' });
          }
          const scene = String(body.scene || '');
          if (!scene) return send(res, 400, { ok: false, error: '要指定场景' });
          const action = url.pathname.endsWith('/open') ? 'open' : 'close';
          // H26：桌面版（Electron）window.open 会弹 DSH 浮窗/返回 null，需要宿主替它开浏览器
          const wantBrowser = Boolean(body.open_browser);
          const wantApp = Boolean(body.app_mode);   // 显式“浮窗”（--app 独立窗口）
          const browserFlags = ['--open-browser', '--force-browser', '--by', 'human']
            .concat(wantApp ? ['--app'] : []);
          // H14：打开前先按实例记录看一眼（DSH 设置里连点两次不该报 500）
          const known = await findInstance(runtimeRoot, scene);
          if (action === 'open' && known) {
            let note = '页面已在运行（pid ' + (known.pid ?? '?') + '），直接复用';
            if (wantBrowser) {
              try {
                await runCli(['webctl', '--action', 'open', '--scene', scene].concat(browserFlags));
                note = wantApp ? '页面已在运行，已在浮窗打开' : '页面已在运行，已用系统浏览器打开';
              } catch (error) { note = '页面已在运行，但打开浏览器失败：' + String(error?.message ?? error); }
            }
            return send(res, 200, {
              ok: true,
              data: {
                running: true, already_running: true,
                pid: known.pid, url: known.url, scene,
                note,
              },
            });
          }
          const argv = ['webctl', '--action', action, '--scene', scene];
          if (action === 'open') {
            // 别的场景已经在跑：不要丢给 CLI 报"device not found"那种含糊错误，
            // 直接把现场交给客户端（它可以「打开那个页面」或「停掉再启动」）。
            const alivePages = await listAlivePages(runtimeRoot);
            const other = alivePages.find((row) => row.scene && row.scene !== scene);
            if (other) {
              if (wantBrowser) {
                try {
                  await runCli(['webctl', '--action', 'open', '--scene', other.scene].concat(browserFlags));
                } catch (error) { /* 打不开浏览器就只返回冲突信息 */ }
              }
              return send(res, 409, {
                ok: false,
                error: 'other_scene_running',
                message: '已有「' + other.scene + '」页面在跑（pid ' + (other.pid ?? '?') + '）',
                running: other,
                requested: scene,
              });
            }
            // 只负责起服务；浏览器标签由客户端 window.open 打开（否则会开两个）
            argv.push('--by', 'human');
            if (wantBrowser) argv.push('--open-browser');
            if (wantApp) argv.push('--app');
          }
          try {
            const data = await runCli(argv);
            if (action === 'close' && data && data.stopped === false) {
              // H14：webctl 按 scene 没找到 -> 按实例记录兜底（页面可能切过场景）
              const pageInfo = await findInstance(runtimeRoot, scene);
              let alive = false;
              if (pageInfo && pageInfo.url) {
                try {
                  const probe = await fetch(pageInfo.url + '/status', {
                    signal: AbortSignal.timeout(800),
                  });
                  alive = probe.ok;
                } catch (error) { alive = false; }
              }
              if (pageInfo && pageInfo.url && alive) {
                try {
                  await fetch(pageInfo.url + '/shutdown', {
                    method: 'POST',
                    headers: { 'content-type': 'application/json' },
                    body: '{}',
                    signal: AbortSignal.timeout(2000),
                  });
                } catch (error) { /* 已经退了也算成功 */ }
                return send(res, 200, {
                  ok: true,
                  data: { running: false, stopped: true, scene,
                          note: '按实例记录停掉了（页面实际场景可能已不同）' },
                });
              }
            }
            return send(res, 200, { ok: true, data });
          } catch (error) {
            const msg = String(error?.message ?? error);
            if (action === 'close' && /值守|guard/i.test(msg)) {
              return send(res, 409, { ok: false, error: '正在值守，不能停页面。' + msg });
            }
            return send(res, 500, { ok: false, error: msg });
          }
        }

        if (url.pathname === `${ROUTE}/tools`) {
          // H10：工具面（core/all/custom）+ 实际注册名单
          const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
          if (req.method === 'GET') {
            let core = [];
            try {
              core = JSON.parse(await fsp.readFile(path.join(root, 'tools', 'tool-profile.json'), 'utf8')).core || [];
            } catch (error) { core = []; }
            const all = [];
            try {
              const dir = path.join(root, 'tools');
              for (const name of await fsp.readdir(dir)) {
                if (!name.endsWith('.js')) continue;
                const body = await fsp.readFile(path.join(dir, name), 'utf8');
                for (const hit of body.matchAll(/name:\s*'(serial_[a-z_]+)'/g)) {
                  if (!all.includes(hit[1])) all.push(hit[1]);
                }
              }
            } catch (error) { /* 读不到就空 */ }
            const prefs = await runCli(['prefs']).catch(() => ({}));
            return send(res, 200, {
              ok: true,
              core,
              all: all.sort(),
              profile: String((prefs || {}).tool_profile || 'core'),
              checked: Array.isArray((prefs || {}).tool_checked) ? prefs.tool_checked : [],
            });
          }
          if (req.method !== 'POST') {
            return send(res, 405, { ok: false, error: '只支持 GET / POST' });
          }
          const body = await readJsonBody(req);
          if (body === undefined) {
            return send(res, 400, { ok: false, error: '请求体必须是 JSON 对象' });
          }
          const profile = String(body.profile || '').toLowerCase();
          if (!['core', 'full', 'custom'].includes(profile)) {
            return send(res, 400, { ok: false, error: 'profile 只能是 core / full / custom' });
          }
          const sets = [`tool_profile=${profile}`];
          if (Array.isArray(body.checked)) {
            sets.push(`tool_checked=${JSON.stringify(body.checked)}`);
          }
          const data = await runCli(['prefs', '--set', ...sets]);
          return send(res, 200, { ok: true, data });
        }

        return send(res, 404, { ok: false, error: '没有这个接口' });
      } catch (error) {
        return send(res, 500, { ok: false, error: String(error?.message ?? error) });
      }
    };

    scoped.effect(() => {
      const dispose = scoped.webServer.register({ kind: 'prefix', path: ROUTE, handler });
      const release = () => {
        if (typeof dispose === 'function') {
          try { dispose(); } catch { /* 已经注销过 */ }
        }
      };
      reg.live = release;
      // H31-b：后台预热 scan 缓存，避免用户第一次打开设置页时卡 1~2 秒。
      setTimeout(() => { overviewScan(runCli).catch(() => {}); }, 1500);
      return () => {
        if (reg.live === release) reg.live = null;
        release();
      };
    }, '鲸歌：设置页接口 /api/whalesong');
  });
}

function send(res, status, payload) {
  try {
    const text = JSON.stringify(payload);
    res.statusCode = status;
    res.setHeader('content-type', 'application/json; charset=utf-8');
    res.setHeader('cache-control', 'no-store');
    res.end(text);
  } catch {
    try { res.end('{"ok":false,"error":"响应序列化失败"}'); } catch { /* 连接已断 */ }
  }
}

function readJsonBody(req) {
  return new Promise((resolve) => {
    let size = 0;
    const chunks = [];
    let done = false;
    const finish = (value) => {
      if (done) return;
      done = true;
      resolve(value);
    };
    req.on('data', (chunk) => {
      size += chunk.length;
      if (size > MAX_BODY) {
        finish(undefined);
        return;
      }
      chunks.push(chunk);
    });
    req.on('error', () => finish(undefined));
    req.on('end', () => {
      try {
        const parsed = JSON.parse(Buffer.concat(chunks).toString('utf8') || '{}');
        finish(parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : undefined);
      } catch {
        finish(undefined);
      }
    });
  });
}
