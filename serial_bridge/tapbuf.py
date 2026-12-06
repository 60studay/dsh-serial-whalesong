# -*- coding: utf-8 -*-
"""T3：不占口的旁观缓冲。

polls 每拍读到的**原始行**（含 $M/$P/E 回包）追加到 state/tap-<场景>.jsonl，
只保留最近 CAP 行。bridge.py tap --since-seq N / 页面 GET /tap 只读这个文件，
不打开串口、不发命令 —— 用户动车时 AI 也能"看现场"。
"""

import io
import json
import os
import re
import time

CAP = 2000


def _safe(scene):
    return re.sub(r"[^\w.-]+", "_", str(scene or "").strip())


def path(root, scene):
    safe = _safe(scene)
    if not root or not safe:
        return ""
    return os.path.join(str(root), "state", "tap-%s.jsonl" % safe)


def kind_of(line):
    """原始行的类型：E=补采计数 / P=位置 / M=姿态 / S=状态 / STATUS=OK/ERR / other。"""
    s = str(line or "").strip()
    for prefix, name in (("$P", "P"), ("$M", "M"), ("$S", "S"), ("E", "E")):
        if s.startswith(prefix):
            return name
    if s.startswith(("OK", "ERR")):
        return "STATUS"
    return "other"


def append(root, scene, text, cap=CAP):
    """把一段原始回包按行追加进缓冲；超过 CAP 行只留最后 CAP 行。"""
    target = path(root, scene)
    lines = [ln for ln in str(text or "").splitlines() if ln.strip()]
    if not target or not lines:
        return 0
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        ts = round(time.time(), 3)
        with io.open(target, "a", encoding="utf-8", newline="\n") as handle:
            for line in lines:
                handle.write(json.dumps({"ts": ts, "kind": kind_of(line), "line": line},
                                        ensure_ascii=False) + "\n")
        count = _count(target)
        if count > int(cap):
            _keep_tail(target, int(cap))
        return len(lines)
    except OSError:
        return 0


def _count(target):
    try:
        with io.open(target, encoding="utf-8") as handle:
            return sum(1 for _ in handle)
    except OSError:
        return 0


def _keep_tail(target, cap):
    try:
        with io.open(target, encoding="utf-8") as handle:
            rows = handle.readlines()
        with io.open(target, "w", encoding="utf-8", newline="\n") as handle:
            handle.writelines(rows[-cap:])
    except OSError:
        pass


def read(root, scene, since_seq=0, limit=200, cap=CAP):
    """读缓冲。seq = 缓冲内行号（从 0 开始）；缓冲被截断后编号会重排。"""
    target = path(root, scene)
    if not target or not os.path.isfile(target):
        return {"ok": True, "scene": scene, "lines": [], "next_seq": 0, "total": 0}
    try:
        with io.open(target, encoding="utf-8") as handle:
            rows = [json.loads(line) for line in handle if line.strip()]
    except (OSError, ValueError):
        return {"ok": True, "scene": scene, "lines": [], "next_seq": 0, "total": 0}
    start = max(0, int(since_seq or 0))
    picked = rows[start:]
    limit = max(1, min(200, int(limit or 200)))
    picked = picked[-limit:]
    out = []
    for index, row in enumerate(picked):
        out.append({"seq": start + index, "ts": row.get("ts"),
                    "kind": row.get("kind") or kind_of(row.get("line")),
                    "line": row.get("line") or ""})
    return {"ok": True, "scene": scene, "lines": out,
            "next_seq": start + len(picked), "total": len(rows)}
