# -*- coding: utf-8 -*-
"""丢帧判据（P5 补）的单元校验：R1 能抓、tick 大跳不误报、高频抖动不误报。

真机已验过（13:11 / 13:13 段「帧丢失 4」，R1 每 10 帧丢 1、41 帧 ≈ 4 次）。
这里把四条边界钉住，防止以后调阈值又调回"误报/抓不到"。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import segments  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    # ① R1 形态：tick 步长 7，偶尔 14（丢 1 帧）
    tick = [100]
    for index in range(40):
        tick.append(tick[-1] + (14 if index % 10 == 9 else 7))
    check("① R1 丢帧能抓到", segments._seq_missed(tick) == 4, segments._seq_missed(tick))

    # ② 正常 tick（全 7）：不报
    flat = [100 + 7 * i for i in range(40)]
    check("② 正常 tick 不误报", segments._seq_missed(flat) == 0, segments._seq_missed(flat))

    # ③ tick 大跳（换了段/重启）：不报
    jumps = [100, 107, 114, 9999, 10006, 10013, 10020]
    check("③ 大跳不误报", segments._seq_missed(jumps) == 0, segments._seq_missed(jumps))

    # ④ 高频抖动（步长 1~2）：不报
    noisy = [1, 2, 1, 2, 3, 1, 2, 1, 2, 1, 2, 1]
    check("④ 高频抖动不误报", segments._seq_missed(noisy) == 0, segments._seq_missed(noisy))

    # ⑤ 丢太多（>30%）= 换段/重启，不是丢帧
    mostly = [10]
    for _ in range(30):
        mostly.append(mostly[-1] + 21)     # 每帧都跳 3 倍 -> 全算丢
    check("⑤ 丢太多不当丢帧", segments._seq_missed(mostly) == 0, segments._seq_missed(mostly))

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
