# -*- coding: utf-8 -*-
"""R6：被吞掉的异常要留痕。

为什么：2026-11-28 之前踩的坑（forget_surface_cache 的 NameError、state 里的
"'list' object has no attribute 'get'"、S5 的 note 被空值覆盖）全是被 except/pass
悄悄吞掉的 —— 现象是"看着改好了，其实没生效"。

用法：`except Exception as exc: swallow("state.py:123", exc)`
行为不变（照旧不抛），只做两件事：进程内计数 + 写 state/swallow-audit-<日期>.jsonl。
"""
import io
import json
import os
import time

_COUNTS = {}


def _path(runtime_root):
    day = time.strftime("%Y-%m-%d")
    return os.path.join(str(runtime_root or "."), "state",
                        "swallow-audit-%s.jsonl" % day)


def _root():
    env = os.environ.get("SERIAL_BRIDGE_RUNTIME_DIR")
    if env:
        return env
    log_root = os.environ.get("SERIAL_BRIDGE_LOG_DIR")
    if not log_root:
        log_root = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "logs")
    return os.path.join(log_root, ".runtime")


def swallow(where, exc):
    """记一笔"这里吞了个异常"。绝不抛（它自己再抛就等于没修）。"""
    key = str(where or "?")
    _COUNTS[key] = _COUNTS.get(key, 0) + 1
    try:
        path = _path(_root())
        os.makedirs(os.path.dirname(path), exist_ok=True)
        row = {"ts": round(time.time(), 3), "where": key,
               "type": type(exc).__name__ if exc is not None else "",
               "message": str(exc)[:200] if exc is not None else "",
               "count": _COUNTS[key], "pid": os.getpid()}
        with io.open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        return


def counts():
    return dict(_COUNTS)
