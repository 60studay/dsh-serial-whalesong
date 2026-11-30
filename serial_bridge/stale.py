# -*- coding: utf-8 -*-
"""B51：清掉"写标记的进程已经死了"的陈旧文件。

涉及：state/serial-read.lock、state/polls-sampling、state/send.busy
判据是 **pid 还活着吗**（platform_probe），不是时间；时间只用于没有 pid 的旧文件。
"""
import io
import json
import os
import time

FILES = ("serial-read.lock", "polls-sampling", "send.busy")
MAX_AGE_S = 30.0


def _pid_of(path):
    try:
        with io.open(path, encoding="utf-8") as handle:
            text = handle.read().strip()
        if text.startswith("{"):
            return int((json.loads(text) or {}).get("pid") or 0)
        return int(text)
    except (OSError, ValueError):
        return 0


def cleanup(paths, log=None):
    """删掉"pid 已死"或"没有 pid 且很旧"的标记；返回删掉的文件名列表。"""
    root = str((paths or {}).get("runtime_root") or ".")
    state = os.path.join(root, "state")
    removed = []
    try:
        from .platform_probe import is_pid_alive
    except Exception:
        return removed
    for name in FILES:
        path = os.path.join(state, name)
        if not os.path.isfile(path):
            continue
        pid = _pid_of(path)
        alive = is_pid_alive(pid) if pid else None
        stale = False
        if alive is False:
            stale = True
        elif alive is None:
            try:
                stale = (time.time() - os.path.getmtime(path)) > MAX_AGE_S
            except OSError:
                stale = False
        if stale:
            try:
                os.unlink(path)
                removed.append(name)
            except OSError:
                continue
    if removed and log:
        try:
            log("清掉陈旧标记：%s" % "、".join(removed))
        except Exception:
            pass
    return removed
