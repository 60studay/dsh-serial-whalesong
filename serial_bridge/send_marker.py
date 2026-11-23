# -*- coding: utf-8 -*-
"""发送期间给补采/监听一个"让口"标记（N11 补：io.transact 这条路也要写）。

polls 已经在看 state/send.busy；listener 看 listen.pause。
这里统一：transact 期间写 send.busy + 请求 listener 让口，结束后都撤掉。
"""
import contextlib
import io
import os


def _path(cfg):
    root = str((cfg or {}).get("runtime_root") or ".")
    return os.path.join(root, "state", "send.busy")


@contextlib.contextmanager
def busy(cfg):
    marker = None
    paused = False
    try:
        marker = _path(cfg)
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        with io.open(marker, "w", encoding="utf-8") as handle:
            handle.write(str(os.getpid()))
    except OSError:
        marker = None
    try:
        from . import listener as _listener
        paused = bool(_listener.request_pause(str((cfg or {}).get("runtime_root") or "."),
                                              timeout=2.0))
    except Exception:
        paused = False
    try:
        yield
    finally:
        if paused:
            try:
                from . import listener as _listener2
                _listener2.release_pause(str((cfg or {}).get("runtime_root") or "."))
            except Exception:
                pass
        if marker:
            try:
                os.unlink(marker)
            except OSError:
                pass
