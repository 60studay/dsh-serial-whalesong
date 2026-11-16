# -*- coding: utf-8 -*-
"""任务 6 判据：缺字段不改分母、超范围单列、不填 0 不沿用、四类计数分开报。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import stats  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


def make(n=50, missing=20, start=0, step=1000):
    rows = []
    for i in range(n):
        fields = {"x": float(i) if i >= missing else None}
        rows.append({"ts": start + i * step, "raw": ("r%d" % i).encode(), "fields": fields})
    return rows


def main():
    # ① 50 帧里 20 帧缺字段 -> 分母 30（不是 50），均值按 20..49
    got = stats.summarize(make(), fields=["x"])
    stat = got["fields"]["x"]
    check("① 分母 = 真正有这个字段的帧数", stat["count"] == 30, stat["count"])
    check("① 均值按 30 个算", abs(stat["mean"] - (20 + 49) / 2.0) < 1e-9, stat["mean"])
    check("① 缺 20 个", stat["missing"] == 20, stat["missing"])
    check("① 不填 0（min 是 20 不是 0）", stat["min"] == 20.0, stat["min"])
    check("① 帧数/覆盖率分开报", got["frames"] == 50 and abs(got["coverage"] - 1.0) < 1e-9, got)

    # ② 超范围：单列 outliers，且不参与 mean
    rows = make(n=10, missing=0)
    rows[3]["fields"]["x"] = 9999.0
    got = stats.summarize(rows, fields=["x"], ranges={"x": (0, 100)})
    stat = got["fields"]["x"]
    check("② 超范围进 outliers", len(stat["outliers"]) == 1, stat["outliers"])
    check("② 超范围不参与均值", stat["count"] == 9, stat["count"])
    check("② 不静默剔除（outliers 带原值）", stat["outliers"][0]["value"] == 9999.0)

    # ③ 解析失败不进分母
    rows = make(n=10, missing=0)
    for i in range(3):
        rows[i]["parse_fail"] = True
    got = stats.summarize(rows, fields=["x"])
    check("③ parse_fail 计数", got["parse_fail"] == 3, got["parse_fail"])
    check("③ 覆盖率下降", abs(got["coverage"] - 0.7) < 1e-9, got["coverage"])
    check("③ 分母排除失败帧", got["fields"]["x"]["count"] == 7,
          got["fields"]["x"]["count"])

    # ④ 重复帧：算 dup，不进统计
    rows = make(n=6, missing=0)
    rows[2]["raw"] = rows[1]["raw"]        # 相邻重复
    got = stats.summarize(rows, fields=["x"])
    check("④ 重复计数", got["dup"] == 1, got["dup"])
    check("④ 重复不进分母", got["fields"]["x"]["count"] == 5, got["fields"]["x"]["count"])

    # ⑤ 断流：时间戳出现大间隔 -> log_loss
    rows = make(n=10, missing=0)
    for i in range(5, 10):
        rows[i]["ts"] += 60000             # 中间断了 60 秒
    got = stats.summarize(rows, fields=["x"])
    check("⑤ 断流被计出", got["log_loss"] >= 1, got["log_loss"])

    # ⑥ 斜率方向
    up = stats.summarize(make(n=20, missing=0), fields=["x"])["fields"]["x"]
    rows = make(n=20, missing=0)
    for i, row in enumerate(rows):
        row["fields"]["x"] = float(100 - i)
    down = stats.summarize(rows, fields=["x"])["fields"]["x"]
    check("⑥ 上升斜率为正", up["slope"] > 0, up["slope"])
    check("⑥ 下降斜率为负", down["slope"] < 0, down["slope"])
    check("⑥ delta = 末值-首值", abs(up["delta"] - 19.0) < 1e-9, up["delta"])

    # ⑦ 全缺字段：count=0，mean 为 None（不是 0）
    rows = [{"ts": i * 1000, "raw": b"r", "fields": {"y": None}} for i in range(5)]
    got = stats.summarize(rows, fields=["y"])["fields"]["y"]
    check("⑦ 全缺 -> count 0", got["count"] == 0, got["count"])
    check("⑦ 全缺 -> mean 是 None 不是 0", got["mean"] is None, got["mean"])

    # ⑧ 一句话摘要能读
    text = stats.brief(got_summary := stats.summarize(make(), fields=["x"]))
    check("⑧ brief 有帧数和覆盖率", "50 帧" in text and "覆盖率" in text, text)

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
