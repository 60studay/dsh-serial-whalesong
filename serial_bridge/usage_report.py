# -*- coding: utf-8 -*-
"""H29-a：工具使用记录 + 人读报告。

记录由插件宿主写（index.js，按月 tool-usage-YYYYMM.jsonl，保留 6 个月）；
这里负责：读记录、滚动清理、汇总成"该默认暴露哪些工具"的证据。
"""

import glob
import io
import json
import os
import re
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MONTH_FILE = re.compile(r"^tool-usage-(\d{6})\.jsonl$")


def _state_dir(paths):
    return os.path.join(str((paths or {}).get("runtime_root") or "."), "state")


def month_keys(months=6, now=None):
    """最近 N 个月的 YYYYMM（含当月），用于清理与过滤。"""
    now = now or time.localtime()
    keys = []
    year, month = now.tm_year, now.tm_mon
    for _ in range(int(months)):
        keys.append("%04d%02d" % (year, month))
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return keys


def prune(paths, months=6, now=None):
    """删掉超过保留期的月度文件；返回被删的文件名列表。"""
    keep = set(month_keys(months, now))
    removed = []
    state = _state_dir(paths)
    try:
        names = os.listdir(state)
    except OSError:
        return removed
    for name in names:
        match = MONTH_FILE.match(name)
        if not match or match.group(1) in keep:
            continue
        try:
            os.remove(os.path.join(state, name))
            removed.append(name)
        except OSError:
            pass
    return removed


