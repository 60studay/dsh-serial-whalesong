# -*- coding: utf-8 -*-
"""【2】判据（对面 02:50）：
  · >=0.90 采信（不问）
  · 0.50~0.90 低置信 + 自动出问包
  · <0.50 直接问
  · 同 sha256 只问一次
  · 每通道每小时 <= 3 次
"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import confidence  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="n2-")
    try:
        # ① 三档划分
        check("① 0.95 -> accept", confidence.band(0.95) == "accept")
        check("① 0.90 -> accept（边界）", confidence.band(0.90) == "accept")
        check("① 0.75 -> low", confidence.band(0.75) == "low")
        check("① 0.50 -> low（边界）", confidence.band(0.50) == "low")
        check("① 0.30 -> ask", confidence.band(0.30) == "ask")

        # ② 高置信不问
        d = confidence.decide({"confidence": 0.95}, root, channel="COM7", data=b"abc")
        check("② 高置信不发问", d["action"] == "accept" and d["ask_now"] is False, d)

        # ③ 0.6~0.8 自动问
        d = confidence.decide({"confidence": 0.72}, root, channel="COM7", data=b"sample-A")
        check("③ 0.72 自动问", d["action"] == "low" and d["ask_now"] is True, d)
        check("③ 低置信写明原因", "低置信" in d["reason"], d["reason"])

        # ④ 记过之后同 sha 不再问
        confidence.mark_asked(root, d, channel="COM7")
        again = confidence.decide({"confidence": 0.72}, root, channel="COM7", data=b"sample-A")
        check("④ 同 sha 只问一次", again["action"] == "skip" and again["ask_now"] is False, again)

        # ⑤ 每通道每小时 <= 3 次
        for index in range(3):
            one = confidence.decide({"confidence": 0.6}, root, channel="COM9",
                                    data=b"sample-%d" % index)
            confidence.mark_asked(root, one, channel="COM9")
        fourth = confidence.decide({"confidence": 0.6}, root, channel="COM9",
                                   data=b"sample-new")
        check("⑤ 每小时上限 3 次", fourth["action"] == "skip", fourth)
        check("⑤ 上限原因写清楚", "上限" in fourth["reason"], fourth["reason"])
        other = confidence.decide({"confidence": 0.6}, root, channel="COM10",
                                  data=b"sample-new")
        check("⑤ 换通道不受影响", other["action"] == "low", other)

        # ⑥ <0.5 直接问（不给"猜"的结论）
        low = confidence.decide({"confidence": 0.2}, root, channel="COM8", data=b"zzz")
        check("⑥ 极低置信直接问", low["action"] == "ask" and low["ask_now"] is True, low)
        check("⑥ 原因写明不猜", "不猜" in low["reason"], low["reason"])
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
