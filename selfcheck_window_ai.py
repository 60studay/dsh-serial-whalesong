# -*- coding: utf-8 -*-
"""W6 调窗 + W8 盯值 + ai-knobs 六键（对面 07:10 的判据）。"""
import json
import os
import random
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import window_ai as W  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    random.seed(7)      # 探索是随机的，固定种子免得自检抖动
    root = tempfile.mkdtemp(prefix="w6-")
    paths = {"runtime_root": root}
    try:
        # ① 六键：写合法键 OK，写非法键报错
        W.write_knobs(paths, read_seconds=3, note="测试")
        knobs = W.read_knobs(paths)
        check("① 六键可写可读", knobs["knobs"]["read_seconds"] == 3, knobs["knobs"])
        bad = None
        try:
            W.write_knobs(paths, threshold=1)
        except Exception as exc:
            bad = str(exc)
        check("① 非法键被拒", bool(bad) and "拒绝" in bad, bad)

        # ② 文件里混入非白名单键 -> 只读不生效
        with open(W._knob_path(paths), "w", encoding="utf-8") as handle:
            json.dump({"read_seconds": 3, "secret": 1}, handle)
        got = W.read_knobs(paths)
        check("② 非白名单键被列进 ignored", "secret" in got["ignored"], got["ignored"])
        check("② 非白名单键不进 knobs", "secret" not in got["knobs"], got["knobs"])

        # ③ 调窗：连续够用 -> t 变小；不够用 -> t 变大；夹在 0.5~10
        first = W.record(paths, "m1", "ok")["window_s"]
        for _ in range(5):
            W.record(paths, "m1", "ok")
        after_ok = W.next_window(paths, "m1")
        check("③ 够用后窗口压小", after_ok < first or after_ok <= 0.5, (first, after_ok))
        for _ in range(4):
            W.record(paths, "m1", "bad", expanded=True)
        after_bad = W.next_window(paths, "m1")
        check("③ 不够用后窗口变大", after_bad > after_ok, (after_ok, after_bad))
        check("③ 窗口在 0.5~10 之间", 0.5 <= after_bad <= 10.0, after_bad)

        # ④ 连续 5 次 bad -> 重置 5s
        for _ in range(6):
            W.record(paths, "m2", "bad", expanded=True)
        reset = W.next_window(paths, "m2")
        check("④ 连续 bad 会重置到 5s 附近", 4.0 <= reset <= 6.5, reset)

        # ⑤ 探索：30 次 ok 里至少 2 次 explore=True，且 t 有反弹
        seq, explores = [], 0
        for _ in range(30):
            row = W.record(paths, "m3", "ok")
            seq.append(row["window_s"])
            explores += 1 if row.get("explore") else 0
        check("⑤ 30 次里至少 2 次探索", explores >= 2, explores)
        check("⑤ t 有反弹（不再一路贴地）",
              any(seq[i + 1] > seq[i] for i in range(len(seq) - 1)), seq[:10])

        # ⑤b 接近下限后步长变 0.95
        near = [s for s in seq if 0.5 <= s <= 0.8]
        if len(near) >= 2:
            ratio = round(near[1] / near[0], 2) if near[0] else 0
            check("⑤b 0.8 以下按 0.95 缩", ratio in (0.95, 1.0) or ratio > 0.9,
                  (near[0], near[1], ratio))

        # ⑤c record 返回字段
        row = W.record(paths, "m3", "ok")
        check("⑤c record 返回 verdict/explore/note",
              set(("window_s", "verdict", "explore", "note")) <= set(row), list(row))

        # ⑥ 按 model 分组，互不影响
        W.record(paths, "a", "ok")
        W.record(paths, "b", "bad", expanded=True)
        ta = W.next_window(paths, "a")
        tb = W.next_window(paths, "b")
        check("⑥ 不同 model 分开算", ta != tb, (ta, tb))

        # ⑦ 报告：样本不足要标出来；够 30 条后能给最小可行窗口
        small = W.report(paths, "m2")
        check("⑦ 样本不足有提示", "样本不足" in (small.get("note") or ""), small.get("note"))
        for _ in range(40):
            W.record(paths, "m9", "ok")
        big = W.report(paths, "m9")
        check("⑦ 报告有表", bool(big["table"]), big["table"][:2])
        check("⑦ 给了最小可行窗口", big["feasible_s"] is not None, big["feasible_s"])
        if float(big["feasible_s"] or 0) <= 0.5:
            check("⑦ 落下限时有诚实说明",
                  "结论落在下限" in (big.get("note") or ""), big.get("note"))
        # ⑧ watch_for：命中前豁免学习；命中后有监视时长；清除后返回里没有
        W.write_knobs(paths, watch_for={"tag": "$S", "equals": "1"}, monitor_s=300)
        check("⑧ 未命中时 watch_hit 为 None",
              W.watch_hit(W.read_knobs(paths)["knobs"], ["$S,0"]) is None, "")
        hit = W.watch_hit(W.read_knobs(paths)["knobs"], ["$S,1"])
        check("⑧ 命中返回该行", hit == "$S,1", hit)
        skipped = W.record(paths, "m9", "ok", watched=True)
        check("⑧ 命中前不进学习", "豁免" in (skipped.get("note") or ""), skipped)
        W.clear_knobs(paths)
        after = W.read_knobs(paths)["knobs"]
        check("⑧ 清除后没有 watch_for", after.get("watch_for") is None, after)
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
