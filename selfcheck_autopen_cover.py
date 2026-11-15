# -*- coding: utf-8 -*-
"""自检：会开串口的子命令，是否都在"自动弹页面"白名单里（1.87）。

## 为什么要有这条

2026-11-11 加了 `loopback` 子命令（会开两个串口），但忘了加进
`helpers/autoopen.js` 的 `AUTO_OPEN_SUBS` —— 于是"用串口就自动弹页面"
对环回静默失效。对面上次就是这么发现的。

这类漏法有个共同点：**新增一个子命令 → 只改一边**。所以这里做**双向比对**：

```
bridge.py 里"会开串口"的子命令  ⊆  AUTO_OPEN_SUBS
```

哪些算"会开串口"：CLI 里显式列出来的。为了不靠猜，这里用两张表：
  · 白名单：打开串口 / 写串口的子命令（人工维护，新增子命令时改这里）
  · 例外：明确不需要弹页面的（例如 `close` 只释放、`prefs` 只读写配置）

任一边新增而另一边没跟上 → 红。
"""

import io
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CLI = os.path.join(HERE, "serial_bridge", "cli.py")
AUTO = os.path.join(HERE, "helpers", "autoopen.js")

# 这些子命令会**打开串口**（新增时必须同步 AUTO_OPEN_SUBS）
TOUCHES_SERIAL = {
    "send": True,
    "read": True,
    "control": True,        # 取描述/传输信息时会解析串口
    "loopback": True,
    "watch": True,          # 监视模式占口
    "daemon": True,         # 管家持口
    "web": True,            # 网页实例持口（但它自己会开页面，见 SELF_OPENS_PAGE）
}

# 明确不需要弹页面（也从不碰串口）
NO_SERIAL = {"scan", "info", "status", "close", "prefs",
             # 2026-11-15：这两个也不开串口
             #   wait  —— 只读留言（等人类说话）
             #   guard —— 只读写 state/guard.json
             "wait", "guard"}
# 自己就会开页面（不需要"用串口顺手弹一张"）
SELF_OPENS_PAGE = {"web", "webctl"}


def cli_subcommands():
    """从 build_parser 里把所有子命令名抓出来。"""
    with open(CLI, encoding="utf-8") as handle:
        text = handle.read()
    names = set(re.findall(r'add_parser\("([a-z_]+)"\)', text))
    # 只读类（cli_query）与网页那组（cli_web）在别的文件里注册
    for extra in ("cli_query.py", "cli_web.py"):
        path = os.path.join(HERE, "serial_bridge", extra)
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as handle:
                names |= set(re.findall(r'add_parser\("([a-z_]+)"\)', handle.read()))
    return names


def auto_subs():
    with open(AUTO, encoding="utf-8") as handle:
        text = handle.read()
    match = re.search(r"AUTO_OPEN_SUBS\s*=\s*\[([^\]]*)\]", text)
    if not match:
        return set()
    return set(re.findall(r"'([a-z_]+)'", match.group(1)))


# ── 1.87 下半：白名单里的子命令，**真的能拿到 scene** 吗？ ─────────────────────
#
# 对面上次重启 DSH 后实测："白名单里有 loopback，但还是不弹页面"。
# 因为 pickScene 只看 `--scene`，而 loopback 的 argv 里根本没有它。
# 这条子检查用 node 直接调 pickScene，逐个构造**真实 argv**：
#   有 --scene 的 → 抄 --scene；
#   没有的（loopback）→ 用 --from 反查状态文件，必须能反查到唯一场景。

PICK_SCENE_PROBE = r"""
import { pickScene, inferSceneFromPort } from './helpers/autoopen.js';
import { mkdtempSync, mkdirSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';

const root = mkdtempSync(path.join(tmpdir(), 'autopen-'));
mkdirSync(path.join(root, 'state'), { recursive: true });
writeFileSync(path.join(root, 'state', '蓝牙AT.json'),
  JSON.stringify({ scene: '蓝牙AT', port: 'COM7' }));

const cases = [
  { name: 'send',     argv: ['send', '--scene', '蓝牙AT', '--command', 'V'] },
  { name: 'read',     argv: ['read', '--scene', '蓝牙AT'] },
  { name: 'control',  argv: ['control', '--scene', '蓝牙AT', '--action', 'ai'] },
  { name: 'loopback', argv: ['loopback', '--from', 'COM7', '--to', 'COM10', '--data', 'PING'] },
  { name: 'daemon',   argv: ['daemon', '--scene', '蓝牙AT'] },
  { name: 'watch',    argv: ['watch', '--scene', '蓝牙AT', '--command', 'P'] },
];

const out = cases.map((item) => ({ name: item.name, scene: pickScene(item.argv, root) }));
// 用户拍板选项 B：同一口多个场景时，取**状态文件最新**的那个（= 最近真的用过）
import { utimesSync } from 'node:fs';
const older = path.join(root, 'state', '另一个.json');
writeFileSync(older, JSON.stringify({ scene: '另一个', port: 'COM7' }));
const past = new Date(Date.now() - 3600 * 1000);
utimesSync(older, past, past);            // 让它比 蓝牙AT 旧
const ambiguous = inferSceneFromPort(root, 'COM7');

console.log(JSON.stringify({ out, ambiguous }));
"""


