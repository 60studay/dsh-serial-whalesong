# -*- coding: utf-8 -*-
"""H29-a 自检：使用记录字段、月度文件、6 个月滚动清理、usage 报告。"""

import io
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from serial_bridge import usage_report                        # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name if cond else "%s | %s" % (name, detail))


# 1) index.js 静态检查：按月文件 + 新字段都在
index_text = io.open(os.path.join(HERE, "index.js"), encoding="utf-8").read()
index_text += io.open(os.path.join(HERE, "helpers", "usage_log.js"), encoding="utf-8").read()
check("usage_log 写月度文件", "tool-usage-" in index_text, "没按月")
import re as _re
for field in ("session_id", "call_seq", "args_bytes", "result_bytes", "fail_kind", "source"):
    check("usage_log 记录 %s" % field, bool(_re.search(r"\b" + field + r"\s*:", index_text)),
          "缺字段")

root = tempfile.mkdtemp(prefix="wh29usage_")
try:
    state = os.path.join(root, "state")
    os.makedirs(state)
    paths = {"runtime_root": root}

    now = time.localtime()
    current = "%04d%02d" % (now.tm_year, now.tm_mon)
    old = "%04d%02d" % (now.tm_year - 1, now.tm_mon)

    def write_month(key, rows):
        path = os.path.join(state, "tool-usage-%s.jsonl" % key)
        with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        return path

    stamp = int(time.time() * 1000)
    write_month(current, [
        {"ts": stamp, "tool": "serial_send", "scene": "示例设备", "ok": True, "ms": 300,
         "session_id": "s1", "call_seq": 1, "args_bytes": 40, "result_bytes": 200,
         "fail_kind": "", "source": "ai"},
        {"ts": stamp, "tool": "serial_send", "scene": "示例设备", "ok": False, "ms": 500,
         "session_id": "s1", "call_seq": 2, "args_bytes": 40, "result_bytes": 0,
         "fail_kind": "timeout", "source": "ai"},
        {"ts": stamp, "tool": "serial_list", "scene": "", "ok": True, "ms": 120,
         "session_id": "s1", "call_seq": 3, "args_bytes": 2, "result_bytes": 900,
         "fail_kind": "", "source": "ai"},
        {"ts": stamp, "tool": "serial_read", "scene": "另一个场景", "ok": True, "ms": 80,
         "session_id": "s2", "call_seq": 1, "args_bytes": 30, "result_bytes": 400,
         "fail_kind": "", "source": "ai"},
    ])
    old_path = write_month(old, [{"ts": stamp, "tool": "serial_old", "scene": "", "ok": True, "ms": 1}])

    records = usage_report.load_records(paths)
    check("读得到两月记录", len(records) == 5, len(records))
    removed = usage_report.prune(paths)
    check("旧月份被清理", os.path.basename(old_path) in removed, removed)
    check("当月保留", os.path.isfile(os.path.join(state, "tool-usage-%s.jsonl" % current)))
    check("清理后只剩当月", len(usage_report.load_records(paths)) == 4)

    report = usage_report.build_report(paths)
    check("统计到 4 条调用", report["total_calls"] == 4, report["total_calls"])
    check("top 第一位是 serial_send", report["top"][0]["tool"] == "serial_send",
          report["top"][:2])
    check("serial_send 成功率 50%", report["top"][0]["ok_pct"] == 50.0, report["top"][0])
    check("失败类型被记下", report["worst_fail"] and report["worst_fail"][0]["fail_kind"] == "timeout",
          report["worst_fail"])
    check("只在一个场景用过的工具", "serial_send" in report["only_one_scene"],
          report["only_one_scene"])
    check("未使用清单来自工具元数据",
          report["tools_known"] > 0 and "serial_send" not in report["never_used"],
          (report["tools_known"], report["never_used"][:3]))
    check("建议 12 个非空", 0 < len(report["suggested_default_12"]) <= 12,
          report["suggested_default_12"])
    text = usage_report.format_text(report)
    check("报告文本可读", "工具使用报告" in text and "建议默认" in text, text[:80])
finally:
    shutil.rmtree(root, ignore_errors=True)

print("=" * 70)
print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
for item in FAIL:
    print("  · " + item)
print("=" * 70)
sys.exit(0 if not FAIL else 1)
