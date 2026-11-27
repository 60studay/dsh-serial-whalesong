# -*- coding: utf-8 -*-
"""值守复盘清单（E2）：结束值守时写 <runtime_root>/review/<日期>-<场景>.md。

为什么单独一个模块：guard.py 已经贴着 700 行结构守卫，这段带"取数"的逻辑放进去会顶穿。

设计要点（对面 2026-11-18 18:30 的两条）
  ① 空 runtime_root **必须拒绝**：以前 os.path.join("", "review") 会在"当前工作目录"
     下建一个野 review/（仓库根目录就被污染过一次）。
  ② 内容不能只有三行：要能把"这段时间发生了什么、该回看哪几段"说清楚，
     判据是打开文件能直接照着时间段去 serial_raw 复查。
"""
import io
from .swallow import swallow
import json
import os
import time



def _channel_of(runtime_root, scene):
    """这段值守是哪个通道（优先监听状态里的 device，其次 last_port）。"""
    try:
        import json as _json
        import os as _os
        path = _os.path.join(str(runtime_root), "state", "listen.json")
        if _os.path.isfile(path):
            row = _json.loads(io.open(path, encoding="utf-8").read() or "{}")
            if row.get("device"):
                return str(row["device"])
    except Exception as exc:  swallow("review.py:29", exc)
    try:
        from . import state as state_mod
        port = state_mod.last_port() if hasattr(state_mod, "last_port") else ""
        if port:
            return str(port)
    except Exception as exc:  swallow("review.py:36", exc)
    return ""


def _best_segments(runtime_root, scene, started, ended, limit=3):
    """挑"最值得看"的几段：先看错误，再看字段抖动，最后看体量。"""
    channel = _channel_of(runtime_root, scene)
    if not channel:
        return [], ""
    try:
        from . import segments
        data = segments.build({"runtime_root": str(runtime_root)}, channel,
                              int(started * 1000), int(ended * 1000))
    except Exception:
        return [], ""
    rows = data.get("segments") or []
    if not rows:
        return [], ""

    def score(item):
        text = str(item.get("text") or "")
        import re
        jumps = [abs(float(value)) for value in re.findall(r"[~↑↓]-?\d+(?:\.\d+)?", text)]
        return (int(item.get("errors") or 0), max(jumps) if jumps else 0,
                int(item.get("bytes") or 0))

    ranked = sorted(rows, key=score, reverse=True)[:limit]
    out = []
    for item in ranked:
        stamp = time.strftime("%H:%M:%S", time.localtime(float(item.get("t0") or 0) / 1000.0))
        end = time.strftime("%H:%M:%S", time.localtime(float(item.get("t1") or 0) / 1000.0))
        reason = "错 %d 次" % int(item.get("errors") or 0) if item.get("errors")             else "数值抖动/体量最大"
        out.append("%s~%s（%s，%d 行）" % (stamp, end, reason, int(item.get("lines") or 0)))
    return out, channel


def _facts(runtime_root, scene, data):
    """汇总值守期间的固定字段（行一定写，取不到写"—"）。"""
    facts = []
    started = float((data or {}).get("started_at") or 0) or 0
    ended = float((data or {}).get("ended_at") or 0) or time.time()

    try:
        from . import notes as notes_mod
        rows = notes_mod.listing(runtime_root, scene, since=0, target="ai")
        if started:
            rows = [r for r in rows if float(r.get("ts") or 0) >= started]
        human = [r for r in rows if str(r.get("source") or "") == "page-user"]
        facts.append("期间留言：%d 条（其中人说 %d 条）" % (len(rows), len(human)))
    except Exception:
        facts.append("期间留言：—")

    facts.append("端口：%s" % _port_line(runtime_root, started, ended))
    facts.append("数据增长：%s" % _growth_line(runtime_root, started))
    facts.append("解析：%s" % _parse_line(runtime_root, scene))
    alert_lines, segments = _alert_lines(runtime_root, started)
    facts += alert_lines
    facts.append("值得回看的时间段：%s" % segments)
    # A2：事件清单前 3 条 —— 和段摘要并排，避免"两套账"
    try:
        from . import events as events_mod
        got = events_mod.listing(runtime_root, float(started or 0), float(ended or 0))
        if got:
            shown = []
            for row in got[:3]:
                stamp = time.strftime("%H:%M:%S",
                                      time.localtime(float(row.get("t0") or 0)))
                shown.append("%s %s×%d" % (stamp, row.get("kind") or "?",
                                           int(row.get("count") or 1)))
            facts.append("事件清单前 3 条：%s（共 %d 条；详情 events --action list）"
                         % ("；".join(shown), len(got)))
        else:
            facts.append("事件清单前 3 条：这段没有事件（events --action scan 可补扫）")
    except Exception:
        facts.append("事件清单前 3 条：—")
    # 13:05 收口：最值得看的 3 段（带时间窗，能直接喂 serial_raw）
    try:
        best, channel = _best_segments(runtime_root, scene, started, ended)
        if best:
            facts.append("最值得看的 3 段：%s（通道 %s；直接用 serial_raw --from/--to 复查）"
                         % ("；".join(best), channel or "?"))
        else:
            facts.append("最值得看的 3 段：这段没有可用段摘要（可能没开 capture）")
    except Exception:
        facts.append("最值得看的 3 段：—")
    return facts


