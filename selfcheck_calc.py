# -*- coding: utf-8 -*-
"""W9：多通道分开 + 混合显式 + 对齐窗口 + 缺样本不填 0；以及 state 枚举标签。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import calc, typerender  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    three = {"V1": [(0, 1), (100, 2), (200, 3)],
             "V2": [(0, 10), (100, 20), (200, 30)],
             "V3": [(0, 100), (100, 200), (200, 300)]}

    # ① 逐通道：3 份，各带 channel
    got = calc.stats(three)
    check("① stats 逐通道 3 份", len(got) == 3, len(got))
    check("① 每条带 channel", all("channel" in row for row in got), "")

    # ② 指定通道
    one = calc.calc(three, "V2.spd")
    check("② calc 只算 V2", one["channel"] == "V2" and one["mean"] == 20.0, one)

    # ③ mix sum
    mixed = calc.aggregate(three, {"op": "sum", "channels": ["V1", "V2"]})
    check("③ 混合标签正确", mixed["label"] == "混合(V1+V2)", mixed["label"])
    check("③ 混合标签正确", mixed["label"] == "混合(V1+V2)", mixed["label"])

    # ④ diff 给 3 个通道要报错
    bad = None
    try:
        calc.aggregate(three, {"op": "diff", "channels": ["V1", "V2", "V3"]})
    except Exception as exc:
        bad = str(exc)
    check("④ diff 只接受两个", bool(bad) and "只接受两个" in bad, bad)

    # ⑤ 不同采样率：V1 每 100ms、V2 每 300ms -> 只在对齐窗口内混合
    skew = {"V1": [(0, 1), (100, 2), (200, 3), (300, 4)],
            "V2": [(0, 10), (300, 40)]}
    try:
        calc.aggregate(skew, {"op": "sum", "channels": ["V1", "V2"]})
        check("⑤ 采样率不同要拒绝或对齐", False, "居然通过了")
    except Exception as exc:
        check("⑤ 采样率不同被拒并说明", "缺样本" in str(exc), str(exc)[:60])

    # ⑥ 缺样本不填 0
    gap = {"V1": [(0, 1), (100, 2)], "V2": [(0, 10)]}
    text = ""
    try:
        calc.aggregate(gap, {"op": "sum", "channels": ["V1", "V2"]})
    except Exception as exc:
        text = str(exc)
    check("⑥ 缺样本拒绝并说不填 0", bool(text) and "不填 0" in text, text[:60])

    # ⑦ 换一套数据（T3.temp 三通道 / C1.cnt 单通道）不用改代码
    other = {"T3": [(0, 20.0), (100, 21.0)], "C1": [(0, 5), (100, 5)]}
    check("⑦ 另一套数据也能跑", len(calc.stats(other)) == 2, calc.stats(other))
    single = calc.calc(other, "C1.cnt")
    check("⑦ 单通道也能算", single["channel"] == "C1" and single["last"] == 5, single)

    # ⑧ state 标签（对面 06:35 的小缺口）
    check("⑧ 没配 labels 显示未配标签", typerender.render("state", 1) == "1（未配标签）",
          typerender.render("state", 1))
    check("⑧ 配了 labels 显示 RUNNING",
          typerender.render("state", 1, labels={"0": "IDLE", "1": "RUNNING"}) == "RUNNING", "")

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
