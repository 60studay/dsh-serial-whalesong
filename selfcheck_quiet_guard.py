# -*- coding: utf-8 -*-
"""S2 判据按对面 01:20 的四条重写。

1. CLI --by ai 起 8 秒再停 -> 不叫醒
2. 同上但期间页面有人打了一句话 -> 叫醒
3. 用户自己开的（--by human）-> 无论多短都叫醒
4. 长于 2 分钟的自开值守 -> 仍然叫醒
"""
import io
import json
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import guard, notes  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def run_case(root, *, owner, seconds, reason="stop", talk=False, scene="S2场"):
    """起一段值守、按给定条件收尾，返回落盘后的 state。"""
    started = time.time() - float(seconds)
    data = {"active": True, "started_at": started, "started_by": owner,
            "scene": scene, "until": started + 60}
    if talk:
        notes.append(root, scene, "我说一句", actor="human", target="ai",
                     source="page-user")
    guard._write_file(guard.state_path(root), data)
    guard._mark_finish(data, reason, root)
    guard._write_file(guard.state_path(root), data)
    pad = guard.state_path(root)
    return json.load(io.open(pad, encoding="utf-8"))


def main():
    root = tempfile.mkdtemp(prefix="s2-")
    try:
        # ① AI 自己开 8 秒、手动停、没人说话 -> 不叫醒
        s1 = run_case(root, owner="ai", seconds=8, reason="stop", scene="S2-a")
        check("① 8 秒自开+stop 不叫醒", "pending_wake" not in s1, s1.get("pending_wake"))

        # ② 同上但期间有人说话 -> 叫醒
        s2 = run_case(root, owner="ai", seconds=8, reason="stop", talk=True, scene="S2-b")
        check("② 有人说话要叫醒", bool(s2.get("pending_wake")), s2.get("pending_wake"))

        # ③ 用户自己开 -> 无论多短都叫醒
        s3 = run_case(root, owner="human", seconds=5, reason="stop", scene="S2-c")
        check("③ 人开的要叫醒", bool(s3.get("pending_wake")), s3.get("pending_wake"))

        # ④ 自开但超过 2 分钟 -> 叫醒
        s4 = run_case(root, owner="ai", seconds=150, reason="expired", scene="S2-d")
        check("④ 长的自开值守要叫醒", bool(s4.get("pending_wake")), s4.get("pending_wake"))

        # ⑤ 自开到点、短、没人说话 -> 不叫醒（原来的主场景仍成立）
        s5 = run_case(root, owner="ai", seconds=60, reason="expired", scene="S2-e")
        check("⑤ 短自开+expired 不叫醒", "pending_wake" not in s5, s5.get("pending_wake"))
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
