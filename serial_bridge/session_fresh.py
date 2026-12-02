# -*- coding: utf-8 -*-
"""判断"会话进程是不是在旧代码上跑"（改了代码就别复用旧会话）。

会话实例文件里有 "started"（epoch 秒）；把它和 serial_bridge/*.py 的最新 mtime 比，
源码更新 -> 视为过期。
"""
import os


def _root():
    return os.path.dirname(os.path.abspath(__file__))


def newest_source_mtime():
    root = _root()
    newest = 0.0
    try:
        for name in os.listdir(root):
            if name.endswith(".py"):
                newest = max(newest, os.path.getmtime(os.path.join(root, name)))
    except OSError:
        pass
    return newest


def is_stale(info):
    """会话是旧代码起的 -> True。"""
    try:
        started = float((info or {}).get("started") or (info or {}).get("started_at") or 0)
    except (TypeError, ValueError):
        return False
    if not started:
        return False
    return newest_source_mtime() > started + 0.5
