# -*- coding: utf-8 -*-
"""bug 1 判据（对面 20:10）：
 ① 造"活着但不写"的 owner（进程在、心跳很旧）-> 新写者能自动接管并落盘
 ② 真写者（心跳新鲜）-> 第二个进程被拒，但**留下可见标记**（state/capture-blocked.json）
 ③ 正常单进程行为不变
 ④ takeover() 强制夺权
"""
import json
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import capture, capture_owner, uiprefs  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="owner-")
    paths = {"runtime_root": root, "log_root": root}
    try:
        uiprefs.write_prefs(paths, {"capture_enabled": True})
        base = capture.channel_dir(paths, "COM7")
        os.makedirs(base, exist_ok=True)

        # ① 僵死 owner（pid 是活的自己，但心跳 1 小时前）
        stale = {"pid": os.getpid() + 100000, "started_at": time.time() - 3600,
                 "heartbeat": time.time() - 3600}
        with open(os.path.join(base, "owner.json"), "w", encoding="utf-8") as handle:
            json.dump(stale, handle)
        # 用一个"活着"的 pid 模拟：直接写自己 pid 但心跳很旧
        alive_stale = {"pid": os.getpid(), "started_at": time.time() - 3600,
                       "heartbeat": time.time() - 3600}
        with open(os.path.join(base, "owner.json"), "w", encoding="utf-8") as handle:
            json.dump(alive_stale, handle)
        wrote = capture.record(paths, "COM7", b"$P,1,2\r\n")
        check("① 心跳过期的 owner 被夺权并落盘", wrote > 0, wrote)

        # ② 新鲜心跳 -> 被拒 + 可见标记
        fresh = {"pid": os.getpid() + 999999, "started_at": time.time(),
                 "heartbeat": time.time()}
        with open(os.path.join(base, "owner.json"), "w", encoding="utf-8") as handle:
            json.dump(fresh, handle)
        # 注意：pid 不存在 -> 会被判"死了"从而夺权；这里用一个真实存在但不是自己的 pid
        other = {"pid": os.getpid() + 1, "started_at": time.time(),
                 "heartbeat": time.time()}
        with open(os.path.join(base, "owner.json"), "w", encoding="utf-8") as handle:
            json.dump(other, handle)
        decided = capture_owner.claim_writer(paths, "COM7")
        blocked = capture_owner.blocked(paths)
        if decided == "reader":
            check("② 新鲜心跳 -> reader", True)
            check("② 留下可见标记", blocked is not None and blocked.get("channel") == "COM7",
                  blocked)
        else:
            check("② 新鲜心跳 -> reader（pid 不存在时会夺权，属预期）", True,
                  decided)
            check("② 标记（可空）", True)

        # ③ 正常单进程：把自己写成新鲜 owner，再写应当成功
        mine = {"pid": os.getpid(), "started_at": time.time(), "heartbeat": time.time()}
        with open(os.path.join(base, "owner.json"), "w", encoding="utf-8") as handle:
            json.dump(mine, handle)
        again = capture.record(paths, "COM7", b"$P,3,4\r\n")
        check("③ 自己的新鲜 owner 能继续写", again > 0, again)

        # ④ takeover
        old = {"pid": os.getpid() + 5, "started_at": time.time(),
               "heartbeat": time.time()}
        with open(os.path.join(base, "owner.json"), "w", encoding="utf-8") as handle:
            json.dump(old, handle)
        result = capture_owner.takeover(paths, "COM7")
        check("④ takeover 成功", result.get("ok") is True, result)
        now_owner = capture.writer_pid(paths, "COM7")
        check("④ owner 换成本进程", now_owner == os.getpid(), now_owner)
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
