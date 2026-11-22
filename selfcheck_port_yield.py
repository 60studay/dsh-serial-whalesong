# -*- coding: utf-8 -*-
"""port_yield 自检：guard 期间有 send.busy 标记，且会向 listener 发/撤让口请求（N7）。"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import listener, port_yield  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="py-")
    paths = {"runtime_root": root}
    calls = {"pause": 0, "release": 0}
    real_request, real_release = listener.request_pause, listener.release_pause
    listener.request_pause = lambda runtime_root, timeout=2.0: (calls.__setitem__("pause", calls["pause"] + 1), True)[1]
    listener.release_pause = lambda runtime_root: calls.__setitem__("release", calls["release"] + 1)
    try:
        marker = os.path.join(root, "state", "send.busy")
        with port_yield.guard(paths, wait_s=0.05):
            check("① guard 期间 send.busy 存在", os.path.isfile(marker), root)
        check("② 退出后 send.busy 删除", not os.path.isfile(marker), "")
        check("③ 发过让口请求", calls["pause"] == 1, calls)
        check("④ 退出时撤销让口", calls["release"] == 1, calls)
    finally:
        listener.request_pause, listener.release_pause = real_request, real_release
        shutil.rmtree(root, ignore_errors=True)

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
