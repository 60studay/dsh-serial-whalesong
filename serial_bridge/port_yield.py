# -*- coding: utf-8 -*-
"""发送期间给补采一个"让口"标记（polls 看到 state/send.busy 就跳过这一拍）。"""
import contextlib
from .swallow import swallow
import io
import os


@contextlib.contextmanager
def guard(paths, wait_s=0.6):
    marker = None
    try:
        root = str((paths or {}).get("runtime_root") or ".")
        marker = os.path.join(root, "state", "send.busy")
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        with io.open(marker, "w", encoding="utf-8") as handle:
            handle.write("1")
    except OSError:
        marker = None
    # N7：先向页面/监听发"让口请求"（跨进程标记），再等它真的放开
    root = str((paths or {}).get("runtime_root") or ".")
    requested = False
    try:
        from . import listener as _listener
        requested = _listener.request_pause(root, timeout=2.0)
    except Exception:
        requested = False
    # 让 polls 看到标记后结束当前那一拍、把句柄放掉，再往下走
    if wait_s:
        import time as _t
        _t.sleep(float(wait_s))
    try:
        yield
    finally:
        if requested:
            try:
                from . import listener as _listener2
                _listener2.release_pause(root)
            except Exception as exc:  swallow("port_yield.py:38", exc)
        if marker:
            try:
                os.unlink(marker)
            except OSError:
                pass
