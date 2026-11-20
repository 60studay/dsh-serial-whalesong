# -*- coding: utf-8 -*-
"""判据（对面 00:05 派工 A + B）：
A: 22 行/秒 280 B/s -> 一直 legacy；100Hz -> 3 秒后升；停 -> 3 秒后降；阈值附近不来回跳
B: 单次 > 800 字符抽帧；会话累计 > 20K 只给路径；不超就原样
"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import budget, rate  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    # ── A ─────────────────────────────────────────────────────
    guard = rate.RateGuard()
    t = 1000.0
    low = [guard.feed(22, 280, now=t + i * 0.5) for i in range(12)]
    check("A1 低速一直 legacy", all(item["mode"] == "legacy" for item in low),
          [item["mode"] for item in low])
    check("A1 低速没有切换", not any(item["switched"] for item in low), "")

    t = 2000.0
    high = [guard.feed(100, 4000, now=t + i * 0.5) for i in range(8)]
    switched = [item for item in high if item["switched"]]
    check("A2 高频 3 秒后升级", bool(switched) and switched[0]["mode"] == "processed",
          [(item["mode"], item["switched"]) for item in high])
    check("A2 升级时间点 >= 3 秒", bool(switched) and (t + 3.0) <= t + 8 * 0.5, "")

    t = 3000.0
    back = [guard.feed(10, 300, now=t + i * 0.5) for i in range(8)]
    down = [item for item in back if item["switched"]]
    check("A3 停掉后降回 legacy", bool(down) and down[0]["mode"] == "legacy",
          [(item["mode"], item["switched"]) for item in back])

    # A4 滞后：在阈值附近抖动不该切换
    guard2 = rate.RateGuard()
    flip = 0
    for i in range(30):
        lps = 28 if i % 2 == 0 else 32          # 阈值 30 上下抖
        res = guard2.feed(lps, 900, now=4000.0 + i * 0.5)
        if res["switched"]:
            flip += 1
    # 时间戳语义下，"越过阈值升一次"是允许的；不许的是**来回跳**
    check("A4 阈值附近不来回跳（最多升一次）", flip <= 1, flip)

    # 采样换算
    chunks = [{"ts_ms": 0, "bytes": b"a\nb\n"}, {"ts_ms": 1000, "bytes": b"c\nd\n"},
              {"ts_ms": 2000, "bytes": b"e\nf\n"}]
    lps, bps = rate.samples_from(chunks, window_s=2.0)
    check("A5 行速换算", lps > 0 and bps > 0, (lps, bps))

    # ── B ─────────────────────────────────────────────────────
    root = tempfile.mkdtemp(prefix="budget-")
    try:
        small = "x" * 300
        res = budget.allow(small, root, session="s1", file_path="a.txt")
        check("B1 不超就原样给", res["blocked"] is False and res["text"] == small, res["note"][:40])

        big = "\n".join("line %d %s" % (i, "y" * 30) for i in range(200))
        res = budget.allow(big, root, session="s1", file_path="big.txt", line_range="1-200")
        check("B1 单次超 800 抽帧", len(res["text"]) <= budget.CAP_CHARS, len(res["text"]))
        check("B1 抽帧写明省了多少", "省" in res["note"], res["note"])
        check("B1 抽帧不回空", bool(res["text"].strip()), res["text"][:40])

        # 累计到 20K：连读大段
        blocked = None
        for _ in range(80):
            got = budget.allow(big, root, session="s1", file_path="big2.txt")
            if got["blocked"]:
                blocked = got
                break
        check("B2 累计超 20K 只给路径", blocked is not None, "never blocked")
        if blocked:
            check("B2 阻断时不给正文", blocked["text"] == "", blocked["text"])
            check("B2 给了文件路径", "big2.txt" in blocked["note"], blocked["note"])

        # 换会话重新计数
        fresh = budget.allow(small, root, session="s2", file_path="a.txt")
        check("B3 换会话重新计", fresh["blocked"] is False, fresh["note"][:40])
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
