# -*- coding: utf-8 -*-
"""13:15 第 2 条判据：serial_raw 抽帧（auto 规则 + 必取项 + 文案）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import raw_view as cli_misc  # noqa: E402  (抽帧/摊行都在 raw_view)

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


def frames(n, text=None):
    return [{"bytes": (text or ("$P,%d,0,-1" % i)).encode(), "ts": 1000 * i}
            for i in range(n)]


def main():
    # ① auto 规则
    check("① <20 全给", cli_misc.want_frames(12) == 12, cli_misc.want_frames(12))
    check("① 20~200 抽 20", cli_misc.want_frames(200) == 20, cli_misc.want_frames(200))
    check("① >200 抽 30", cli_misc.want_frames(500) == 30, cli_misc.want_frames(500))
    check("① 显式数字生效", cli_misc.want_frames(500, "7") == 7)

    # ② 抽帧必含首尾
    rows = frames(500)
    indexes, reasons = cli_misc.pick_frames(rows, 30)
    check("② 取 <=30 帧", len(indexes) <= 30, len(indexes))
    check("② 含首帧", 0 in indexes)
    check("② 含末帧", len(rows) - 1 in indexes)

    # ③ 错误词必取
    rows = frames(100)
    rows[57]["bytes"] = b"ERR TIMEOUT"
    indexes, _ = cli_misc.pick_frames(rows, 20)
    check("③ 错误帧被取到", 57 in indexes, sorted(indexes))
    check("③ 取 <=20 帧", len(indexes) <= 20, len(indexes))

    # ④ 长度突变必取
    rows = frames(100)
    rows[33]["bytes"] = b"X" * 200
    indexes, reasons = cli_misc.pick_frames(rows, 20)
    check("④ 长度突变帧被取到", 33 in indexes)
    check("④ 写明原因", "length_change" in reasons or "even" in reasons, reasons)

    # ⑤ gap 前后必取（间隔 >1.5s）
    rows = frames(50)
    for i in range(25, 50):
        rows[i]["ts"] += 8000
    indexes, reasons = cli_misc.pick_frames(rows, 20)
    check("⑤ gap 前被取", 24 in indexes, sorted(indexes)[:8])
    check("⑤ gap 后被取", 25 in indexes)
    check("⑤ 原因里有 gaps", "gaps" in reasons, reasons)

    # ⑥ 帧数少时不抽（命令行不打印"抽帧"）
    check("⑥ 少量帧 want=全部", cli_misc.want_frames(4) == 4)

    # ⑧ 按**行**抽（15:35 修正：不能按读批次）
    chunks = [{"bytes": "\n".join("L%d" % i for i in range(30)).encode(), "ts": 1000},
              {"bytes": "\n".join("L%d" % i for i in range(30, 60)).encode(), "ts": 3000}]
    rows = cli_misc.lines_of(chunks)
    check("⑧ 批次摊成行", len(rows) == 60, len(rows))
    check("⑧ 行带批次时间戳", rows[0]["ts"] == 1000 and rows[-1]["ts"] == 3000)
    idx, _ = cli_misc.pick_frames(rows, 20)
    check("⑧ 60 行取 <=20 行", len(idx) <= 20, len(idx))
    check("⑧ 含首尾行", 0 in idx and 59 in idx)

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
