# -*- coding: utf-8 -*-
"""任务 8 判据：分层显示/关键信息必在/低带宽也不许 passthrough/分段与断流。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import compress  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


def series(n=60, start=0, step=100, fn=None):
    fn = fn or (lambda i: 329 - i * 3)
    return [(start + i * step, fn(i)) for i in range(n)]


def main():
    # ① 车底盘 6 秒：60 帧、每帧 ~24 字节 -> 文本 <=600 且含 min/max/Δ/spark
    car = series(60, 0, 100, lambda i: 329 - i * 3)
    got = compress.compress(car, span_ms=6000, byte_rate=1440, label="P")
    text = got["text"]
    check("① 文本 <=600 字符", len(text) <= 600, len(text))
    check("① 含 min/max", "min" in text and "max" in text, text)
    check("① 含 Δ", "Δ" in text, text)
    check("① 含火花线", any(ch in text for ch in compress.SPARK), text)
    check("① 含时间跨度", "6.0s" in text, text)

    # ② 低带宽（500 B/s × 6 秒 = 3000 字节）也必须是 compressed，不许 passthrough
    low = series(60, 0, 100, lambda i: i * 0.5)
    got_low = compress.compress(low, span_ms=6000, byte_rate=500, label="P")
    check("② 低带宽仍压缩", got_low["mode"] == "compressed", got_low["mode"])
    check("② 低带宽输出远小于原始 3000B", len(got_low["text"]) < 600, len(got_low["text"]))

    # ③ 形态标签：升/降/平/抖
    check("③ 上升标升", compress.shape_label([1, 2, 3, 4]) == "升")
    check("③ 下降标降", compress.shape_label([4, 3, 2, 1]) == "降")
    check("③ 恒定标平", compress.shape_label([5, 5, 5]) == "平")
    check("③ 来回抖标抖", compress.shape_label([1, 9, 1, 9, 1]) in ("抖", "跳"),
          compress.shape_label([1, 9, 1, 9, 1]))

    # ④ 断流：中间空 5 秒 -> 切成两段，且文本里说出断流
    gap = series(20, 0, 100) + series(20, 6000, 100)
    got_gap = compress.compress(gap, span_ms=8000, label="P")
    check("④ 断流切成两段", got_gap["spans"]["segments"] == 2, got_gap["spans"])
    check("④ 文本里有断流", "断流" in got_gap["text"], got_gap["text"])

    # ⑤ 段太多：只展示变化最大的 3 段，其余进 omitted 且报数
    many = []
    for s in range(6):
        many += series(10, s * 5000, 100, lambda i, s=s: i * (s + 1))
    got_many = compress.compress(many, span_ms=30000, label="P")
    check("⑤ 只展示 3 段", len(got_many["segments"]) == 3, len(got_many["segments"]))
    check("⑤ omitted 报省略段数", got_many["omitted"].get("segments", 0) >= 3,
          got_many["omitted"])
    check("⑤ 仍 <=600", len(got_many["text"]) <= 600, len(got_many["text"]))

    # ⑥ 空数据不炸
    empty = compress.compress([], span_ms=0, label="P")
    check("⑥ 空数据不抛异常", isinstance(empty["text"], str), empty)
    check("⑥ 空数据说 0 段", "0段" in empty["text"], empty["text"])

    # ⑦ 火花线长度受控（不随点数线性增长）
    spark = compress.sparkline(list(range(1000)), width=20)
    check("⑦ 火花线 <=20 字符", len(spark) <= 20, len(spark))

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("\n没通过：")
        for item in FAIL:
            print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
