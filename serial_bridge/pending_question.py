# -*- coding: utf-8 -*-
"""待回答的问题（16:45 B1）：解析不出用哪个口时，**问人一次**，然后停下来等。

## 规矩（测试方定的）

- 只问一次、等 10 秒；到 0 不报错 → 变成「❓ 等你回答」，人随时回一句都能接上
- 页面要能看见倒计时，还能点「再等等」（+30 秒）
- **不做关键词表**：人回什么都进 notes，由 AI 读原文判断
- 清账：AI 判断出答案后调用时传 com，并把 pending 清掉
"""

import io
import json
import os
import time

NAME = "pending-question.json"
DEFAULT_WAIT_S = 10
EXTEND_S = 30


def _path(runtime_root):
    return os.path.join(runtime_root, "state", NAME)


def _write(payload, runtime_root):
    path = _path(runtime_root)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        return True
    except OSError:
        return False


def ask(runtime_root, question, options, evidence=None, scene="", wait_s=None):
    payload = {
        "question": str(question or "").strip(),
        "options": [str(item) for item in (options or [])],
        "evidence": evidence or {},
        "scene": str(scene or ""),
        "asked_at": round(time.time(), 3),
        "expires_in": int(wait_s if wait_s is not None else DEFAULT_WAIT_S),
    }
    _write(payload, runtime_root)
    return payload


def current(runtime_root):
    """读当前问题；超时也照旧返回（`expired=true`，页面据此变成「❓」）。"""
    try:
        with io.open(_path(runtime_root), encoding="utf-8-sig") as handle:
            payload = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict) or not payload.get("question"):
        return None
    asked = float(payload.get("asked_at") or 0)
    left = int(payload.get("expires_in") or DEFAULT_WAIT_S) - int(time.time() - asked)
    payload["seconds_left"] = max(0, left)
    payload["expired"] = left <= 0
    return payload


def extend(runtime_root, seconds=None):
    """「再等等」：把截止时间往后推（默认 +30 秒）。"""
    payload = current(runtime_root)
    if not payload:
        return None
    add = int(seconds if seconds is not None else EXTEND_S)
    payload["asked_at"] = round(time.time(), 3)
    payload["expires_in"] = int(payload.get("expires_in") or DEFAULT_WAIT_S) + add
    payload.pop("seconds_left", None)
    payload.pop("expired", None)
    _write(payload, runtime_root)
    return payload


def clear(runtime_root):
    try:
        os.remove(_path(runtime_root))
        return True
    except OSError:
        return False
