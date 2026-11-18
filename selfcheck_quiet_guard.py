# -*- coding: utf-8 -*-
"""S2 判据（对面 23:55）：空转不叫醒、有人说话照常叫醒。

三种情况：
  ① AI 自己开的值守、到点结束、期间没人说话 -> 不留 pending_wake
  ② AI 自己开的值守、期间有人说 page-user 的话 -> 留 pending_wake
  ③ 人自己开的值守、到点结束（哪怕没人说话）-> 留 pending_wake（人开的要汇报）
"""
import io
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import guard, notes, quiet  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def state(runtime_root):
    import json
    path = guard.state_path(runtime_root)
    return json.load(io.open(path, encoding="utf-8")) if os.path.isfile(path) else {}


def main():
    root = tempfile.mkdtemp(prefix="s2-")
    try:
        # ① 空转：AI 自己开、没人说话
        data = {"active": True, "started_at": time.time() - 60, "started_by": "ai",
                "scene": "S2场", "until": time.time() - 1}
        guard._write_file(guard.state_path(root), data)
        guard._mark_finish(data, "expired", root)
        guard._write_file(guard.state_path(root), data)
        saved = state(root)
        check("① 空转不留唤醒标记", "pending_wake" not in saved, saved.get("pending_wake"))

        # ② 有人说话：留 pending_wake
        data2 = {"active": True, "started_at": time.time() - 60, "started_by": "ai",
                 "scene": "S2场", "until": time.time() - 1}
        notes.append(root, "S2场", "我说一句", actor="human", target="ai", source="page-user")
        guard._write_file(guard.state_path(root), data2)
        guard._mark_finish(data2, "expired", root)
        guard._write_file(guard.state_path(root), data2)
        saved2 = state(root)
        check("② 有人说话要叫醒", bool(saved2.get("pending_wake")), saved2.get("pending_wake"))

        # ③ 人自己开的：即使没人说话也留
        data3 = {"active": True, "started_at": time.time() - 60, "started_by": "human",
                 "scene": "S2场空", "until": time.time() - 1}
        guard._write_file(guard.state_path(root), data3)
        guard._mark_finish(data3, "expired", root)
        guard._write_file(guard.state_path(root), data3)
        saved3 = state(root)
        check("③ 人开的要汇报", bool(saved3.get("pending_wake")), saved3.get("pending_wake"))

        # ④ quiet.had_human_talk 的口径：CLI/脚本的话不算
        notes.append(root, "S2场脚本", "脚本打的", actor="human", target="ai", source="page-script")
        check("④ page-script 不算人说话",
              not quiet.had_human_talk(root, "S2场脚本", 0), "")
        check("④ 查不清时保守返回 True", quiet.had_human_talk("", "不存在的场景", 0) in (True,), "")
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
