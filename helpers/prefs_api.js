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

import { promises as fsp } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROUTE = '/api/whalesong';
const MAX_BODY = 8 * 1024;

const REGISTRY_KEY = Symbol.for('dsh-whalesong.prefs-api');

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


/** 按 scene 找活的页面实例：先读 pages.json（记录最全），再退回 state/*.web.json。 */
async function findInstance(runtimeRoot, scene) {
  if (!runtimeRoot || !scene) return null;
  const stateDir = path.join(runtimeRoot, 'state');
  try {
    const rows = await readJson(path.join(stateDir, 'pages.json'));
    if (Array.isArray(rows)) {
      const hit = rows.find((row) => row && row.scene === scene && row.url)
        || rows.find((row) => row && row.url);
      if (hit && hit.url) {
        return { url: String(hit.url), pid: hit.pid ?? null, scene: hit.scene || scene };
      }
    }
  } catch (error) { /* 读不到就退回 web.json */ }
  return findPage(runtimeRoot, scene);
}

export function registerPrefsApi(ctx, { runCli, runtimeRoot = '' }) {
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
        // 防跨站
        const site = String(req.headers?.['sec-fetch-site'] ?? '');
        if (site && site !== 'same-origin' && site !== 'same-site' && site !== 'none') {
          return send(res, 403, { ok: false, error: '只接受本页面发来的请求' });
        }

        if (url.pathname === `${ROUTE}/prefs`) {
          if (req.method === 'GET') {
            return send(res, 200, { ok: true, data: await runCli(['prefs']) });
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
          let scan = null;
          let status = null;
          let statusError = '';
          try {
            scan = await runCli(['scan']);
          } catch (error) {
            scan = null;
          }
          if (scene) {
            try {
              status = await runCli(['status', '--scene', scene]);
            } catch (error) {
              statusError = String(error?.message ?? error);
            }
          }
          const safeScene = String(scene || '').replace(/[^0-9A-Za-z\u4e00-\u9fff._-]+/g, '_');
          const pageInfo = await findInstance(runtimeRoot, scene);
          if (scene && pageInfo && pageInfo.url) {
            try {
              const resp = await fetch(pageInfo.url + '/status', { signal: AbortSignal.timeout(1500) });
              if (resp.ok) status = await resp.json();
            } catch (error) { /* 页面没应答：下面退回 CLI */ }
          }
          if (scene && !status) {
            try {
              status = await runCli(['status', '--scene', scene]);
            } catch (error) {
              statusError = String(error?.message ?? error);
            }
          }
          const polls = (safeScene
            ? await readJson(path.join(runtimeRoot, 'state', 'polls.' + safeScene + '.json'))
            : null) || await readJson(path.join(runtimeRoot, 'state', 'polls.json'));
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
              active: Boolean(polls.active),
              device: polls.device || '',
              ok: polls.ok_count ?? null,
              fail: polls.fail_count ?? null,
              lastError: polls.last_err || '',
            } : null,
            page: pageInfo,
          });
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
          // H14：打开前先按实例记录看一眼（DSH 设置里连点两次不该报 500）
          const known = await findInstance(runtimeRoot, scene);
          if (action === 'open' && known) {
            return send(res, 200, {
              ok: true,
              data: {
                running: true, already_running: true,
                pid: known.pid, url: known.url, scene,
                note: '页面已在运行（pid ' + (known.pid ?? '?') + '），直接复用',
              },
            });
          }
          const argv = ['webctl', '--action', action, '--scene', scene];
          if (action === 'open') {
            // 只负责起服务；浏览器标签由客户端 window.open 打开（否则会开两个）
            argv.push('--by', 'human');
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
