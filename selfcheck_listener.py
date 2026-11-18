# -*- coding: utf-8 -*-
"""P1 判据（对面 01:20 六条里能自动验的部分）。

① 让口协议：request_pause 之后 active=False（监听确实放开）
② 让口区间写进 listen-gaps.jsonl（复盘能看到 listen_gap）
③ release_pause 之后状态回到可用（监听会自己重开）
④ passive 数据在 capture 里留痕（_passive.jsonl）
⑤ 默认关：prefs 里 listen_enabled 默认 False
⑥ 状态文案三态：未监听 / 监听中 / 已暂停
"""
import io
import json
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import capture, listener, uiprefs  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="p1-")
    paths = {"runtime_root": root, "log_root": root}
    try:
        # ⑤ 默认关
        check("⑤ 默认不监听", not listener.enabled(paths), listener.enabled(paths))

        # ⑥ 未监听文案
        check("⑥ 未监听文案", listener.status(root)["line"] == "未监听",
              listener.status(root)["line"])

        # ① 让口协议（没有线程时也应当立刻返回，状态 active=False）
        listener._write_state(root, {"active": True, "since": time.time(),
                                     "scene": "S", "device": "COM9"})
        ok = listener.request_pause(root, timeout=0.5)
        check("① 让口后 active=False", not listener._read_state(root).get("active"),
              listener._read_state(root))
        check("① 让口标记存在", os.path.isfile(os.path.join(root, "state", "listen.pause")))

        # ② 让口区间
        listener.record_gap(root, time.time() - 1.2)
        gaps = os.path.join(root, "state", "listen-gaps.jsonl")
        rows = [json.loads(line) for line in io.open(gaps, encoding="utf-8") if line.strip()]
        check("② 写了 listen_gap", rows and rows[0]["ms"] > 0, rows[:1])

        # ③ 放开后状态可恢复
        listener.release_pause(root)
        check("③ 放开后没有 pause 标记",
              not os.path.isfile(os.path.join(root, "state", "listen.pause")))
        line3 = listener.status(root)["line"]
        check("③ 状态文案跟着变", line3.startswith(("未监听", "监听中")), line3)

        # ④ passive 留痕
        capture.record(paths, "COM9", b"\x01\x02passive", passive=True)
        marker = os.path.join(root, "capture", "_passive.jsonl")
        mrows = [json.loads(line) for line in io.open(marker, encoding="utf-8") if line.strip()]
        check("④ passive 有标记", mrows and mrows[0]["bytes"] == 9, mrows[:1])

        # ⑥ 暂停态文案
        listener.request_pause(root, timeout=0.2)
        check("⑥ 暂停文案", listener.status(root)["line"] == "已暂停（有人在用口）",
              listener.status(root)["line"])
        listener.release_pause(root)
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
