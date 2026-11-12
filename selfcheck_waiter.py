# -*- coding: utf-8 -*-
"""自检：等待接管（1.90）。

对面 12:55 的三条判据里，能离线验的部分：

1. **抢到就停**：`probe` 第 3 次返回 True → 立刻 ok，不再继续探
2. **超时明确**：一直打不开 → `reason="timeout"`，且耗时 ≈ 上限
3. **最多一个等待者**：同时开两个 → 第二个立刻返回 `reason="busy"`（不开第二条线程）
4. **不杀进程**：源码里不许出现 kill/terminate 之类（这条是纪律，静态查）
"""

import io
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from serial_bridge import waiter  # noqa: E402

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
    print("自检：等待接管（1.90）")
    print("=" * 70)

    print("\n[1] 抢到就停")
    calls = {"n": 0}

    def probe_success_at_3():
        calls["n"] += 1
        return calls["n"] >= 3

    got = waiter.wait_for_port({}, "COM_TEST", timeout_s=5, poll_s=0.1,
                               probe=probe_success_at_3)
    check("ok=True", got.get("ok") is True, got)
    check("只探了 3 次（抢到就停）", calls["n"] == 3, calls["n"])
    check("回报等待毫秒", isinstance(got.get("waited_ms"), int), got)

    print("\n[2] 一直打不开 → 明确超时")
    started = time.time()
    got = waiter.wait_for_port({}, "COM_TEST", timeout_s=1.5, poll_s=0.2,
                               probe=lambda: False)
    spent = time.time() - started
    check("ok=False", got.get("ok") is False, got)
    check("reason=timeout", got.get("reason") == "timeout", got.get("reason"))
    check("耗时接近上限（%.1fs）" % spent, 1.3 <= spent <= 3.0, spent)

    print("\n[3] 最多一个等待者")
    box = {}

    def slow_probe():
        time.sleep(0.05)
        return False

    def first():
        box["first"] = waiter.wait_for_port({}, "COM_TEST", timeout_s=2, poll_s=0.2,
                                            probe=slow_probe)

    thread = threading.Thread(target=first)
    thread.start()
    time.sleep(0.15)
    second = waiter.wait_for_port({}, "COM_TEST", timeout_s=2, poll_s=0.2,
                                  probe=slow_probe)
    thread.join()
    check("第二个立刻被拒", second.get("reason") == "busy", second)
    check("第一个正常超时返回", box.get("first", {}).get("reason") == "timeout", box)

    print("\n[4] 纪律：不许杀进程")
    with io.open(os.path.join(HERE, "serial_bridge", "waiter.py"), encoding="utf-8") as handle:
        source = handle.read()
    for word in ("kill", "terminate", "SIGKILL", "taskkill"):
        check("源码里没有 %s" % word, word not in source.lower(), "出现了 %r" % word)

    print("=" * 70)
    print("PASS %d / FAIL %d" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
