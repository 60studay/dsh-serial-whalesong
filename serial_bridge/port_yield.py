# -*- coding: utf-8 -*-
"""发送期间给补采一个"让口"标记（polls 看到 state/send.busy 就跳过这一拍）。"""
import contextlib
import io
import os


@contextlib.contextmanager
def guard(paths):
    marker = None
    try:
        root = str((paths or {}).get("runtime_root") or ".")
        marker = os.path.join(root, "state", "send.busy")
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        with io.open(marker, "w", encoding="utf-8") as handle:
            handle.write("1")
    except OSError:
        marker = None
    try:
        yield
    finally:
        if marker:
            try:
                os.unlink(marker)
            except OSError:
                pass
