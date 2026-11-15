/* 开关=开 时，"我在用串口干活"就顺手把网页开起来（只弹第一次）。
 *
 * 规矩（通讯板 12:48 / 12:49）：
 *   ① **不阻塞**：detached 子进程，不 await、不读输出、异常全吞。
 *      一次 serial_send 不能被开网页拖慢一毫秒（铁规则 R3）。
 *   ② **只弹第一次**：页面已经在跑就不动。走的是 `webctl --action open --open-browser`
 *      **不带 --force-browser**，复用路径因此不会弹（弹第二次就是用户骂过的"点一次弹一次"）。
 *   ③ **开关=关 就一点都不做**：读完偏好文件立刻返回，不 spawn、不检查、不建目录。
 *   ④ 取不到 `--scene` 就**不触发**（多场景时绝不猜）。
 *
 * 为什么挂在 runCli 上：它是所有工具的唯一咽喉，`argv[0]` 就是子命令，
 * 不用去改 send / read / control 三个工具。
 */

import { spawn } from 'node:child_process';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import path from 'node:path';

/** 哪些子命令算"真的在动这块板子"。纯查询 / 后台观察 / 开关自身都不算。 */
// 哪些子命令一用就该把页面叫出来。**新增会开串口的子命令必须加到这里**，
// 否则"用串口就自动弹页面"对那条命令静默失效（1.87：环回就漏了）。
// 自检 `selfcheck_autopen_cover.py` 会把 bridge.py 的子命令与这张表逐项比对。
export const AUTO_OPEN_SUBS = ['send', 'read', 'control', 'loopback', 'daemon', 'watch'];

// 默认 `= {}`：调用点漏传参数时也不能抛。函数体里每句都在 try/catch 内，
// 唯独"形参解构"发生在 try 之前，对面拿 maybeAutoOpen(undefined) 试出来过。
export function maybeAutoOpen({ argv, python, env, entry, runtimeRoot, sessionId } = {}) {
  try {
    if (!AUTO_OPEN_SUBS.includes(String(argv?.[0] ?? ''))) return;
    if (!readAutoOpen(runtimeRoot)) return;
    const scene = pickScene(argv, runtimeRoot);
    if (!scene) return;

    const child = spawn(
      python.file,
      [...(python.args ?? []), entry, 'webctl',
        '--action', 'open', '--scene', scene,
        // 2026-11-15 4：把「打开页面」这个动作所属的会话一起带上
        ...(sessionId ? ['--session', String(sessionId)] : []),
        // --reopen-if-idle：页面在跑但窗口被关了（看客心跳断）→ 把页面送回来。
        // 窗口还开着时它是空操作，所以不会"每条命令弹一个窗口"。
        '--open-browser', '--reopen-if-idle'],
      {
        cwd: path.dirname(entry),
        env,
        detached: true,
        stdio: 'ignore',
        windowsHide: true,
      },
    );
    // 起不来就算了：网页是锦上添花，绝不能连累这次串口调用。
    child.on('error', () => {});
    child.unref();
  } catch {
    /* 同上：这里任何异常都不许冒泡 */
  }
}

/** 读 <runtime_root>/ui-prefs.json。
 *
 * **默认开**（用户 2026-11-09 定的）：没写过这个文件、或者文件里没有这个键 → 开。
 * 只有用户**明确关掉**（`false`）才不弹。文件坏了才保守当关（读不懂就先别弹）。
 */
function readAutoOpen(runtimeRoot) {
  try {
    const raw = JSON.parse(
      readFileSync(path.join(runtimeRoot, 'ui-prefs.json'), 'utf8').replace(/^\uFEFF/, ''),
    );
    if (raw && typeof raw === 'object' && 'auto_open_browser' in raw) {
      return raw.auto_open_browser !== false;
    }
    return true;                       // 文件在但没这个键 → 用默认（开）
  } catch (error) {
    // 文件不存在（= 从没设置过）→ 开；文件存在但解析失败 → 关（读不懂就别弹）
    return false;
  }
}

/** 从 argv 里取场景名。
 *
 * 先看显式 `--scene`；没有就**按端口反查**（1.87 下半）：
 * `serial_loopback` 这类工具只有 `--from/--to`，没有场景名，
 * 于是以前永远弹不出页面。反查只认**唯一匹配**，多义就返回空（绝不猜）。
 */
export function pickScene(argv, runtimeRoot) {
  const index = argv.indexOf('--scene');
  if (index >= 0) {
    const explicit = String(argv[index + 1] ?? '').trim();
    if (explicit) return explicit;
  }
  const port = pickPort(argv);
  if (!port) return '';
  return inferSceneFromPort(runtimeRoot, port);
}

function pickPort(argv) {
  for (const flag of ['--from', '--com']) {
    const at = argv.indexOf(flag);
    if (at >= 0) {
      const value = String(argv[at + 1] ?? '').trim();
      if (value) return value;
    }
  }
  return '';
}

/** 端口 → 场景：只读 `<runtime_root>/state/*.json` 里的 `port` 字段。
 *
 *  为什么读状态文件而不是问 Python：这是**顺带开个网页**的路径，
 *  不能为它再起一个进程（一次工具调用不能被拖慢）。状态文件本来就是
 *  "场景 → 上次用的口"的唯一记录。
 *  多义（两个场景都记着同一个口）→ 返回空串，宁可不开也不猜。
 */
export function inferSceneFromPort(runtimeRoot, port) {
  try {
    const wanted = String(port || '').trim().toUpperCase();
    if (!wanted) return '';
    const dir = path.join(runtimeRoot, 'state');
    const entries = readdirSync(dir).filter(
      (name) => name.endsWith('.json') && !name.endsWith('.web.json'),
    );
    const hits = [];
    for (const name of entries) {
      const file = path.join(dir, name);
      try {
        const raw = JSON.parse(readFileSync(file, 'utf8').replace(/^\uFEFF/, ''));
        if (String(raw?.port ?? '').trim().toUpperCase() === wanted) {
          hits.push({ scene: name.slice(0, -'.json'.length), at: statSync(file).mtimeMs });
        }
      } catch { /* 单个文件坏了不影响别的 */ }
    }
    if (hits.length === 0) return '';
    if (hits.length === 1) return hits[0].scene;
    // 用户 11-12 拍板（选项 B）：同一口对应多个场景时，取**状态文件最新**的那个
    // = "最近真的用过这个口的场景"。这是按事实排序，不是猜。
    hits.sort((a, b) => b.at - a.at);
    return hits[0].scene;
  } catch {
    return '';
  }
}
