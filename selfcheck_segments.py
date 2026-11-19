# -*- coding: utf-8 -*-
"""P4 判据（对面 12:55）：
 ① 段长可调；1 小时按 5 分钟 => 12 段（他写 36 段，按 100 秒/段；这里验"段数 = 时长/段长"）
 ② 每段有一行摘要：行数、字段趋势、错误数、来源
 ③ 只看摘要能回答"有没有异常"（counts.verdict）
 ④ 段内行数超 max_lines 时**等距取样**，不切成多段（时间标签不能骗人）
 ⑤ 摘要总量远小于原始（这里验每段摘要 < 600 字节）
"""
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import capture, segments, uiprefs  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="p4-")
    paths = {"runtime_root": root, "log_root": root}
    try:
        uiprefs.write_prefs(paths, {"capture_enabled": True})
        base = time.time() - 3600
        # 造 5 段的样本：每段 12 行（含一次 ERROR）
        for seg in range(5):
            text = "".join("$P,%d,%d\r\n" % (seg * 12 + i, i) for i in range(12))
            if seg == 2:
                text += "ERROR: motor stall\r\n"
            capture.record(paths, "COM7", text.encode(), ts=base + seg * 300)

        data = segments.build(paths, "COM7", 0, 0, 300000, 1000)
        got = data["segments"]
        check("① 5 段样本出 5 段", len(got) == 5, len(got))
        check("② 每段有行数", all(item["lines"] > 0 for item in got), [i["lines"] for i in got])
        check("② 每段有字段趋势", all("$P" in (item["text"] or "") for item in got),
              [i["text"][:40] for i in got])
        check("② 错误数抓到了", sum(item["errors"] for item in got) >= 1,
              [i["errors"] for i in got])
        check("③ 摘要能给结论", data["counts"]["verdict"] == "有异常", data["counts"])
        check("④ 摘要短（每段 < 600 字节）",
              all(len(segments.render({"segments": [item]})) < 600 for item in got))

        # ⑤ 超长段：等距取样而不是切成多段
        #    （这里临时关掉加密，单独验"取样"这条 —— 否则 5000 行会因高频被判 dense）
        big = "".join("$P,%d,%d\r\n" % (i, i) for i in range(5000))
        capture.record(paths, "COM7", big.encode(), ts=base + 2000)
        keep_dense = segments.DENSE_PER_HOUR
        segments.DENSE_PER_HOUR = 0
        try:
            data2 = segments.build(paths, "COM7", 0, 0, 300000, 1000)
        finally:
            segments.DENSE_PER_HOUR = keep_dense
        sampled = [item for item in data2["segments"] if item.get("sampled")]
        check("⑤ 超长段被取样", bool(sampled), [i.get("raw_lines") for i in data2["segments"]])
        check("⑤ 取样后仍是一段", all(item["lines"] <= 1000 for item in data2["segments"]),
              [i["lines"] for i in data2["segments"]])
        check("⑤ 原始行数如实记下",
              any((item.get("raw_lines") or 0) > 1000 for item in sampled), sampled[:1])

        render = segments.render(data2)
        check("⑤ 渲染里标了取样", "等距取样" in render or not sampled, render[:120])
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
