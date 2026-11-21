# -*- coding: utf-8 -*-
"""W2b 判据：state 调 rate 报错列算子；flags 显示 0b…；angle/voltage/count 单位。"""
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import typerender  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    # ① state 调 rate() -> 报错并列出可用算子
    bad = None
    try:
        typerender.apply_op("state", "rate", ["1", "1"])
    except Exception as exc:
        bad = str(exc)
    check("① state 不支持 rate", bool(bad) and "不支持" in bad, bad)
    check("① 报错列出可用算子", bool(bad) and "eq" in bad and "changed" in bad, bad)

    # ① 数值型允许 rate
    check("① 数值型可用 rate", typerender.apply_op("speed", "rate", ["0", "10", "20"]) == 10.0,
          typerender.apply_op("speed", "rate", ["0", "10", "20"]))

    # ② flags 取第 n 位 + 显示
    check("② flags 置位列表", typerender.apply_op("flags", "bit", ["5"]) == [0, 2],
          typerender.apply_op("flags", "bit", ["5"]))
    check("② flags 显示 0b0101", typerender.render("flags", 5) == "0b0101（bit0、bit2 置位）",
          typerender.render("flags", 5))

    # ③ 各单位
    check("③ angle 带 °", typerender.render("angle", 12.34) == "12.3°",
          typerender.render("angle", 12.34))
    check("③ voltage 带 V", typerender.render("voltage", 3.3) == "3.3V",
          typerender.render("voltage", 3.3))
    check("③ count 不带单位", typerender.render("count", 120) == "120",
          typerender.render("count", 120))
    check("③ 自定义 unit 优先", typerender.render("voltage", 3.3, unit="mV") == "3.3mV",
          typerender.render("voltage", 3.3, unit="mV"))

    # ④ 单一入口：describe 里每个类型都有算子与单位
    table = typerender.describe()
    check("④ describe 覆盖全部类型", len(table) >= 20, len(table))
    check("④ state 的算子只有三项",
          table["state"]["operators"] == ["last", "eq", "changed"], table["state"]["operators"])

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
