# -*- coding: utf-8 -*-
"""新增 selfcheck_scenecheck：G1 三条兜底 + M1 低成功率 + G2 提醒 + 无场景第一条。"""
import io
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import scenecheck  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="sc-")
    scene = os.path.join(root, "prots", "zz")
    os.makedirs(scene, exist_ok=True)
    paths = {"protocol_root": os.path.join(root, "prots"),
             "protocol_roots": os.path.join(root, "prots"),
             "runtime_root": os.path.join(root, "rt")}
    try:
        # ① 没建场景
        empty = scenecheck.check(paths, "nope")
        check("① 无场景第一条", empty["issues"][0]["id"] == "no-scene", empty["issues"][:1])

        # ② G1：config 被整体重写（缺 com / ack_pattern / extra_polls）
        with io.open(os.path.join(scene, "config.json"), "w", encoding="utf-8") as handle:
            json.dump({}, handle)
        with io.open(os.path.join(scene, "protocol.md"), "w", encoding="utf-8") as handle:
            handle.write("E1 raw=… total=… spd=…\nOK RUNNING\n四路计数\n")
        got = scenecheck.check(paths, "zz")
        ids = {item["id"] for item in got["issues"]}
        check("② 缺端口要报", "no-port" in ids, sorted(ids))
        check("② 缺 ack_pattern 要报且带建议", "no-ack" in ids and any(
            item.get("suggest", {}).get("ack_pattern") for item in got["issues"]), sorted(ids))
        check("② 缺 extra_polls 要报", "no-polls" in ids, sorted(ids))
        check("② 提醒不许整体重写 config", "整体重写" in got["text"], got["text"][-60:])

        # ③ M1：低成功率
        with io.open(os.path.join(scene, "config.json"), "w", encoding="utf-8") as handle:
            json.dump({"com": "COM1", "ack_pattern": "^(OK|ERR)",
                       "extra_polls": [{"command": "E", "parse": {"pattern": "x", "fields": ["a"]}}]},
                      handle)
        state_dir = os.path.join(paths["runtime_root"], "state")
        os.makedirs(state_dir, exist_ok=True)
        with io.open(os.path.join(state_dir, "polls.json"), "w", encoding="utf-8") as handle:
            json.dump({"ok_count": 1, "fail_count": 99, "rate_1h": 0.01, "samples_1h": 100}, handle)
        got2 = scenecheck.check(paths, "zz")
        check("③ 补采成功率低要报", any(item["id"] == "polls-rate" for item in got2["issues"]),
              [item["id"] for item in got2["issues"]])
        # ④ N4：协议里没有 F0/F1 与错误回包表
        with io.open(os.path.join(scene, "protocol.md"), "w", encoding="utf-8") as handle:
            handle.write("E1 raw=… total=… spd=…\n四路计数\n")
        got3 = scenecheck.check(paths, "zz")
        ids3 = {item["id"] for item in got3["issues"]}
        check("④ N4 缺 F0/F1 要报", "no-cmd-switch" in ids3, sorted(ids3))
        check("④ N4 缺错误回包表要报", "no-cmd-error" in ids3, sorted(ids3))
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
