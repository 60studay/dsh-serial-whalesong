# -*- coding: utf-8 -*-
"""U1/U2/U3：遥测不叫醒、中断立刻叫醒、同类 60 秒一次、一小时 6 次上限。"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import interrupts, ops  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="u-")
    paths = {"runtime_root": root}
    try:
        base = 1_800_000_000.0

        # ① 遥测跑 10 分钟（每 10 秒一条）-> 叫醒 0 次
        woke = 0
        for step in range(60):
            got = interrupts.decide(paths, "帧间隔异常", "帧间隔异常×1", now=base + step * 10)
            woke += 1 if got["wake"] else 0
        check("① 遥测 10 分钟 0 次叫醒", woke == 0, woke)

        # ② 一次 ERR -> 立刻叫醒
        got = interrupts.decide(paths, "错误", "error NAK", now=base + 700)
        check("② 中断立刻叫醒", got["wake"] is True, got)

        # ③ 连续 5 次同类 -> 只叫 1 次（60 秒内）
        calls = 0
        for step in range(5):
            row = interrupts.decide(paths, "错误", "error NAK", now=base + 800 + step * 5)
            calls += 1 if row["wake"] else 0
        check("③ 同类 60 秒内只叫 1 次", calls <= 1, calls)

        # ④ 一小时最多 6 次：隔 61 秒发 10 次，叫醒数 <=6
        woke2 = 0
        for step in range(10):
            row = interrupts.decide(paths, "错误", "error NAK", now=base + 1000 + step * 61)
            woke2 += 1 if row["wake"] else 0
        check("④ 一小时上限 6 次", woke2 <= 6, woke2)

        # ⑨ 全局上限：8 种不同类、间隔 120 秒 -> 前 6 True，之后 False
        root2 = tempfile.mkdtemp(prefix="u2-")
        try:
            paths2 = {"runtime_root": root2}
            names = ["错误", "告警", "帧丢失", "没回包", "超时", "重新上电", "aa", "bb"]
            flags = []
            for step, name in enumerate(names):
                got9 = interrupts.decide(paths2, name, "x", now=base + 20000 + step * 120)
                flags.append(got9["wake"])
            check("⑨ 前 6 次叫、之后不叫",
                  flags[:6] == [True] * 6 and flags[6:] == [False, False], flags)
            rows9 = interrupts.ledger(paths2, limit=50)
            capped = [row for row in rows9 if "超上限" in str(row.get("reason") or "")]
            check("⑨ 超上限 reason 正确", bool(capped), len(capped))
        finally:
            shutil.rmtree(root2, ignore_errors=True)

        # ⑩ 未知类型按中断处理（不许错标成"遥测型"）
        got10 = interrupts.decide(paths, "whatever-kind", "x", now=base + 40000)
        check("⑩ 未知类型叫醒", got10["wake"] is True, got10)
        check("⑩ reason 写明未知", "未知类型" in got10["reason"], got10["reason"])
        check("⑩ 不许标成遥测型", "遥测型" not in got10["reason"], got10["reason"])

        # ⑤ 超上限时只记账（ledger 里有 wake=false 且 reason 含"超上限"）
        rows = interrupts.ledger(paths, limit=200)
        capped = [row for row in rows if "超上限" in str(row.get("reason") or "")]
        check("⑤ 超上限只记账", bool(capped), len(capped))

        # ⑥ 遥测被记成"不叫醒"，也进账本
        telemetry = [row for row in rows if "遥测型" in str(row.get("reason") or "")]
        check("⑥ 遥测进账本且标不叫醒", bool(telemetry) and telemetry[0]["wake"] is False,
              telemetry[:1])

        # ⑦ frame_loss_rate 语义：计数版 0.03 / 到达率 0.97 / 窗口版
        check("⑦ 丢帧率(100,97)=0.03", ops.frame_loss_rate(100, 97) == 0.03,
              ops.frame_loss_rate(100, 97))
        check("⑦ 到达率(97,100)=0.97", ops.arrival_rate(97, 100) == 0.97, ops.arrival_rate(97, 100))
        check("⑦ 窗口版：每窗期望 10、实到 [9,10,8]", abs(ops.loss_from_windows([9, 10, 8], 10) - 0.1) < 1e-9,
              ops.loss_from_windows([9, 10, 8], 10))

        # ⑧ feed_events：只返回该叫醒的那几个
        woke3 = interrupts.feed_events(paths, [
            {"kind": "帧间隔异常", "summary": "帧间隔异常×3"},
            {"kind": "告警", "summary": "ALERT overcurrent"},
        ], now=base + 9000)
        check("⑧ feed_events 只挑中断型", len(woke3) == 1 and "告警" in str(woke3[0]["kind"]), woke3)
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
