# -*- coding: utf-8 -*-
"""等待接管（1.90）：等**别的程序**松手，一松就立刻接管。

## 为什么不是"强占"

串口是独占的：别人开着，我们打不开。抢（反复 open）只会两边都失败，
而且占用者可能是烧录工具——把它弄死可能砖机。所以这里只做一件事：
**按小间隔重试打开，抢到就停，最多成功一次**。

## 硬边界（测试方 12:55 定的，别放宽）

| 规则 | 为什么 |
|---|---|
| **上限 30 秒** | 用户得知道多久放弃；超时明确说"没松手" |
| **抢到就停** | 对方也在重连时会互抢 → 我们成功一次立刻退出，不继续轮询 |
| **不杀进程** | 拿不到进程名；而且可能是烧录工具 |
| **最多一个等待者** | 页面点两次不该开两条等待线程 |

## 与 1.93 的关系

接管成功后**第一次发送仍然要走 `open_settle_ms`**（DTR 复位脉冲），
这个在 `transport.open()` 里已处理，这里不用重复。
"""

import threading
import time

from . import io as serial_io
from .swallow import swallow
from .errors import BridgeError

DEFAULT_TIMEOUT_S = 30.0
DEFAULT_POLL_S = 0.35

_lock = threading.Lock()
_state = {"running": False, "started_at": 0.0, "device": "", "deadline": 0.0}


def status():
    """给状态接口用：现在有没有人在等、还要等多久。"""
    with _lock:
        if not _state["running"]:
            return {"waiting": False}
        return {
            "waiting": True,
            "device": _state["device"],
            "seconds_left": max(0, int(_state["deadline"] - time.time())),
        }


def wait_for_port(cfg, device, timeout_s=DEFAULT_TIMEOUT_S, poll_s=DEFAULT_POLL_S,
                  probe=None):
    """等这个口松手。返回 dict：

    `ok=True`：已能打开（`waited_ms`、`attempts`）
    `ok=False`：超时（`reason="timeout"`）或已被取消（`reason="busy"`）

    `probe` 是给自检注入的假"试开一次"函数，签名 `probe() -> bool`。
    """
    timeout_s = max(1.0, float(timeout_s or DEFAULT_TIMEOUT_S))
    poll_s = max(0.1, float(poll_s or DEFAULT_POLL_S))
    try_open = probe or (lambda: _can_open(cfg, device))

    with _lock:
        if _state["running"]:
            return {"ok": False, "reason": "busy",
                    "message": "已经有一个等待在跑，这次没重复开。"}
        _state.update({"running": True, "started_at": time.time(),
                       "device": device, "deadline": time.time() + timeout_s})
    started = time.time()
    attempts = 0
    try:
        while True:
            attempts += 1
            if try_open():
                return {"ok": True, "waited_ms": int((time.time() - started) * 1000),
                        "attempts": attempts, "device": device}
            if time.time() - started >= timeout_s:
                return {"ok": False, "reason": "timeout",
                        "waited_ms": int((time.time() - started) * 1000),
                        "attempts": attempts, "device": device,
                        "message": "%d 秒内对方没松手" % int(timeout_s)}
            time.sleep(poll_s)
    finally:
        with _lock:
            _state.update({"running": False, "device": "", "deadline": 0.0})


def _can_open(cfg, device):
    """试开一次（开了就立刻关）。打不开返回 False，不抛。"""
    try:
        transport = serial_io.open_port(cfg, device)
    except BridgeError:
        return False
    except Exception:
        return False
    try:
        transport.close()
    except Exception as exc:  swallow("waiter.py:98", exc)
    return True
