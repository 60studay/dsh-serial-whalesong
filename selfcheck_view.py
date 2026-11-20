# -*- coding: utf-8 -*-
"""新压缩层判据（对面 12:20 的 1~3、5）：dedup 间隔均匀才合并 / 抽样 / 便签。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import view  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    # ① 静置：同一行等间隔 100ms ×120 -> 一行 ×N，写清间隔与"已验证全等"
    rows = [(1000 + i * 100, "$P,331,30,86") for i in range(120)]
    blocks = view.dedup(rows)
    repeats = [b for b in blocks if b["kind"] == "repeat"]
    check("① 合并成一块", len(repeats) == 1, [(b["kind"], b.get("count")) for b in blocks][:3])
    if repeats:
        one = repeats[0]
        check("① 计数 120", one["count"] == 120, one["count"])
        check("① 间隔 100ms", one["interval_ms"] == 100, one["interval_ms"])
        check("① 标了已验证全等", "120 帧全等" in (one.get("verified") or ""), one.get("verified"))
    text = view.sample(rows)["text"]
    check("① 输出里有 ×120", "×120" in text, text[:120])
    check("① 输出写清间隔", "100ms" in text, text[:120])

    # ② 100/340 交替的相同值 -> 不许合并
    mixed = []
    stamp = 1000
    for i in range(8):
        mixed.append((stamp, "$S,0"))
        stamp += 100 if i % 2 == 0 else 340
    got = view.dedup(mixed)
    check("② 间隔不匀不合并", all(b["kind"] == "raw" for b in got),
          [(b["kind"], b.get("count")) for b in got][:4])

    # ③ 3 帧不同值 -> 不许合并
    three = [(1000, "$P,1"), (1100, "$P,2"), (1200, "$P,3")]
    check("③ 不同值不合并", all(b["kind"] == "raw" for b in view.dedup(three)), "")

    # ④ 抖动必须可见：$M 在 120 帧里前后值不同 -> 变化点被保留
    jitter = []
    for i in range(120):
        jitter.append((1000 + i * 100, "$M,16,0,%d" % (-1424 + (i % 37))))
    sampled = view.sample(jitter)
    check("④ 抖动样本里有原始行", "【原始】" in sampled["text"], sampled["text"][:120])
    check("④ 有 omitted_spans", isinstance(sampled["omitted_spans"], list),
          sampled["omitted_spans"][:1])

    # ⑤ 长窗口 -> 文本 <= 800 字符
    long_rows = []
    for i in range(3000):
        long_rows.append((1000 + i * 100, "$P,%d" % (i % 5)))
    out = view.sample(long_rows, max_chars=800)
    check("⑤ 抽帧后 <=800", len(out["text"]) <= 800, len(out["text"]))
    check("⑤ 便签 <=120", len(view.sticky(view.dedup(long_rows), {"rows": 3000})) <= 120, "")

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
