# -*- coding: utf-8 -*-
"""从 io.py 纯搬运出来的端口小工具（_flush_tx）。逻辑未改。"""
import time as _time

from .swallow import swallow


def _flush_tx(ser, cfg):
    """等 TX 真的发完（pyserial 的 flush **就是等发送完成**，不是清缓冲）。

    ⚠️ 别当成没用删掉：`ser.write()` 只是把字节交给驱动， 紧接着 `close()` 会把还没上线的字节一起丢掉 —— 这就是"偶尔少一条/半条"的根。
    """
    target = ser if hasattr(ser, "flush") else getattr(ser, "transport", None)
    try:
        if target is not None and hasattr(target, "flush"):
            target.flush()
        else:
            swallow("io.py:655:no-flush", None)
    except Exception as exc:
        swallow("io.py:655", exc)
    try:
        import time as _time
        if not cfg.get("_skip_flush_wait"):
            _time.sleep(0.01)      # 给驱动一点时间把最后几个字节推出去
    except Exception as exc:
        swallow("io.py:667", exc)
