# -*- coding: utf-8 -*-
"""发送期间给补采/监听一个"让口"标记（N11 补：io.transact 这条路也要写）。

polls 已经在看 state/send.busy；listener 看 listen.pause。
这里统一：transact 期间写 send.busy + 请求 listener 让口，结束后都撤掉。

A（2026-11-29）：读方向改用**单一互斥** state/serial-read.lock ——
补采每拍也在抢同一把，谁抢到谁读，别再用两个标记互相等。
"""
import contextlib
import io
import os

from .serial_read import held as _read_held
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
    paths = {"runtime_root": str((cfg or {}).get("runtime_root") or ".")}
    _wait = float(os.environ.get("SB_READ_LOCK_WAIT") or 2.0)
    holder = _read_held(paths, wait_s=_wait)
    got = holder.__enter__()
    if got is False:
        # B30：没抢到读锁就不许发（以前"宁可发"= 没有互斥，会导致 ERR ARG）
        holder.__exit__(None, None, None)
        if marker:
            try:
                os.unlink(marker)
            except OSError:
                pass
        from .errors import BridgeError
        raise BridgeError("port_busy", "串口正被本插件的补采占用，这次没发出去。",
                          hint=["等 1~2 秒重试；或先关掉页面（webctl --action close）再发"])
    try:
        yield
    finally:
        try:
            holder.__exit__(None, None, None)
        except Exception as exc:
            swallow("send_marker.py:release-read", exc)
        if marker:
            try:
                os.unlink(marker)
            except OSError:
                pass
