# -*- coding: utf-8 -*-
"""W1/W2 判据：4 路与 6 路同一份代码都能解析；type 写词表外要报错并列出可选值。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import frames  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    # ① 4 路：$D,0,0,0,0,0,0,0,0,0,0,0
    four = {"shape": "numbers", "type": "raw",
            "match": {"tag_re": r"^\$([A-Za-z][A-Za-z0-9]?)(\d+),", "ch_group": 2},
            "fields": [{"index": 1, "name": "a"}]}
    lines4 = ["$D0,0,0,0,0,0,0,0,0,0,0,0", "$D1,1,2,3,4,5,6,7,8,9,10,11"]
    got4 = frames.parse_stream(lines4, four)
    check("① 4 路能解析", "D" in got4 and len(got4["D"]) == 2, list(got4.keys()))
    check("① 4 路通道号取到", [r["ch"] for r in got4.get("D", [])] == ["0", "1"],
          [r["ch"] for r in got4.get("D", [])])
    check("① 4 路值切出来 12 个", len(got4["D"][0]["values"]) >= 11,
          len(got4["D"][0]["values"]))

    # ② 6 路：V1=…V6=…
    six = {"shape": "keyvalue", "type": "raw",
           "match": {"tag_re": r"^V(\d)=", "ch_group": 1, "tag": "V"},
           "fields": [{"index": 1, "name": "v"}]}
    lines6 = ["V1=1200", "V2=1180", "V3=0", "V4=-5", "V5=7", "V6=9"]
    got6 = frames.parse_stream(lines6, six)
    check("② 6 路能解析", "V" in got6 and len(got6["V"]) == 6, list(got6.keys()))
    check("② 6 路通道号 1..6", [r["ch"] for r in got6["V"]] == list("123456"),
          [r["ch"] for r in got6["V"]])
    check("② 6 路值正确", got6["V"][0]["values"] == ["1200"], got6["V"][0]["values"])

    # ③ 同一份代码：两个规格走同一个函数（只换配置）
    check("③ 同一函数两种形态", callable(frames.parse_stream) and len(got4) and len(got6), "")

    # ④ 语义词表：type 写词表外报错并列出可选值
    bad = None
    try:
        frames.validate({"type": "velocity"})
    except Exception as exc:
        bad = str(exc)
    check("④ 语义词表外报错", bool(bad) and "velocity" in bad, bad)
    check("④ 报错列出可选值", bool(bad) and "speed_rpm" in bad, bad)

    # ④b type:"numbers"（行形态）不该被当成语义类型
    bad2 = None
    try:
        frames.validate({"type": "numbers"})
    except Exception as exc:
        bad2 = str(exc)
    check("④b 行形态当 type 会报错", bool(bad2) and "numbers" in bad2, bad2)

    # ④c shape 写错要报错
    bad3 = None
    try:
        frames.validate({"shape": "csv"})
    except Exception as exc:
        bad3 = str(exc)
    check("④c shape 词表外报错", bool(bad3) and "csv" in bad3, bad3)

    # ④d 字段级 type 也要校验
    bad4 = None
    try:
        frames.validate({"fields": [{"index": 2, "name": "spd", "type": "velocity"}]})
    except Exception as exc:
        bad4 = str(exc)
    check("④d 字段 type 词表外报错", bool(bad4) and "spd" in bad4, bad4)

    # ④e type:"speed" 通过，且能带 unit/scale
    good = frames.validate({"type": "speed",
                            "fields": [{"index": 2, "name": "spd", "type": "speed",
                                        "unit": "mm/s", "scale": 0.001}]})
    check("④e type=speed 通过", good["type"] == "speed", good.get("type"))
    check("④e 字段保留 unit/scale",
          good["fields"][0].get("unit") == "mm/s" and good["fields"][0].get("scale") == 0.001,
          good["fields"][0])

    # ⑤ ch_group 越界要报错
    bad2 = None
    try:
        frames.validate({"match": {"tag_re": r"^V(\d)=", "ch_group": 3}})
    except Exception as exc:
        bad2 = str(exc)
    check("⑤ ch_group 越界报错", bool(bad2) and "超出" in bad2, bad2)

    # ⑥ 合法规格能通过校验
    ok = frames.validate(six)
    check("⑥ 合法规格通过", ok["shape"] == "keyvalue" and ok["ch_group"] == 1,
          (ok.get("shape"), ok.get("type")))

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
