/**
 * dsh-whalesong（鲸歌）v2 —— 通用串口工具插件。
 *
 * 设计要点：
 * - 不常驻、不占口：每次调用临时打开串口，发完就读回显并关闭。
 * - 逻辑全在 Python 内核（serial_bridge/）：匹配、错误分类、判据引擎、控制权状态。
 *   这里只做参数编排、结果整形、以及把结构化错误翻译成模型能直接照着行动的提示。
 * - 零设备知识：本文件不认识任何具体命令字/故障字，一切来自场景配置。
 *
 * 每个"场景"= protocols/<场景名>/ 下的 config.json（串口、匹配规则、watch 块）+ protocol.md。
 */
import { execFile } from 'node:child_process';
import { promises as fsp, readFileSync } from 'node:fs';
import * as fsModule from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';

import { makeEnv, readJson, readJsonSync } from './helpers/env.js';
import { renderError } from './helpers/errors.js';
import { maybeAutoOpen } from './helpers/autoopen.js';
import { createUsageLog } from './helpers/usage_log.js';
import { promptSession } from './helpers/dshwake.js';
import { registerPrefsApi } from './helpers/prefs_api.js';
import { register as registerSerialTools } from './tools/serial.js';
import { register as registerLoopbackTools } from './tools/loopback.js';
import { register as registerNoteTools } from './tools/notes.js';
import { register as registerProbeTools } from './tools/probe.js';
import { register as registerControlTools } from './tools/control.js';
import { register as registerDaemonTools } from './tools/daemon.js';
import { register as registerGuardTools } from './tools/guard.js';
import { register as registerWaitTools } from './tools/wait.js';
import { register as registerRawTools } from './tools/raw.js';
import { register as registerWebTools } from './tools/web.js';
import { register as registerSceneTools } from './tools/scene.js';
import { register as registerClockTools } from './tools/clock.js';
import { register as registerKbTools } from './tools/kb.js';
import { register as registerTapTools } from './tools/tap.js';
import { register as registerLadderTools } from './tools/ladder.js';
import { register as registerLiveTools } from './tools/live.js';
import { register as registerSeqTools } from './tools/seq.js';
import { register as registerDiffTools } from './tools/diff.js';
import { register as registerHelpTools } from './tools/help.js';
import { register as registerSceneCheckTools } from './tools/scenecheck.js';

const execFileAsync = promisify(execFile);
const HERE = path.dirname(fileURLToPath(import.meta.url));
const ENTRY = path.join(HERE, 'bridge.py');
const VENDOR = path.join(HERE, 'vendor', 'pyserial-3.5');
const BUNDLED_PROTOCOLS = path.join(HERE, 'protocols');

export const name = 'whalesong';
// 只声明 tools：webServer 在命令行宿主里可能不存在，硬写进来会让插件起不来。
// 设置页接口那边用 `ctx.inject(['webServer'], ...)` 等它就绪（没有就永远挂着）。
export const inject = ['tools'];

const DEFAULT_PYTHON = process.env.DSH_PYTHON || 'python';
// 日志默认写到插件自己的目录下（跟着插件走，不碰用户家目录，也不暴露用户名）。
// 需要换位置就设环境变量 SERIAL_BRIDGE_LOG_DIR。
// B：装到只读目录（Program Files / npm 全局）也要能跑 —— 默认写用户可写目录，
// 规则必须与 serial_bridge/cli_base.py 的 _user_state_root() 完全一致。
function userStateRoot() {
  if (process.env.SERIAL_BRIDGE_LOG_DIR) return process.env.SERIAL_BRIDGE_LOG_DIR;
  const home = os.homedir();
  const candidates = [];
  if (process.platform === 'win32') {
    candidates.push(path.join(process.env.LOCALAPPDATA || path.join(home, 'AppData', 'Local'),
      'dsh-whalesong'));
  } else {
    candidates.push(path.join(process.env.XDG_STATE_HOME || path.join(home, '.local', 'state'),
      'dsh-whalesong'));
  }
  candidates.push(path.join(os.tmpdir(), 'dsh-whalesong'));
  for (const dir of candidates) {
    try {
      fsModule.mkdirSync(dir, { recursive: true });
      const probe = path.join(dir, '.writable');
      fsModule.writeFileSync(probe, '1');
      fsModule.unlinkSync(probe);
      return dir;
    } catch (error) { /* 试下一个 */ }
  }
  return candidates[candidates.length - 1];
}

