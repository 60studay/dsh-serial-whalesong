# -*- coding: utf-8 -*-
"""任务 10 判据：shadow 差异报告（空数据 / 压缩率 / lossy / 省略项 / 样例 / 未变短）。"""
import io
import json
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import shadow_report  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


def write(paths, rows, day=None):
    day = day or time.strftime("%Y-%m-%d")
    folder = os.path.join(paths["runtime_root"], "shadow")
    os.makedirs(folder, exist_ok=True)
    with io.open(os.path.join(folder, "%s.jsonl" % day), "w", encoding="utf-8",
                 newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def main():
    root = tempfile.mkdtemp(prefix="shadowrpt-")
    paths = {"runtime_root": root}
    try:
        # ① 空数据：给结构，不返回 None
        empty = shadow_report.report(paths)
        check("① 空数据 runs=0", empty["runs"] == 0, empty["runs"])
        check("① 空数据有说明", "没有 shadow 记录" in (empty.get("note") or ""), empty.get("note"))
        check("① 空数据能渲染", isinstance(shadow_report.render(empty), str))

        # ② 正常聚合：压缩率 / lossy / 省略项
        write(paths, [
            {"legacy_len": 1000, "view_len": 500, "lossy": True, "omitted": {"lines": 20}},
            {"legacy_len": 1000, "view_len": 300, "lossy": True, "omitted": {"lines": 40}},
            {"legacy_len": 200, "view_len": 200, "lossy": False, "omitted": {}},
        ])
        got = shadow_report.report(paths)
        check("② 次数对", got["runs"] == 3, got["runs"])
        check("② 平均压缩率", abs(got["ratio"] - (0.5 + 0.3 + 1.0) / 3) < 0.01, got["ratio"])
        check("② lossy 次数", got["lossy"] == 2, got["lossy"])
        check("② 省略项累加", got["omitted"].get("lines") == 60, got["omitted"])
        check("② 样例数 <= limit", len(got["examples"]) <= 3, len(got["examples"]))
        check("② 渲染里有比例", "%" in shadow_report.render(got), shadow_report.render(got))

        # ③ 压缩后没变短 -> no_change 与提示
        write(paths, [{"legacy_len": 500, "view_len": 500, "lossy": False, "omitted": {}}])
        same = shadow_report.report(paths)
        check("③ no_change 计数", same["no_change"] == 1, same["no_change"])
        check("③ 提示里说出来", "没变短" in (same.get("note") or ""), same.get("note"))

        # ④ 坏行不炸
        folder = os.path.join(root, "shadow")
        with io.open(os.path.join(folder, "%s.jsonl" % time.strftime("%Y-%m-%d")), "a",
                     encoding="utf-8") as handle:
            handle.write("{not json}\n")
        check("④ 坏行被跳过", shadow_report.report(paths)["runs"] == 1)

        # ⑤ 指定日期：没有那天就空
        check("⑤ 别的日期为空", shadow_report.report(paths, "1999-01-01")["runs"] == 0)
    finally:
        shutil.rmtree(root, ignore_errors=True)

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
