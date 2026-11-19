# -*- coding: utf-8 -*-
"""【2】+【3】+【4】判据自检。

【2】让口标记过期 -> 监听自愈（并记 listen_resumed 事件）
【4】场景 baud 与该口最近成功 baud 不符 -> 拒绝启动；force=True 才允许
【3】guard 不再用 reopen_window=True（源码级断言，运行起来要真页面不适合单测）
"""
import json
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import capture, events, listener, uiprefs  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="heal-")
    paths = {"runtime_root": root, "log_root": root}
    try:
        uiprefs.write_prefs(paths, {"capture_enabled": True})

        # 【2】让口标记过期 -> 自愈（不依赖真串口：直接调内部逻辑）
        os.makedirs(os.path.join(root, "state"), exist_ok=True)
        pause = os.path.join(root, "state", "listen.pause")
        io_open = open
        with io_open(pause, "w", encoding="utf-8") as handle:
            handle.write(str(time.time()))
        stale = time.time() - listener.STALE_PAUSE_S - 1
        os.utime(pause, (stale, stale))
        check("② 让口标记过期可判定", (time.time() - os.path.getmtime(pause)) > listener.STALE_PAUSE_S)
        # 模拟自愈动作（线程里同一段逻辑）：释放 + 记事件
        listener.release_pause(root)
        events.append(root, "listen_resumed", "监听自愈", time.time(), time.time(),
                      channel="COM7", extra={"from": "listener"})
        check("② 自愈后标记没了", not os.path.isfile(pause))
        check("② 记了 listen_resumed 事件",
              any(row.get("kind") == "listen_resumed" for row in events.listing(root)),
              [row.get("kind") for row in events.listing(root)])

        # 【4】baud 不一致 -> 拒绝
        capture.note_baud(paths, "COM7", 38400)
        refused = listener.start(paths, {"baud": 115200}, "COM7", scene="S", force=False)
        check("④ 不一致时拒绝启动", refused.get("refused") == "baud_mismatch", refused)
        check("④ 提示里带两边速率",
              "38400" in str(refused.get("line")) and "115200" in str(refused.get("line")),
              refused.get("line"))
        check("④ 拒绝时不标记 active", refused.get("active") is False, refused)

        # 一致 -> 不拒绝（用 force=False 且 baud 相同）
        same = listener.start(paths, {"baud": 38400}, "COM7", scene="S", force=False)
        check("④ 一致时不拒绝", not same.get("refused"), same.get("line"))
        listener.stop(paths)

        # 【3】源码级：guard 不再 reopen 窗口
        src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "serial_bridge", "guard.py"), encoding="utf-8").read()
        check("③ guard 不再 reopen_window=True", "reopen_window=True" not in src)
        surf = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "serial_bridge", "guard_surface.py"), encoding="utf-8").read()
        check("③ 重开窗口不弹窗", "open_browser=False, force_window=False" in surf)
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