const DEFAULT_LOG_ROOT = userStateRoot();
const CALL_TIMEOUT_MS = 25000;

/** 结构化错误的 kind → 给模型的一句话行动建议（与 kind 一一对应，不含设备语义）。 */

export function apply(ctx, config = {}) {
  const configuredPython =
    typeof config.pythonPath === 'string' && config.pythonPath.trim() !== ''
      ? config.pythonPath.trim()
      : DEFAULT_PYTHON;

  // 1.54：候选顺序**按"可靠程度"排**，并且跳过 Windows 商店别名的空壳 python.exe
  // （`C:\Users\<用户>\AppData\Local\Microsoft\WindowsApps\python.exe` 是个转发壳：
  //  启动时可能弹一个以 `C:\Users\...` 为标题的控制台窗口，而且经常没有 serial 模块）。
  const pythonCandidates = [];
  const bundledPython = process.env.DSH_HOME
    ? path.join(process.env.DSH_HOME, 'dsh-runtimes', 'dsh-primary-runtime',
      'dependencies', 'python', process.platform === 'win32' ? 'python.exe' : 'python3')
    : '';
  const explicitlyConfigured =
    typeof config.pythonPath === 'string' && config.pythonPath.trim() !== '';
  if (explicitlyConfigured) pythonCandidates.push({ file: configuredPython, args: [] });
  if (bundledPython) pythonCandidates.push({ file: bundledPython, args: [] });
  // F：平台自适应的候选顺序（POSIX 上 python3 才是常用名，Windows 有 py 启动器）
  if (process.platform === 'win32') {
    pythonCandidates.push({ file: 'python3', args: [] }, { file: 'python', args: [] },
      { file: 'py', args: ['-3'] });
  } else {
    pythonCandidates.push({ file: 'python3', args: [] }, { file: 'python', args: [] });
  }
  if (!explicitlyConfigured && !bundledPython) {
    // 配置和内置都没有时才把 `python` 放最前（总得有一个能跑的）
    pythonCandidates.unshift({ file: 'python', args: [] });
  }

  // logRoot 的决定顺序：插件配置 > 插件自带 config.json 的 log_root > 默认值。
  // 读 config.json 是为了让"插件进程"和"手动启动的网页"用同一个目录——
  // 否则两边各写一份 state，控制权就同步不上（Bug 3）。
  const bundledCommon = (() => {
    try {
      return JSON.parse(readFileSync(path.join(HERE, 'config.json'), 'utf8').replace(/^\uFEFF/, '')) ?? {};
    } catch {
      return {};
    }
  })();

  const bundledLogRoot =
    typeof bundledCommon?.log_root === 'string' ? bundledCommon.log_root.trim() : '';

  const logRoot =
    typeof config.logRoot === 'string' && config.logRoot.trim() !== ''
      ? config.logRoot.trim()
      : (bundledLogRoot || DEFAULT_LOG_ROOT);

  // runtime 目录：必须和 Python 的 cli._paths 同一套规则（env > config.json > <log_root>/.runtime），
  // 否则"开关=开 时自动开页面"会去读另一个文件，永远读到默认值。
  const bundledRuntimeRoot =
    typeof bundledCommon?.runtime_root === 'string' ? bundledCommon.runtime_root.trim() : '';
  const runtimeRoot =
    process.env.SERIAL_BRIDGE_RUNTIME_DIR || bundledRuntimeRoot || path.join(logRoot, '.runtime');

  const configuredProtocolRoot =
    typeof config.protocolRoot === 'string' && config.protocolRoot.trim() !== ''
      ? config.protocolRoot.trim()
      : undefined;

  const state = { python: undefined, protocolRoot: configuredProtocolRoot };

  async function resolveProtocolRoot() {
    if (state.protocolRoot) {
      const ok = await fsp.stat(state.protocolRoot).then((s) => s.isDirectory()).catch(() => false);
      if (ok) return state.protocolRoot;
    }
    state.protocolRoot = BUNDLED_PROTOCOLS;
    return state.protocolRoot;
  }

  async function resolvePython(env) {
    if (state.python) return state.python;

    // 1.54：**解释器要缓存到磁盘**，下次启动不再探测（每次调用都探测 = 每次都可能闪窗）
    const cachePath = path.join(runtimeRoot, 'python-cache.json');
    try {
      const cached = JSON.parse(readFileSync(cachePath, 'utf8').replace(/^\uFEFF/, ''));
      if (cached && typeof cached.file === 'string' && cached.file) {
        state.python = { file: cached.file, args: Array.isArray(cached.args) ? cached.args : [],
          version: String(cached.version || '') };
        return state.python;
      }
    } catch { /* 第一次运行没有缓存，正常 */ }

    const failures = [];
    // F：选中后把"用哪个解释器 + 版本"记进日志，用户排错时一眼能看到
  for (const candidate of pythonCandidates) {
      if (/[\\/]WindowsApps[\\/]/i.test(String(candidate.file))) {
        failures.push(`${candidate.file}: 跳过（Windows 商店别名，会弹空控制台窗口）`);
        continue;
      }
      try {
        const { stdout } = await execFileAsync(
          candidate.file,
          [...candidate.args, '-c',
            'import sys, serial; print(sys.version.split()[0] + " serial " + serial.VERSION)'],
          { env, encoding: 'utf8', timeout: 10000, windowsHide: true, maxBuffer: 1 << 20 },
        );
        state.python = { ...candidate, version: String(stdout).trim() };
        try {
          const logger = (ctx && ctx.logger) || console;
          const ver = String(stdout).trim();
          if (logger && typeof logger.info === 'function') {
            logger.info('[whalesong] python = ' + candidate.file + ' '
              + (candidate.args || []).join(' ') + ' (' + ver + ')');
          }
        } catch { /* 日志失败不影响启动 */ }
        try {
          await fsp.mkdir(runtimeRoot, { recursive: true });
          await fsp.writeFile(cachePath,
            JSON.stringify({ file: candidate.file, args: candidate.args,
              version: state.python.version }, null, 2), 'utf8');
        } catch { /* 缓存写不进去不影响使用 */ }
        return state.python;
      } catch (error) {
        const detail = String(error?.stderr ?? error?.message ?? '').trim().split(/\r?\n/)[0];
        failures.push(`${candidate.file}${candidate.args.length ? ' ' + candidate.args.join(' ') : ''}: ${detail || '不可用'}`);
      }
    }
    throw new Error(
      '找不到可用的 Python 解释器（需要 Python 3.8+）。\n' +
        `已尝试：\n  ${failures.join('\n  ')}\n` +
        '可在插件配置里用 pythonPath 指定解释器绝对路径。',
    );
  }

  /**
   * 跑一次 Python 内核，返回 data。
   * 内核总是输出一行 JSON：{ok:true,data} 或 {ok:false,error}。
   * 非零退出码不代表"调用失败"，只代表"业务失败"——两者都解析 JSON。
   */
  // 2026-11-15：可选第二次参数 { timeoutMs } —— serial_wait 要阻塞几十秒，
  // 用默认 25 秒会把等待砍掉（用户实测：wait 180s 直接报“鲸歌调用超时”）。
  async function runCli(argv, options) {
    // 2026-11-15：记下"最近在跟这个插件干活的会话"——页面叫醒时优先叫它（用户选的方案 A）。
    // 对面 12:40 指出：inject 里没有 agents，直接 ctx.agents?. 永远 undefined（这就是叫醒静默失败的原因），
    // 必须走 ctx.get('agents') 的可选访问，并且**落盘**，否则后台定时器里拿不到。
    try {
      const agents = ctx.get ? ctx.get('agents') : undefined;
      const initiator = agents?.currentInitiator?.();
      const sid = String(initiator?.sessionId || initiator?.id || '');
      if (sid) {
        rememberActiveSession(sid);
        writeLastSession(sid);
        // 2026-11-15（对面 18:00 ③）：登记表 —— 页面下拉从这里列候选
        let wscene = '';
        const at = argv.indexOf('--scene');
        if (at >= 0 && argv[at + 1]) wscene = String(argv[at + 1]);
        writeSessionRegistry(sid, wscene);
      }
    } catch (_) { /* 拿不到就算了 */ }

    // 2026-11-15 ⑤（对面 14:25 确认）：把宿主自己的地址落盘，
    // Python 侧（wake.py）优先读它 —— 跨平台就不用 tasklist+netstat 了。
    try {
      const ws = ctx.get ? ctx.get('webServer') : undefined;
      const origin = ws?.getOrigin?.() || '';
      if (origin) writeDshOrigin(origin);
    } catch (_) { /* 拿不到就算 */ }
    const timeoutMs = Math.max(1000, Math.min(300000,
      Number((options && options.timeoutMs) || CALL_TIMEOUT_MS)));
    const protocolRoot = await resolveProtocolRoot();
    let env = makeEnv({ logRoot, protocolRoot, vendor: VENDOR });
    const python = await resolvePython(env);
    // 1.54：把"这次用的是哪个解释器"告诉内核，`serial_status` 会带出来
    // （用户排查"黑窗标题是 C:\Users\..."时，第一件事就是确认到底跑了哪个 python）
    env = { ...env, SERIAL_BRIDGE_PYTHON: python.file };

    // 「开关=开 时用串口就自动开页面」挂在这里：runCli 是所有工具的唯一咽喉。
    // 里面不 await、不读输出、异常全吞——一次 serial_send 不能被它拖慢一毫秒。
    maybeAutoOpen({ argv, python, env, entry: ENTRY, runtimeRoot });

    let stdout = '';
    let stderr = '';
    let timedOut = false;
    try {
      const out = await execFileAsync(python.file, [...python.args, ENTRY, ...argv],
        { env, encoding: 'utf8', timeout: timeoutMs, windowsHide: true, maxBuffer: 8 << 20 });
      stdout = String(out.stdout ?? '');
      stderr = String(out.stderr ?? '');
    } catch (error) {
      stdout = String(error?.stdout ?? '');
      stderr = String(error?.stderr ?? '');
      timedOut = Boolean(error?.killed);
      if (!stdout.trim()) {
        if (timedOut) {
          throw new Error(`鲸歌调用超时（${timeoutMs} ms）：串口可能被占用，或设备没有回应`);
        }
        const detail = stderr.trim() || String(error?.message ?? error);
        throw new Error(`鲸歌启动失败：${detail.split(/\r?\n/).slice(-4).join('\n')}`);
      }
    }

    const line = stdout.trim().split(/\r?\n/).filter((item) => item.trim() !== '').pop() ?? '';
    let parsed;
    try {
      parsed = JSON.parse(line);
    } catch {
      throw new Error(`鲸歌返回了非 JSON 输出：${line.slice(0, 400)}`);
    }
    if (!parsed?.ok) {
      const error = parsed?.error ?? {};
      const failure = new Error(renderError(error.kind, error, '鲸歌返回失败'));
      failure.kind = error.kind;
      throw failure;
    }
    return parsed.data;
  }


  // B64：把"AI 现在在做什么"写到 state/ai-activity.json，页面据此显示"正在做：<工具>"
  function activityPath() {
    try {
      return path.join(userStateRoot(), '.runtime', 'state', 'ai-activity.json');
    } catch {
      return '';
    }
  }

  function writeActivity(tool, detail, done) {
    const file = activityPath();
    if (!file) return;
    try {
      fsModule.mkdirSync(path.dirname(file), { recursive: true });
      const payload = {
        at: Math.floor(Date.now() / 1000),
        tool: done ? '' : String(tool || ''),
        detail: done ? '' : String(detail || '').slice(0, 120),
        done: Boolean(done),
      };
      fsModule.writeFileSync(file, JSON.stringify(payload), 'utf8');
    } catch {
      /* 写不进去就算了，绝不能影响工具本身 */
    }
  }

  function activityDetail(args) {
    if (!args || typeof args !== 'object') return '';
    const parts = [];
    if (args.scene) parts.push(String(args.scene));
    if (args.command) parts.push(String(args.command));
    else if (args.text) parts.push(String(args.text));
    else if (args.query) parts.push(String(args.query));
    else if (args.action) parts.push(String(args.action));
    return parts.join(' ');
  }

  function register(tool) {
    // B64：包一层 execute —— 开始时写"正在做"，结束时写"完成"
    const wrapped = { ...tool };
    const original = tool.execute;
    if (typeof original === 'function') {
      wrapped.execute = async (args, execCtx) => {
        writeActivity(tool.name, activityDetail(args), false);
        try {
          return await original(args, execCtx);
        } finally {
          writeActivity(tool.name, '', true);
        }
      };
    }
    ctx.effect(() => {
      const disposer = ctx.tools.register(wrapped);
      return typeof disposer === 'function' ? disposer : () => {};
    });
  }

  const sceneParam = {
    type: 'string',
    description:
      'Scene name: the folder under the protocols directory (for example "蓝牙AT"). ' +
      'Use serial_list to see the configured scenes.',
  };


  // 各工具组的注册都走同一个 ctx：它们只拿到 runCli / register / sceneParam / logRoot，
  // 互相之间不共享任何状态（每个 execute 独立跑一次 CLI）。
  // 2026-11-15：直连（helpers/direct.js）成功后不走 runCli，
  // 于是挂在那里的「自动开网页」钩子会漏掉。这里给工具层单独暴露一个入口。
  const autoOpen = (scene) => {
    try {
      // maybeAutoOpen 从 argv 里取 --scene，所以这里必须带上场景
      const argv = ['send', '--scene', String(scene || '')];
      resolvePython(makeEnv({ logRoot, protocolRoot, vendor: VENDOR }))
        .then((py) => maybeAutoOpen({
          argv,
          python: py,
          sessionId: activeSessionId,
          env: { ...makeEnv({ logRoot, protocolRoot, vendor: VENDOR }), SERIAL_BRIDGE_PYTHON: py.file },
          entry: ENTRY,
          runtimeRoot,
          scene,
        }))
        .catch(() => {});
    } catch (_) { /* 开网页是锦上添花，绝不冒泡 */ }
  };

  // ── 叫醒（用户 2026-11-15 定的方案 A：叫最近活跃的会话）────────────────────
  // 页面点「开始值守」时写一份 state/wake.json；这里每 3 秒看一眼，有就注入一条消息。
  // 注入走的是 DSH 自己的会话 RPC（session/prompt），等于"用户又说了一句"。
  let activeSessionId = '';
  function rememberActiveSession(id) { if (id) activeSessionId = id; }

  function wakePath() { return path.join(runtimeRoot, 'state', 'wake.json'); }
  function lastSessionPath() { return path.join(runtimeRoot, 'state', 'last-session.json'); }
  function lastWakePath() { return path.join(runtimeRoot, 'state', 'last-wake.json'); }

  /** 把"最近跟插件干活的那个会话"落盘 —— 后台定时器里内存变量可能已经没了。 */
  function writeDshOrigin(origin) {
    try {
      const file = path.join(runtimeRoot, 'state', 'dsh-origin.json');
      fsModule.mkdirSync(path.dirname(file), { recursive: true });
      fsModule.writeFileSync(file, JSON.stringify({ origin: String(origin), at: Date.now() }), 'utf8');
    } catch (_) { /* 写不进就算了 */ }
  }

  function writeSessionRegistry(sessionId, scene) {
    try {
      const file = path.join(runtimeRoot, 'state', 'sessions.json');
      fsModule.mkdirSync(path.dirname(file), { recursive: true });
      let data = {};
      try { data = JSON.parse(readFileSync(file, 'utf8').replace(/^\uFEFF/, '')) || {}; } catch (_) { data = {}; }
      const now = Date.now();
      const old = data[String(sessionId)] || {};
      data[String(sessionId)] = {
        last_seen: now,
        scene: String(scene || old.scene || ''),
        role: String(old.role || 'unknown'),
      };
      const keys = Object.keys(data)
        .filter((k) => now - Number((data[k] || {}).last_seen || 0) < 24 * 3600 * 1000)
        .sort((a, b) => Number(data[b].last_seen) - Number(data[a].last_seen))
        .slice(0, 20);
      const out = {};
      for (const k of keys) out[k] = data[k];
      fsModule.writeFileSync(file, JSON.stringify(out), 'utf8');
    } catch (_) { /* 写不进就算了 */ }
  }

  function writeLastSession(sessionId) {
    try {
      fsModule.mkdirSync(path.dirname(lastSessionPath()), { recursive: true });
      fsModule.writeFileSync(lastSessionPath(),
        JSON.stringify({ sessionId: String(sessionId), at: Date.now() }), 'utf8');
    } catch (_) { /* 写不进就算了 */ }
  }

  function readLastSession() {
    try {
      const raw = JSON.parse(readFileSync(lastSessionPath(), 'utf8').replace(/^\uFEFF/, ''));
      const sid = String(raw?.sessionId || '');
      // 只认 12 小时内的：太旧的可能早就关掉了
      if (!sid || Date.now() - Number(raw?.at || 0) > 12 * 3600 * 1000) return '';
      return sid;
    } catch (_) {
      return '';
    }
  }

  /** 最近一次叫醒的结果（页面会读它显示"叫醒成功/没找到会话"）。 */
  function writeLastWake(payload) {
    try {
      fsModule.mkdirSync(path.dirname(lastWakePath()), { recursive: true });
      fsModule.writeFileSync(lastWakePath(), JSON.stringify(payload), 'utf8');
    } catch (_) { /* 同上 */ }
  }

  function readWake() {
    try {
      const raw = JSON.parse(readFileSync(wakePath(), 'utf8').replace(/^\uFEFF/, ''));
      return raw && typeof raw === 'object' ? raw : null;
    } catch (_) {
      return null;
    }
  }

  function dropWake() {
    try { fsp.unlink(wakePath()).catch(() => {}); } catch (_) { /* 已经没有就算了 */ }
  }

  let waking = false;
  async function checkWake() {
    if (waking) return;
    const req = readWake();
    if (!req || !req.id) return;
    const ageMs = Date.now() - Number(req.at || 0);
    if (!Number.isFinite(ageMs) || ageMs > 120000) { dropWake(); return; }   // 2 分钟前的请求作废
    waking = true;
    try {
      // 三级兜底：请求自带 -> 内存记住的 -> 落盘的 -> 环境变量。
      // 一个都没有时必须留痕（对面 12:40：静默删文件让失败长得像成功）。
      const target = String(
        req.sessionId || activeSessionId || readLastSession() || process.env.DSH_SESSION_ID || '',
      );
      if (!target) {
        writeLastWake({ result: 'no_session', at: Date.now(), scene: req.scene || '' });
        dropWake();
        return;
      }
      const where = req.scene ? `（场景 ${req.scene}）` : '';
      const said = String(req.text || `值守已开${where}。先读一下留言/通讯板，再继续工作。`);
      const out = await promptSession({
        // 宿主进程里没有 DSH_WEB_URL（那是 shell 才有），所以要有兜底：
        // 环境变量 -> 插件配置 baseUrl -> 本机默认 8899
        // 宿主自己知道地址：webServer.getOrigin()（桌面版/网页版各自的端口都对）
        baseUrl: process.env.DSH_WEB_URL
          || (ctx.config && ctx.config.baseUrl)
          || (() => { try { return ctx.get('webServer')?.getOrigin?.() || ''; } catch (_) { return ''; } })()
          || 'http://127.0.0.1:8899',
        sessionId: target,
        text: `（来自页面 · 你点了开始值守）${said}`,
      });
      if (!out?.ok) console.warn(`wake failed: ${out?.reason || 'unknown'}`);
      writeLastWake({
        result: out?.ok ? 'ok' : 'error',
        reason: out?.ok ? '' : String(out?.reason || 'unknown'),
        target, at: Date.now(), scene: req.scene || '',
      });
      dropWake();
    } catch (exc) {
      console.warn(`wake threw: ${String(exc && exc.message || exc)}`);
      dropWake();
    } finally {
      waking = false;
    }
  }

  try {
    const timer = ctx.setInterval(() => { checkWake().catch(() => {}); }, 3000);
    if (typeof timer === 'function') ctx.on('dispose', timer);
  } catch (_) {
    // 没有 ctx.setInterval 就退化成"每次工具调用时检查一次"（runCli 里已经会调 remember，这里兜底）
    setInterval(() => { checkWake().catch(() => {}); }, 5000).unref?.();
  }

  // ── 值守的后台心跳（2026-11-15 22:5x）─────────────────────────────────────
  // 页面活着时由页面自己的 heartbeat 每 6 秒 tick；可页面一死就没人再判"界面超时"，
  // 也发不出"值守结束"的收尾叫醒。插件这边兜一层：10 秒一次，只在值守活动/有待收尾时。
  try {
    const guardFile = path.join(runtimeRoot, 'state', 'guard.json');
    const tickTimer = ctx.setInterval(() => {
      let data = null;
      try {
        data = JSON.parse(readFileSync(guardFile, 'utf8').replace(/^\uFEFF/, ''));
      } catch (_) {
        return;                                   // 没值守文件 / 读不动：什么都不做
      }
      if (!data || (!data.active && !data.pending_wake)) return;
      const argv = ['guard', '--action', 'tick'];
      const scene = String(data.scene || '').trim();
      if (scene) argv.push('--scene', scene);
      runCli(argv).catch(() => {});
    }, 10000);
    if (typeof tickTimer === 'function') ctx.on('dispose', tickTimer);
  } catch (_) { /* 没有 ctx.setInterval：靠页面自己的 heartbeat 兜 */ }

  // ── 值守协议进系统提示（2026-11-15，用户："约定不行，别人用也要自动生效"）──
  // 值守开着时才出现，关着不占上下文。规则来自用户实测出来的需求：
  //   · 值守里后续消息属于同一轮，不要让它重开一轮
  //   · 所以回复完要接着 serial_wait，直到用户结束值守或说停
  try {
    const sp = ctx.get ? ctx.get('systemPrompt') : undefined;
    if (sp && typeof sp.context === 'function') {
      ctx.effect(() => sp.context({
        name: 'whalesong-guard-protocol',
        order: 900,
        required: false,
        text: () => {
          try {
            const guardFile = path.join(runtimeRoot, 'state', 'guard.json');
            const data = JSON.parse(readFileSync(guardFile, 'utf8').replace(/^\uFEFF/, ''));
            if (!data || data.active !== true) return '';
            // 2026-11-17 22:35（省钱三件之一）：**这段必须是静态的**。
            // 以前把剩余秒数写进来 —— 每过几秒提示词就变一次，
            // 整个前缀缓存每轮都失效（值守 6 分钟实测最贵的一项）。
            // 剩余时间不写进提示词，需要的人看 serial_guard status 即可。
            return [
              '【鲸歌值守协议】值守开着。用户在页面说的话都算**同一轮**。',
              '· 通道规则：用户只看得到 serial_say 的内容；你在 DSH 里写的文本用户看不到。',
              '· 回话仪式（三步）：a) 拿到人的话先 serial_say 回一句（哪怕“收到，我在做”）；',
              '  b) 干活（发命令/读数据）；c) 干完再 serial_say 报结果，然后 serial_wait 等下一句。',
              '· 每轮结束前必须 serial_wait(scene) 等下一句；',
              '  不想干等也要先 serial_notes 读一次 —— 否则人的话不会叫醒你，会积压。',
              '· 拿到就办完再等；等不到不算失败（消息留在 notes，下次被叫醒还在）。',
              '· 只有三种收尾：用户说停 / 用户结束值守 / 连等两三趟都没人说话。',
            ].join('\n');
          } catch (_) {
            return '';
          }
        },
      }));
    }
  } catch (_) { /* 没有 systemPrompt 服务就跳过 */ }

  // F2（台账 2026-11-18）：默认只暴露 9 个核心工具。
  // 名单在 tools/tool-profile.json；toolProfile: "full" 才注册全部 ——
  // 目的很实在：19 个工具的 schema 每轮都要进上下文，只留日常用的那几个。
  const CORE_TOOLS = (() => {
    try {
      return new Set(readJsonSync(path.join(HERE, 'tools', 'tool-profile.json')).core || []);
    } catch (_) {
      return null;      // 读不到就不限制（宁多勿缺）
    }
  })();
  // H10：页面上选的工具面（Python 镜像到 state/tool-profile.json）优先于 config.toolProfile
  const uiPrefs = (() => {
    try {
      return JSON.parse(readFileSync(path.join(runtimeRoot, 'state', 'tool-profile.json'), 'utf8')) || {};
    } catch (_) { return {}; }
  })();
  // H10：config 手写的 toolProfile 优先（页面镜像只在没手写时生效）
  const toolProfile = String(config.toolProfile || uiPrefs.tool_profile || 'full').toLowerCase();
  const checkedTools = Array.isArray(uiPrefs.tool_checked) ? new Set(uiPrefs.tool_checked) : null;
  const allowTool = (name) => {
    if (toolProfile === 'full') return true;
    if (toolProfile === 'custom') return checkedTools ? checkedTools.has(String(name || '')) : true;
    return CORE_TOOLS ? CORE_TOOLS.has(name) : true;
  };
  // H11：工具使用埋点（H29-a：月度文件 + 明细字段，实现在 helpers/usage_log.js）
  const usageLog = createUsageLog({
    stateDir: path.join(runtimeRoot, 'state'),
    sessionId: () => {
      try { return String(activeSessionId || readLastSession() || ''); } catch (_) { return ''; }
    },
  });
  const withUsage = (def) => {
    const original = def?.execute;
    if (typeof original !== 'function') return def;
    return {
      ...def,
      async execute(...callArgs) {
        const started = Date.now();
        let argsBytes = 0;
        try { argsBytes = String(JSON.stringify(callArgs[0] || {})).length; } catch (_) { argsBytes = 0; }
        let ok = true;
        let failKind = '';
        let resultBytes = 0;
        try {
          const result = await original.apply(this, callArgs);
          try { resultBytes = String(JSON.stringify(result ?? '')).length; } catch (_) { resultBytes = 0; }
          return result;
        } catch (error) {
          ok = false;
          failKind = usageLog.failKind(error);
          throw error;
        } finally {
          const scene = callArgs[0] && callArgs[0].scene;
          usageLog.append(def.name, scene, ok, Date.now() - started,
            { argsBytes, resultBytes, failKind });
        }
      },
    };
  };
  // H29-b：工具目录（help 的索引从这里生成，不手写第二份）。
  // 在 profile 过滤之前登记，所以即使只开核心工具，help 也能列全。
  const toolCatalog = [];
  const briefParams = (schema) => {
    try {
      const props = (schema && schema.properties) || {};
      const required = new Set(Array.isArray(schema && schema.required) ? schema.required : []);
      return Object.keys(props).map((key) => ({
        name: key,
        type: String((props[key] && props[key].type) || 'any'),
        required: required.has(key),
        desc: String((props[key] && props[key].description) || ''),
      }));
    } catch (_) { return []; }
  };
  const registerTool = (def) => {
    if (def && def.name) {
      toolCatalog.push({
        name: String(def.name),
        description: String(def.description || ''),
        params: briefParams(def.parameters),
      });
    }
    if (!allowTool(def?.name)) return undefined;
    return register(withUsage(def));
  };

  const toolCtx = { register: registerTool, runCli, sceneParam, logRoot, autoOpen,
    catalog: toolCatalog };
  registerGuardTools(toolCtx);
  registerWaitTools(toolCtx);
  registerRawTools(toolCtx);
  registerSerialTools(toolCtx);
  registerLoopbackTools(toolCtx);
  registerNoteTools(toolCtx);
  registerProbeTools(toolCtx);
  registerControlTools(toolCtx);
  registerDaemonTools(toolCtx);
  registerWebTools(toolCtx);
registerSceneTools(toolCtx);
  registerClockTools(toolCtx);
  registerKbTools(toolCtx);
  registerTapTools(toolCtx);
  registerLadderTools(toolCtx);
  registerLiveTools(toolCtx);
  registerSeqTools(toolCtx);
  registerDiffTools(toolCtx);
  registerHelpTools(toolCtx);
  registerSceneCheckTools(toolCtx);

  // 设置页那一个开关的后端入口（没有 webServer 的宿主里自动跳过）。
  registerPrefsApi(ctx, { runCli, runtimeRoot });
}
