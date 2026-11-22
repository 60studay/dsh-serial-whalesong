# -*- coding: utf-8 -*-
"""N10 后半自检：算子按 type 限定 + detail 门 + 频率/丢帧率。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import calc  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    pwm = {"P1": [(index * 10, 1 if index % 2 == 0 else 0) for index in range(20)]}

    # ① duty 0.5；type=duty 只能 duty/jitter 这类数值算子
    check("① duty=0.5", calc.compute(pwm, "duty", "duty", detail="full")["value"] == 0.5,
          calc.compute(pwm, "duty", "duty", detail="full"))
    allowed = calc.allowed_ops("duty")
    check("① duty 字段允许 duty/jitter", "duty" in allowed and "jitter" in allowed, allowed)
    check("① duty 字段不允许 eq", "eq" not in allowed, allowed)

    # ② 频率与丢帧率
    fast = {"V1": [(index * 10, index) for index in range(20)]}
    slow = {"V1": [(index * 100, index) for index in range(20)]}
    check("② 10ms 间隔 -> 100 Hz", calc.compute(fast, "freq", "speed", detail="full")["value"] == 100.0,
          calc.compute(fast, "freq", "speed", detail="full"))
    check("② 100ms 间隔 -> 10 Hz", calc.compute(slow, "freq", "speed", detail="full")["value"] == 10.0,
          calc.compute(slow, "freq", "speed", detail="full"))
    loss = calc.compute(fast, "frame_loss_rate", "count", detail="full", expected=40)
    check("② 应到 40 实到 20 -> 0.5", loss["value"] == 0.5, loss)

    # ③ 默认（detail=verdict）不出算子结果
    default = calc.compute(pwm, "duty", "duty")
    check("③ 默认不出结果", default.get("skipped") is True, default)

    # ④ 按 type 限定：state 不能 freq、flags 不能 duty
    bad1 = bad2 = None
    try:
        calc.compute(pwm, "freq", "state", detail="full")
    except Exception as exc:
        bad1 = str(exc)
    try:
        calc.compute(pwm, "duty", "flags", detail="full")
    except Exception as exc:
        bad2 = str(exc)
    check("④ state 不许 freq", bool(bad1) and "不支持" in bad1, bad1)
    check("④ flags 不许 duty", bool(bad2) and "不支持" in bad2, bad2)
    check("④ 报错列出可用算子", bool(bad1) and "eq" in bad1 and "changed" in bad1, bad1)

    # ⑤ jitter 走 ops
    jit = calc.compute({"M1": [(index, 10 + (index % 3)) for index in range(9)]},
                       "jitter", "angle", detail="full")["value"]
    check("⑤ jitter 有 σ 与峰峰值", jit["span"] > 0 and jit["sigma"] > 0, jit)

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
