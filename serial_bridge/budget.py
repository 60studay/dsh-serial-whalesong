# -*- coding: utf-8 -*-
"""B：上下文保护三条（对面 00:05 派工 B）。

① 单次返回给 AI 的正文 <= 800 字符（超了必须抽帧，不许截半）
② 单次会话累计 <= 20K 字符；超了只给文件路径 + 行号区间
③ 不存在"自动连续读进上下文"的路径：周期性抓取一律落文件
"""
import io
import json
import os
import time

CAP_CHARS = 800
SESSION_CAP = 20000

BUDGET_FILE = "read-budget.json"


def _path(runtime_root):
    return os.path.join(str(runtime_root or "."), "state", BUDGET_FILE)


def _load(runtime_root, session):
    path = _path(runtime_root)
    try:
        with io.open(path, encoding="utf-8") as handle:
            data = json.load(handle) or {}
    except (OSError, ValueError):
        data = {}
    if str(data.get("session")) != str(session):
        data = {"session": str(session), "used": 0, "since": round(time.time(), 3)}
    return data


def _save(runtime_root, data):
    path = _path(runtime_root)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False)
    except OSError:
        pass


def remaining(runtime_root, session=""):
    data = _load(runtime_root, session)
    return max(0, SESSION_CAP - int(data.get("used") or 0))


def allow(text, runtime_root, session="", file_path="", line_range="", ref=""):
    """按预算决定能不能把正文给 AI。

    返回 {"text": 给 AI 的正文（可能被抽帧）, "note": 说明, "file": 路径, "blocked": bool}
    · 单次 > CAP_CHARS -> 抽帧（首尾 + 中间少量），并写明省了多少
    · 会话累计超 20K -> 不再给正文，只给路径 + 行号区间
    """
    text = str(text or "")
    data = _load(runtime_root, session)
    used = int(data.get("used") or 0)
    if used + len(text) > SESSION_CAP:
        _save(runtime_root, dict(data, blocked_at=round(time.time(), 3)))
        return {"text": "", "blocked": True, "file": str(file_path or ""),
                "lines": str(line_range or ""),
                "note": "本次会话已用 %d/%d 字符，不再给正文；看文件：%s（%s）"
                        % (used, SESSION_CAP, file_path or "?", line_range or "全部"),
                "ref": str(ref or "")}
    if len(text) <= CAP_CHARS:
        _save(runtime_root, dict(data, used=used + len(text)))
        return {"text": text, "blocked": False, "note": "", "file": str(file_path or "")}

    rows = text.splitlines()
    keep = max(2, CAP_CHARS // 40)
    head = rows[:keep]
    tail = rows[-keep:]
    body = "\n".join(head + ["…（省 %d 行，原文见 %s）" % (max(0, len(rows) - len(head) - len(tail)),
                                                    file_path or "文件")] + tail)
    if len(body) > CAP_CHARS:
        body = body[:CAP_CHARS]
    _save(runtime_root, dict(data, used=used + len(body)))
    return {"text": body, "blocked": False, "file": str(file_path or ""),
            "note": "正文 %d 字符超过单次上限 %d，已抽帧（省 %d 行）"
                    % (len(text), CAP_CHARS, max(0, len(rows) - len(head) - len(tail))),
            "ref": str(ref or "")}
