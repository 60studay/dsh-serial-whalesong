# -*- coding: utf-8 -*-
"""新需求【2】（对面转的用户 01:45）：推断阈值调低，别硬猜，一有"懵"就直接扔给 AI。

三档（对面 02:50 写死的口径）
  · >= 0.90     采信：直接当推断结果，不发问
  · 0.50 ~ 0.90 标低置信 + **自动出问包**（让 AI 确认或纠正）
  · < 0.50      直接问（不给"猜"的结论，只给样本）

限额（防刷屏）
  · 同一个 sha256 只问一次
  · 每个通道每小时最多 3 次

为什么单独一个模块：阈值和账本要被 CLI、页面、以后的自动路径共用，
塞进 ask_ai 会把"怎么问"和"要不要问"混成一团。
"""
import hashlib
import io
import json
import os
import time

ACCEPT_MIN = 0.90
LOW_MIN = 0.50
PER_HOUR = 3
LEDGER = "ask-ledger.jsonl"


def _ledger_path(runtime_root):
    return os.path.join(str(runtime_root), "state", LEDGER)


def _rows(runtime_root):
    path = _ledger_path(runtime_root)
    if not os.path.isfile(path):
        return []
    out = []
    try:
        for line in io.open(path, encoding="utf-8"):
            if line.strip():
                out.append(json.loads(line))
    except Exception:
        return []
    return out


def sha_of(data):
    return hashlib.sha256(bytes(data or b"")).hexdigest()


def band(confidence):
    """置信度落在哪一档：accept / low / ask。"""
    try:
        value = float(confidence or 0)
    except (TypeError, ValueError):
        value = 0.0
    if value >= ACCEPT_MIN:
        return "accept"
    if value >= LOW_MIN:
        return "low"
    return "ask"


def why(band_name, confidence):
    value = float(confidence or 0)
    if band_name == "accept":
        return "置信 %.2f >= %.2f：直接采信，不打扰 AI" % (value, ACCEPT_MIN)
    if band_name == "low":
        return ("置信 %.2f 落在 %.2f~%.2f：**低置信**，自动出问包请 AI 确认或纠正"
                % (value, LOW_MIN, ACCEPT_MIN))
    return "置信 %.2f < %.2f：**不猜**，直接把样本交给 AI" % (value, LOW_MIN)


def decide(inferred, runtime_root, channel="", data=b""):
    """返回 {action, band, confidence, reason, ask_now, sha256}。

    action: accept / low / ask / skip（skip = 问过或超限额）
    """
    confidence = float((inferred or {}).get("confidence") or 0)
    name = band(confidence)
    sha = sha_of(data) if data else str((inferred or {}).get("sha256") or "")
    result = {"band": name, "confidence": round(confidence, 3),
              "reason": why(name, confidence), "sha256": sha,
              "action": name, "ask_now": name in ("low", "ask")}
    if name == "accept":
        result["ask_now"] = False
        return result
    # 限额：同 sha 只问一次；每通道每小时 <= 3 次
    rows = _rows(runtime_root)
    if sha and any(str(row.get("sha256") or "") == sha for row in rows):
        result.update({"action": "skip", "ask_now": False,
                       "reason": result["reason"] + "；这个样本已经问过（同 sha256），不重复问"})
        return result
    hour_ago = time.time() - 3600
    recent = [row for row in rows
              if str(row.get("channel") or "") == str(channel or "")
              and float(row.get("ts") or 0) >= hour_ago]
    if len(recent) >= PER_HOUR:
        result.update({"action": "skip", "ask_now": False,
                       "reason": result["reason"] + "；本通道这一小时已经问过 %d 次（上限 %d）"
                                 % (len(recent), PER_HOUR)})
    return result


def mark_asked(runtime_root, decision, channel="", scene=""):
    """记一笔"问过了"（供限额用）。"""
    path = _ledger_path(runtime_root)
    row = {"sha256": str((decision or {}).get("sha256") or ""),
           "channel": str(channel or ""), "scene": str(scene or ""),
           "confidence": float((decision or {}).get("confidence") or 0),
           "band": str((decision or {}).get("band") or ""),
           "ts": round(time.time(), 3)}
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with io.open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass
    return row