def _port_line(runtime_root, started, ended):
    """从 audit 日志数"端口占用/断开"次数。"""
    hits = 0
    # 值守/叫醒相关事件都写在 state/wake-log.jsonl（guard.audit）
    path = os.path.join(str(runtime_root), "state", "wake-log.jsonl")
    try:
        for line in io.open(path, encoding="utf-8"):
            if not line.strip():
                continue
            row = json.loads(line)
            kind = str(row.get("kind") or "")
            stamp = float(row.get("ts") or 0)
            if started and stamp < started:
                continue
            if any(word in kind for word in ("port", "busy", "release", "lost")):
                hits += 1
    except Exception:
        return "—"
    return "占用/断开事件 %d 次" % hits


def _growth_line(runtime_root, started):
    """capture 目录里这段值守期间新增/改动的字节数。"""
    total = 0
    base = os.path.join(str(runtime_root), "capture")
    try:
        for dirpath, _dirnames, filenames in os.walk(base):
            if "_pruned" in dirpath:
                continue
            for name in filenames:
                if name.startswith("_pruned"):
                    continue
                full = os.path.join(dirpath, name)
                try:
                    info = os.stat(full)
                except OSError:
                    continue
                if started and info.st_mtime < started:
                    continue
                total += info.st_size
    except Exception:
        return "—"
    return "capture 新增约 %.1fKB" % (total / 1024.0)


def _parse_line(runtime_root, scene):
    try:
        from . import observe as observe_mod
        # panel() 要 paths 字典；它给的是字段字典，**那一行文本**在 render_line() 里
        data = observe_mod.panel({"runtime_root": str(runtime_root)}, scene, "")
        if isinstance(data, dict):
            if data.get("line"):
                return data["line"]
            try:
                line = observe_mod.render_line(data)
            except Exception:
                line = ""
            if line:
                return line
            if data.get("parse"):
                return "解析 %s（字符 %.0f%%）" % (
                    data.get("parse"),
                    100.0 * float(data.get("ratio") or 0))
    except Exception as exc:  swallow("review.py:188", exc)
    return "—"


def _alert_lines(runtime_root, started):
    """返回 (固定行, 时间段)。没有告警时也要各给一行。"""
    # 告警文件在 <runtime>/alerts.jsonl（不是 state/ 下面）
    path = os.path.join(str(runtime_root), "alerts.jsonl")
    if not os.path.isfile(path):
        path = os.path.join(str(runtime_root), "state", "alerts.jsonl")
    try:
        alerts = [json.loads(line) for line in io.open(path, encoding="utf-8")
                  if line.strip()]
    except Exception:
        return (["告警：—"], "—")
    if started:
        alerts = [a for a in alerts if float(a.get("ts") or 0) >= started]
    if not alerts:
        return (["告警：没有"], "无告警；要复查可按 capture 日期取原始数据")
    line = "告警：%d 条（最近：%s）" % (len(alerts), str(alerts[-1].get("rule") or "?"))
    stamps = [time.strftime("%H:%M:%S", time.localtime(float(a.get("ts") or 0)))
              for a in alerts[-3:] if a.get("ts")]
    return ([line], " / ".join(stamps) if stamps else "—")


def write_review(runtime_root, scene, reason="", extra=None, facts=None):
    """写一份复盘清单，返回文件路径（写不了就返回空串）。"""
    root = str(runtime_root or "").strip()
    if not root:
        return ""
    try:
        folder = os.path.join(root, "review")
        os.makedirs(folder, exist_ok=True)
        safe = "".join(ch for ch in str(scene or "scene") if ch not in '\\/:*?"<>|')[:40]
        path = os.path.join(folder, "%s-%s.md" % (time.strftime("%Y-%m-%d"), safe))
        lines = ["# 值守复盘 · %s" % (scene or "?"), "",
                 "- 结束时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S"),
                 "- 结束原因：%s" % (reason or "到期/手动"), ""]
        lines += ["- %s：%s" % (k, v) for k, v in (extra or {}).items()]
        body = facts if facts is not None else _facts(root, scene, extra or {})
        lines += ["- %s" % item for item in body]
        with io.open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write("\n".join(lines) + "\n")
        return path
    except Exception:
        return ""
