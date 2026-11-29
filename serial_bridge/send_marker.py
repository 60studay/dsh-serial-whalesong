# -*- coding: utf-8 -*-
"""发送期间给补采/监听一个"让口"标记（N11 补：io.transact 这条路也要写）。

polls 已经在看 state/send.busy；listener 看 listen.pause。
这里统一：transact 期间写 send.busy + 请求 listener 让口，结束后都撤掉。
"""
import contextlib
import io
import os

from .swallow import swallow


def _path(cfg):
    root = str((cfg or {}).get("runtime_root") or ".")
    return os.path.join(root, "state", "send.busy")


@contextlib.contextmanager
def busy(cfg):
    marker = None
    try:
        marker = _path(cfg)
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        with io.open(marker, "w", encoding="utf-8") as handle:
            handle.write(str(os.getpid()))
    except OSError:
        marker = None
    # B30：等补采把"正在读"的那一拍做完再发，否则手动命令的回包会被补采读走
    try:
        import time as _time
        idle = os.path.join(str((cfg or {}).get("runtime_root") or "."),
                            "state", "polls-sampling")
        deadline = _time.time() + 2.2
        while os.path.isfile(idle) and _time.time() < deadline:
            _time.sleep(0.02)
    except Exception as exc:
        swallow("send_marker.py:idle-wait", exc)
    try:
        yield
    finally:
        if marker:
            try:
                os.unlink(marker)
            except OSError:
                pass