def load_records(paths, days=None, now=None):
    """读所有（保留期内的）记录；days 限定最近 N 天。坏行跳过。"""
    state = _state_dir(paths)
    cutoff_ms = 0
    if days:
        cutoff_ms = (time.time() - float(days) * 86400) * 1000
    records = []
    for path in sorted(glob.glob(os.path.join(state, "tool-usage*.jsonl"))):
        try:
            with io.open(path, encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(row, dict):
                        continue
                    if cutoff_ms and float(row.get("ts") or 0) < cutoff_ms:
                        continue
                    records.append(row)
        except OSError:
            continue
    return records


def tool_names():
    """工具名清单：从 tools/*.js 的元数据里扫（和注册同源，不手写第二份）。"""
    names = []
    for path in glob.glob(os.path.join(HERE, "tools", "*.js")):
        try:
            with io.open(path, encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except OSError:
            continue
        for match in re.finditer(r"name:\s*['\"]([a-z][a-z0-9_]+)['\"]", text):
            name = match.group(1)
            if name.startswith("serial_") and name not in names:
                names.append(name)
    return sorted(names)


def _norm_path(value):
    return str(value or "").replace("/", "\\").rstrip("\\").lower()


def _sessions_root():
    return os.path.join(os.path.expanduser("~"), ".dsh", "sessions")


def _demangle_cwd(dir_name):
    text = str(dir_name or "")
    if text.startswith("--"):
        text = text[2:]
    if text.endswith("--"):
        text = text[:-2]
    parts = [part for part in text.split("-") if part]
    if len(parts) < 2:
        return ""
    return parts[0] + ":\\" + "\\".join(parts[1:])


def list_session_dirs():
    """返回 [(session_id, cwd)]：扫描 ~/.dsh/sessions（和 dashboard 用同一份事实）。"""
    root = _sessions_root()
    rows = []
    try:
        for dir_name in os.listdir(root):
            cwd = _demangle_cwd(dir_name)
            try:
                subs = os.listdir(os.path.join(root, dir_name))
            except OSError:
                continue
            for sub in subs:
                if sub.startswith("session-"):
                    rows.append((sub[len("session-"):], cwd))
    except OSError:
        return []
    return rows


def _excluded(record, exclude_cwd="", exclude_title=""):
    cwd = _norm_path(record.get("cwd"))
    if exclude_cwd and cwd and cwd.startswith(_norm_path(exclude_cwd)):
        return True
    if exclude_title:
        needle = str(exclude_title).lower()
        if needle and (needle in str(record.get("scene") or "").lower()
                       or needle in str(record.get("cwd") or "").lower()):
            return True
    return False


def coverage(records, exclude_cwd="", exclude_title="", sessions=None):
    """会话覆盖率：用到工具的唯一会话 / 全部会话（会话表来自 ~/.dsh/sessions）。"""
    sessions = sessions if sessions is not None else list_session_dirs()
    if sessions:
        total = len({sid for sid, cwd in sessions if not _excluded({"cwd": cwd}, exclude_cwd)})
        if exclude_title:
            total = len(sessions)   # 标题口径没有映射，退回全部会话
    else:
        total = len({str(row.get("session_id") or "") for row in records
                     if row.get("session_id")})
    used = len({str(row.get("session_id") or "") for row in records
                if row.get("session_id")})
    return {"total_sessions": total, "sessions_using": used,
            "pct": round(100.0 * used / total, 1) if total else 0.0}


def _pct(part, total):
    return round(100.0 * part / total, 1) if total else 0.0


def build_report(paths, now=None, exclude_cwd="", exclude_title="", sessions=None):
    records = load_records(paths)
    if exclude_cwd or exclude_title:
        records = [row for row in records
                   if not _excluded(row, exclude_cwd, exclude_title)]
    names = tool_names()
    stats = {}
    for row in records:
        tool = str(row.get("tool") or "")
        if not tool:
            continue
        item = stats.setdefault(tool, {"calls": 0, "ok": 0, "ms": 0.0,
                                      "scenes": set(), "fail": {}})
        item["calls"] += 1
        item["ms"] += float(row.get("ms") or 0)
        if row.get("ok"):
            item["ok"] += 1
        else:
            kind = str(row.get("fail_kind") or "error")
            item["fail"][kind] = item["fail"].get(kind, 0) + 1
        scene = str(row.get("scene") or "")
        if scene:
            item["scenes"].add(scene)

    def rows_for(days):
        cutoff = (time.time() - days * 86400) * 1000 if now is None else 0
        counts = {}
        for row in records:
            if cutoff and float(row.get("ts") or 0) < cutoff:
                continue
            tool = str(row.get("tool") or "")
            if tool:
                counts[tool] = counts.get(tool, 0) + 1
        return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:10]

    total_calls = sum(item["calls"] for item in stats.values())
    unused = [name for name in names if name not in stats]
    one_scene = sorted(tool for tool, item in stats.items() if len(item["scenes"]) == 1)
    worst = []
    for tool, item in stats.items():
        if item["calls"] >= 2:
            rate = 1 - item["ok"] / float(item["calls"])
            if rate >= 0.2:
                worst.append((tool, item["calls"], round(rate * 100, 1),
                              max(item["fail"], key=item["fail"].get) if item["fail"] else ""))
    worst.sort(key=lambda row: (-row[2], -row[1]))
    slowest = sorted(((tool, item["calls"], round(item["ms"] / item["calls"]))
                      for tool, item in stats.items() if item["calls"]),
                     key=lambda row: -row[2])[:10]
    ordered = sorted(stats.items(), key=lambda kv: (-kv[1]["calls"], kv[0]))
    suggested = [tool for tool, _ in ordered[:12]]
    return {
        "generated_at": int(time.time() * 1000),
        "records": len(records),
        "tools_seen": len(stats),
        "tools_known": len(names),
        "total_calls": total_calls,
        "top": [{"tool": tool, "calls": item["calls"], "ok_pct": _pct(item["ok"], item["calls"]),
                 "avg_ms": round(item["ms"] / item["calls"]) if item["calls"] else 0,
                 "scenes": sorted(item["scenes"])}
                for tool, item in ordered[:20]],
        "top_7d": rows_for(7),
        "top_30d": rows_for(30),
        "never_used": unused,
        "only_one_scene": one_scene,
        "worst_fail": [{"tool": row[0], "calls": row[1], "fail_pct": row[2],
                        "fail_kind": row[3]} for row in worst[:10]],
        "slowest": [{"tool": row[0], "calls": row[1], "avg_ms": row[2]} for row in slowest],
        "suggested_default_12": suggested,
        "coverage": coverage(records, exclude_cwd, exclude_title, sessions),
        "filters": {"exclude_cwd": exclude_cwd, "exclude_title": exclude_title},
    }


def format_text(report):
    lines = []
    lines.append("工具使用报告  （%d 条记录 / %d 个工具 / 共 %d 次调用）"
                 % (report["records"], report["tools_seen"], report["total_calls"]))
    lines.append("")
    lines.append("调用最多（近 %d 天）:" % 7)
    for tool, count in report["top_7d"] or []:
        lines.append("   %-18s %d 次" % (tool, count))
    lines.append("")
    lines.append("从未使用（%d 个）: %s" % (len(report["never_used"]),
                                          "、".join(report["never_used"]) or "—"))
    lines.append("只在一个场景用过: %s" % ("、".join(report["only_one_scene"]) or "—"))
    lines.append("")
    lines.append("失败率偏高:")
    for row in report["worst_fail"]:
        lines.append("   %-18s %d 次 / 失败 %.1f%% / %s"
                     % (row["tool"], row["calls"], row["fail_pct"], row["fail_kind"]))
    lines.append("")
    lines.append("平均最慢:")
    for row in report["slowest"][:5]:
        lines.append("   %-18s %d 次 / 平均 %dms" % (row["tool"], row["calls"], row["avg_ms"]))
    lines.append("")
    cov = report.get("coverage") or {}
    filters = report.get("filters") or {}
    scope = "全部会话"
    if filters.get("exclude_cwd"):
        scope = "排除 %s 后" % filters["exclude_cwd"]
    lines.append("覆盖率（%s）：用到工具的会话 %d / 全部会话 %d = %.1f%%"
                 % (scope, cov.get("sessions_using", 0),
                    cov.get("total_sessions", 0), cov.get("pct", 0.0)))
    lines.append("")
    lines.append("建议默认暴露的 12 个（按实际调用次数）:")
    for tool in report["suggested_default_12"]:
        lines.append("   " + tool)
    return "\n".join(lines)
