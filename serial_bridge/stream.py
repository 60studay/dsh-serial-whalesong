# -*- coding: utf-8 -*-
"""N7 现场能力：live / sequence / diff（对面 03:15 派的下一项）。

设计要点：
  · live 优先用**监听缓冲**（capture 里最近 N 秒），不占口；没有数据才短暂开一次
  · sequence 一条调用连发多条，每条给"回包/超时/耗时"
  · diff 与该命令上一次解析结果比：一样 / 变了哪里
"""
import io
import json
import os
import time

MAX_CHARS = 400
STATE_DIR = "state"


def _state_path(paths, channel, command):
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(command or "cmd"))
    return os.path.join(str(paths.get("runtime_root") or "."), STATE_DIR,
                        "diff-%s-%s.json" % (channel or "ch", safe))


def live(paths, channel, seconds=5, cfg=None, device=""):
    """连收 N 秒（优先读监听缓冲），返回摘要（<=400 字符，不给全文）。"""
    seconds = max(1, min(60, int(seconds or 5)))
    from . import capture

    now = int(time.time() * 1000)
    got = capture.read_any(paths, channel, now - seconds * 1000, now, 0)
    chunks = got.get("chunks") or []
    text = "".join(c.get("bytes", b"").decode("utf-8", "replace") for c in chunks)
    lines = [line for line in text.splitlines() if line.strip()]
    span = seconds
    lps = len(lines) / float(span) if span else 0
    summary = ""
    anomalies = []
    try:
        from . import segments
        info = segments.summarize_segment(lines)
        summary = info.get("text") or ""
        anomalies = list(info.get("flags") or [])
    except Exception:
        summary = ""
    head = lines[:3]
    tail = lines[-3:]
    body = ("%d 行 / %.1f 行·秒⁻¹ / %d 秒" % (len(lines), lps, span))
    if summary:
        body += "；" + summary
    if anomalies:
        body += "；异常：" + "、".join(anomalies[:3])
    out = "〔现场 %ds〕%s\n首行：%s\n末行：%s" % (
        span, body, " | ".join(head) or "-", " | ".join(tail) or "-")
    return {"lines": len(lines), "lines_per_sec": round(lps, 1), "span_s": span,
            "anomalies": anomalies, "summary": summary,
            "text": out[:MAX_CHARS], "truncated": len(out) > MAX_CHARS}


def sequence(paths, cfg, device, commands, gap_ms=300):
    """连发多条命令：每条给回包/超时/耗时。"""
    from . import io as serial_io

    results = []
    for command in commands:
        started = time.time()
        row = {"command": command}
        try:
            got = serial_io.transact(cfg, device, command)
            body = (got.get("rx_text") or "").strip()
            row.update({"ok": True, "elapsed_ms": int((time.time() - started) * 1000),
                        "reply": body[:60], "empty": not body})
        except Exception as exc:
            row.update({"ok": False, "elapsed_ms": int((time.time() - started) * 1000),
                        "error": type(exc).__name__})
        results.append(row)
        if gap_ms:
            time.sleep(max(0, int(gap_ms)) / 1000.0)
    lines = ["%s：%s（%dms）" % (r["command"],
                                ("回 " + (r.get("reply") or "（空）")) if r["ok"] else
                                ("失败 " + str(r.get("error"))), r["elapsed_ms"])
             for r in results]
    return {"results": results, "text": "\n".join(lines)[:MAX_CHARS]}


def diff(paths, channel, command, reply=""):
    """与本命令上一次的解析结果比：一样 / 变了哪些字段。"""
    from . import fieldview

    fields = {}
    try:
        cols = fieldview.split_fields(reply)
        tag = cols[0] if cols else ""
        for index, value in enumerate(cols[1:], start=1):
            fields["%s.%d" % (tag or "f", index)] = value
    except Exception:
        fields = {}
    path = _state_path(paths, channel, command)
    old = {}
    try:
        with io.open(path, encoding="utf-8") as handle:
            old = (json.load(handle) or {}).get("fields") or {}
    except (OSError, ValueError):
        old = {}
    changes = []
    for key, value in (fields or {}).items():
        before = old.get(key)
        if before == value:
            continue
        if before is None:
            changes.append("%s=%s（新）" % (key, value))
        else:
            changes.append("%s %s→%s" % (key, before, value))
    if not old:
        text = "首次（无上次可比）"
    elif not changes:
        text = "和上次一样"
    else:
        text = "；".join(changes[:5])
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps({"fields": fields or {}, "at": round(time.time(), 3)},
                                    ensure_ascii=False))
    except OSError:
        pass
    return {"text": text[:MAX_CHARS], "changed": changes, "fields": fields or {}}
