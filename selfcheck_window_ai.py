# -*- coding: utf-8 -*-
"""新控制器判据：三态方向 / k 乘法 / 稳定期与探针 / calib 字段 / 上下限。"""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import window_ai as W  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="w-")
    paths = {"runtime_root": root}
    try:
        # ① 三态分类
        check("① over（截断）", W.classify(10, 900, True) == "over", "")
        check("① under（行少）", W.classify(3, 200) == "under", "")
        check("① in（300~800）", W.classify(10, 500) == "in", "")
        check("① over（超软阈值）", W.classify(10, 1200) == "over", "")

        # ② 欠量 -> t 变大；超限 -> t 变小；区间内不动
        t0 = W.next_window(paths, "s", "c", "m")
        r1 = W.record(paths, "s", "c", "m", lines=3, chars=200)
        check("② 欠量放大", r1["t"] > t0, (t0, r1["t"]))
        r2 = W.record(paths, "s", "c", "m", lines=10, chars=1200, truncated=True)
        check("② 超限缩小", r2["t"] < r1["t"], (r1["t"], r2["t"]))
        r3 = W.record(paths, "s", "c", "m", lines=10, chars=500)
        check("② 区间内不动", r3["t"] == r2["t"], (r2["t"], r3["t"]))

        # ③ 乘法调窗 + 夹紧
        for _ in range(30):
            W.record(paths, "s2", "c", "m", lines=2, chars=100)
        t_hi = W.next_window(paths, "s2", "c", "m")
        check("③ 上限夹在 10s", t_hi <= 10.0, t_hi)
        for _ in range(60):
            W.record(paths, "s2", "c", "m", lines=10, chars=1200, truncated=True)
        t_lo = W.next_window(paths, "s2", "c", "m")
        check("③ 下限夹在 0.5s", t_lo >= 0.5, t_lo)

        # ④ 稳定期后出现探针，且探针不参与 k（连续 5 条 probe，k 不变）
        for _ in range(4):
            W.record(paths, "s3", "c", "m", lines=10, chars=500)
        probes = []
        for _ in range(40):
            got = W.record(paths, "s3", "c", "m", lines=10, chars=500)
            if got["probe"]:
                probes.append(got)
        check("④ 稳定期后会探针", bool(probes), len(probes))
        if probes:
            ks = [p["k"] for p in probes[:5]]
            check("④ 探针 k 不参与自适应（5 条内不变）", len(set(ks)) == 1, ks)

        # ⑤ calib 字段：9 个 + state/probe
        rows = []
        with open(os.path.join(root, "state", "calib.jsonl"), encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    rows.append(json.loads(line))
        need = {"window_s", "k", "direction", "lines", "chars", "truncated",
                "scene", "channel", "model"}
        check("⑤ calib 含 9 个字段", need <= set(rows[-1]), sorted(set(rows[-1]) - need))
        check("⑤ calib 有 state/probe", {"state", "probe"} <= set(rows[-1]), "")

        # ⑥ 按 (场景,通道,模型) 分开
        W.record(paths, "sA", "c1", "m", lines=2, chars=100)      # 欠量 -> 放大
        W.record(paths, "sA", "c2", "m", lines=10, chars=1200, truncated=True)  # 超限 -> 缩小
        t1 = W.next_window(paths, "sA", "c1", "m")
        t2 = W.next_window(paths, "sA", "c2", "m")
        check("⑥ 不同通道各自学", t1 > t2, (t1, t2))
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
