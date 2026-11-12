# -*- coding: utf-8 -*-
"""自检：自家残留的识别（1.91）。

对面 12:55 的三条判据里，能离线验的部分：

1. **只认本插件绝对路径**：命令行里带 `serial_bridge` 但**在别的目录** → 不算自家
2. **活的不算残留**：有锁文件 / 是登记的页面实例 → 落到 `alive`，绝不进 `stale`
3. **stale 才可清理**：没有锁、没有登记 → 进 `stale`
4. 自己（`os.getpid()`）永远不出现
"""

import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from serial_bridge import selfclean  # noqa: E402

PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  PASS %s" % name)
    else:
        FAIL += 1
        print("  FAIL %s %s" % (name, detail))


def main():
    print("=" * 70)
    print("自检：自家残留识别（1.91）")
    print("=" * 70)

    plugin = HERE
    root = tempfile.mkdtemp(prefix="selfclean-")
    os.makedirs(os.path.join(root, "locks"), exist_ok=True)
    os.makedirs(os.path.join(root, "state"), exist_ok=True)

    # 假的进程表：全部由测试注入
    fake = [
        (1001, 'python %s\\bridge.py send --hold' % plugin),
        (1002, 'python %s\\bridge.py send --command V' % plugin),
        (1003, 'python %s\\serial_bridge\\web_service.py' % plugin),
        (2001, 'python C:\\other-work\\serial_bridge\\bridge.py send'),
        (2002, 'python C:\\other-work\\dsh-serial-bridge\\bridge.py send --hold'),
    ]
    original = selfclean._processes
    selfclean._processes = lambda: fake
    try:
        # 1001 = 正在持锁收发（活）；1003 = 页面实例（活）；1002 = stale
        with open(os.path.join(root, "locks", "COM7.lock"), "w", encoding="utf-8") as handle:
            json.dump({"device": "COM7", "pid": 1001, "ts": time.time()}, handle)
        with open(os.path.join(root, "state", "蓝牙AT.web.json"), "w", encoding="utf-8") as handle:
            json.dump({"scene": "蓝牙AT", "pid": 1003, "port": 8900}, handle)

        report = selfclean.inspect(plugin, root)
        stale = {item["pid"] for item in report["stale"]}
        alive = {item["pid"] for item in report["alive"]}

        check("持锁的那个算活的", 1001 in alive and 1001 not in stale, sorted(alive))
        check("页面实例算活的", 1003 in alive and 1003 not in stale, sorted(alive))
        check("没锁没登记的算残留", 1002 in stale and 1002 not in alive, sorted(stale))
        check("别的目录的同名脚本不算自家", 2001 not in stale and 2001 not in alive,
              sorted(stale | alive))
        check("名字像但不带本插件路径 → 也不算",
              2002 not in stale and 2002 not in alive, sorted(stale | alive))
        check("自己不在名单里", os.getpid() not in stale and os.getpid() not in alive, "")

        print("\n[2] 清理只作用于 stale")
        killed_real = []
        original_run = selfclean.subprocess.run
        selfclean.subprocess.run = lambda cmd, **kw: killed_real.append(cmd) or type(
            "R", (), {"returncode": 0})()
        try:
            killed, kept = selfclean.clean_stale(plugin, root)
        finally:
            selfclean.subprocess.run = original_run
        check("只清了 1002", killed == [1002], killed)
        check("活的一个没动", sorted(kept) == [1001, 1003], kept)
        check("命令行是 taskkill（不杀树）",
              all(cmd[0] == "taskkill" and "/F" in cmd for cmd in killed_real), killed_real)
    finally:
        selfclean._processes = original

    print("=" * 70)
    print("PASS %d / FAIL %d" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