def check_pick_scene():
    node = _node()
    if not node:
        print("  SKIP 找不到 node，跳过 pickScene 检查")
        return []
    script = os.path.join(HERE, "_autopen_probe.mjs")
    with io.open(script, "w", encoding="utf-8") as handle:
        handle.write(PICK_SCENE_PROBE)
    try:
        proc = subprocess.run([node, script], capture_output=True, text=True,
                              encoding="utf-8", timeout=60, cwd=HERE)
    finally:
        try:
            os.remove(script)
        except OSError:
            pass
    problems = []
    payload = {}
    for line in (proc.stdout or "").splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                payload = json.loads(line)
            except ValueError:
                pass
    if not payload:
        detail = (proc.stderr or "").strip().splitlines()
        return ["pickScene 探针跑不起来：%s" % (detail[-1] if detail else "无输出")]
    for item in payload.get("out") or []:
        if not item.get("scene"):
            problems.append("%r 的 argv 拿不到 scene（这条子命令永远不会弹页面）" % item.get("name"))
        else:
            print("  PASS %-10s pickScene → %s" % (item.get("name"), item.get("scene")))
    if payload.get("ambiguous") != "蓝牙AT":
        problems.append("同一口两个场景时应返回**最近用过的那个**（蓝牙AT），实际 %r"
                        % payload.get("ambiguous"))
    else:
        print("  PASS 同一口多场景 → 取状态文件最新的那个（最近真的用过）")
    return problems


def _node():
    for item in (os.environ.get("DSH_NODE", ""),
                 r"C:\Users\Lenovo\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\node\bin\node.exe"):
        if item and os.path.isfile(item):
            return item
    import shutil
    return shutil.which("node") or ""


def main():
    print("=" * 70)
    print("自检：会开串口的子命令都在自动弹页面白名单里")
    print("=" * 70)
    subs = cli_subcommands()
    white = auto_subs()
    print("子命令（parser 里）: %s" % "、".join(sorted(subs)) or "(没抓到)")
    print("AUTO_OPEN_SUBS     : %s" % "、".join(sorted(white)))

    fails = 0
    unknown = sorted(s for s in subs
                     if s not in TOUCHES_SERIAL and s not in NO_SERIAL
                     and s not in SELF_OPENS_PAGE)
    for name in unknown:
        fails += 1
        print("  FAIL 新子命令 %r 没分类：请决定它是否开串口，"
              "并更新本自检的 TOUCHES_SERIAL / NO_SERIAL" % name)

    for name in sorted(TOUCHES_SERIAL):
        if name in SELF_OPENS_PAGE:
            print("  PASS %-10s 自己就会开页面（不算漏）" % name)
            continue
        if name not in white:
            fails += 1
            print("  FAIL %r 会开串口，但不在 AUTO_OPEN_SUBS 里（用串口不会弹页面）" % name)
        else:
            print("  PASS %-10s 在白名单里" % name)

    print("\n[2] 白名单里的子命令能否真的拿到 scene（1.87 下半）")
    for item in check_pick_scene():
        fails += 1
        print("  FAIL %s" % item)

    for name in sorted(white - set(TOUCHES_SERIAL) - NO_SERIAL - SELF_OPENS_PAGE):
        fails += 1
        print("  FAIL 白名单里的 %r 既不在 TOUCHES_SERIAL 也不在 NO_SERIAL"
              "（要么是错的，要么本自检该更新）" % name)

    print("=" * 70)
    total = len(TOUCHES_SERIAL) + len(unknown)
    print("PASS %d / FAIL %d" % (max(0, total - fails), fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
