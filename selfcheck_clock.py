# -*- coding: utf-8 -*-
"""F1 判据：掐表的统计口径（纯函数）+ 真机分布。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import clock  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    # ① 空样本不炸
    empty = clock.summarize([])
    check("① 空样本 count=0", empty["count"] == 0, empty)

    # ② 单样本：min=median=max=p95，jitter=0
    one = clock.summarize([120])
    check("② 单样本全等", one["min"] == one["median"] == one["p95"] == one["max"] == 120.0, one)
    check("② 单样本 jitter=0", one["jitter"] == 0.0, one)

    # ③ 偶数个：中位数取中间两个的均值
    even = clock.summarize([100, 200])
    check("③ 偶数中位数", even["median"] == 150.0, even)

    # ④ 奇数个：取正中间
    odd = clock.summarize([10, 20, 30])
    check("④ 奇数中位数", odd["median"] == 20.0, odd)

    # ⑤ p95 用最近秩（5 个样本时取最大值）
    five = clock.summarize([10, 20, 30, 40, 50])
    check("⑤ p95 = max（小样本）", five["p95"] == 50.0, five)
    check("⑤ jitter = max-min", five["jitter"] == 40.0, five)

    # ⑥ 乱序输入照样排好
    mixed = clock.summarize([50, 10, 30])
    check("⑥ 乱序正确", mixed["min"] == 10.0 and mixed["max"] == 50.0, mixed)

    # ⑦ 忽略 None（失败样本不该混进分布）
    with_none = clock.summarize([None, 100, None, 300])
    check("⑦ None 被忽略", with_none["count"] == 2 and with_none["min"] == 100.0, with_none)

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
