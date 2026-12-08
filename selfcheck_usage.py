# -*- coding: utf-8 -*-
"""H29-a / H29-a2 自检：使用记录字段、月度滚动、usage 报告、cwd 与覆盖率口径。"""

import io
import json
import os
import re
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


# 1) 记录侧静态检查（实现已抽到 helpers/usage_log.js）
record_text = io.open(os.path.join(HERE, "helpers", "usage_log.js"), encoding="utf-8").read()
check("usage_log 写月度文件", "tool-usage-" in record_text)
for field in ("session_id", "call_seq", "cwd", "args_bytes", "result_bytes", "fail_kind", "source"):
    check("usage_log 记录 %s" % field, bool(re.search(r"\b" + field + r"\s*:", record_text)), "缺字段")
check("会话目录名能还原成 cwd", "demangleCwd" in record_text and ".dsh" in record_text)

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
    dev = "E:\\DSHwork\\whalesong\\dsh-serial-bridge"
    other = "D:\\其他项目"
    write_month(current, [
        {"ts": stamp, "tool": "serial_send", "scene": "示例设备", "ok": True, "ms": 300,
         "session_id": "s1", "call_seq": 1, "cwd": dev, "args_bytes": 40,
         "result_bytes": 200, "fail_kind": "", "source": "ai"},
        {"ts": stamp, "tool": "serial_send", "scene": "示例设备", "ok": False, "ms": 500,
         "session_id": "s1", "call_seq": 2, "cwd": dev, "args_bytes": 40,
         "result_bytes": 0, "fail_kind": "timeout", "source": "ai"},
        {"ts": stamp, "tool": "serial_list", "scene": "", "ok": True, "ms": 120,
         "session_id": "s2", "call_seq": 1, "cwd": other, "args_bytes": 2,
         "result_bytes": 900, "fail_kind": "", "source": "ai"},
        {"ts": stamp, "tool": "serial_read", "scene": "另一个场景", "ok": True, "ms": 80,
         "session_id": "s2", "call_seq": 2, "cwd": other, "args_bytes": 30,
         "result_bytes": 400, "fail_kind": "", "source": "ai"},
    ])
    old_path = write_month(old, [{"ts": stamp, "tool": "serial_old", "scene": "", "ok": True, "ms": 1}])

    check("读得到两月记录", len(usage_report.load_records(paths)) == 5)
    removed = usage_report.prune(paths)
    check("旧月份被清理", os.path.basename(old_path) in removed, removed)
    check("当月保留", os.path.isfile(os.path.join(state, "tool-usage-%s.jsonl" % current)))
    check("清理后只剩当月", len(usage_report.load_records(paths)) == 4)

    fake_sessions = [("s1", dev), ("s2", other), ("s3", dev), ("s4", "D:\\z")]
    report = usage_report.build_report(paths, sessions=fake_sessions)
    check("统计到 4 条调用", report["total_calls"] == 4, report["total_calls"])
    check("top 第一位是 serial_send", report["top"][0]["tool"] == "serial_send", report["top"][:2])
    check("serial_send 成功率 50%", report["top"][0]["ok_pct"] == 50.0, report["top"][0])
    check("失败类型被记下", report["worst_fail"]
          and report["worst_fail"][0]["fail_kind"] == "timeout", report["worst_fail"])
    check("只在一个场景用过的工具", "serial_send" in report["only_one_scene"], report["only_one_scene"])
    check("未使用清单来自工具元数据",
          report["tools_known"] > 0 and "serial_send" not in report["never_used"])
    check("建议 12 个非空", 0 < len(report["suggested_default_12"]) <= 12,
          report["suggested_default_12"])
    cov = report["coverage"]
    check("覆盖率：用到 2 / 全部 4", cov["sessions_using"] == 2 and cov["total_sessions"] == 4, cov)
    check("覆盖率百分比 50", cov["pct"] == 50.0, cov)
    text = usage_report.format_text(report)
    check("报告文本有覆盖率行", "覆盖率" in text and "全部会话" in text, text[-120:])

    filtered = usage_report.build_report(paths, sessions=fake_sessions,
                                         exclude_cwd="E:\\DSHwork")
    check("--exclude-cwd 改变调用数", filtered["total_calls"] == 2, filtered["total_calls"])
    check("--exclude-cwd 改变覆盖率数字",
          filtered["coverage"]["sessions_using"] == 1 and filtered["coverage"]["total_sessions"] == 2,
          filtered["coverage"])
    check("过滤后报告标注口径", "排除" in usage_report.format_text(filtered))
finally:
    shutil.rmtree(root, ignore_errors=True)

print("=" * 70)
print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
for item in FAIL:
    print("  · " + item)
print("=" * 70)
sys.exit(0 if not FAIL else 1)
