# -*- coding: utf-8 -*-
"""从 io.py 纯搬运出来的端口小工具（_flush_tx）。逻辑未改。"""
import time
import time as _time

from .errors import BridgeError
from .io import _keep_take, _yield_session_once, open_port, wait_kept_port
from .swallow import swallow


def _flush_tx(ser, cfg):
    """等 TX 真的发完（pyserial 的 flush **就是等发送完成**，不是清缓冲）。

    ⚠️ 别当成没用删掉：`ser.write()` 只是把字节交给驱动， 紧接着 `close()` 会把还没上线的字节一起丢掉 —— 这就是"偶尔少一条/半条"的根。
    """
    target = ser if hasattr(ser, "flush") else getattr(ser, "transport", None)
    if target is not None and hasattr(target, "flush"):
        import threading as _threading
        done = _threading.Event()

        def _do_flush():
            try:
                target.flush()
            except Exception as exc:
                swallow("io.py:655", exc)
            finally:
                done.set()

        _threading.Thread(target=_do_flush, name="flush-tx", daemon=True).start()
        if not done.wait(0.2):
            swallow("io_port.py:flush-timeout", None)   # 超时就放手，别卡住整条链路
    else:
        swallow("io.py:655:no-flush", None)
    try:
        import time as _time
        if not cfg.get("_skip_flush_wait"):
            _time.sleep(0.01)      # 给驱动一点时间把最后几个字节推出去
    except Exception as exc:
        swallow("io.py:667", exc)

def _open_with_retry(cfg, device, baud=None, attempts=3, gap_s=0.25,
                     may_yield=False):
    """打开连接，遇到"被占用"时短暂重试。

    为什么需要：同一个口可能被另一个客户端瞬间占用——最常见的是网页的
    定时发送线程刚好在开关口，或者用户的串口助手刚点开一下。
    这种瞬时冲突重试几次就过去了，直接报错反而像"插件坏了"。
    真被长期占用时三次都失败再报，文案仍是"被占用 + 该关掉谁"。

    `may_yield=True` 时（只在真正要写字节的路径上传）：第一次 `port_busy`
    先请自家会话让位，让开就**立刻**重试（不睡那 250ms）。
    `drain` 这条只给**手动「读一次」**用（页面轮询不走它），所以也让位：
    人点了按钮就是"别人要口"，会话该让。
    """
    last = None
    deadline = cfg.get("_deadline")          # 14:25 ③：单次 send 的总预算
    yielded = False
    for index in range(max(1, attempts)):
        if deadline and time.time() >= deadline:
            from .errors import BridgeError as _BE
            raise _BE("deadline_exceeded", "opening %s timed out (send budget exhausted)." % device,
                      hint=["try another port", "another program may be holding it"],
                      detail="step=open")
        try:
            _t_open = time.time()
            _kept = _keep_take(cfg, device, baud)
            cfg["_opened_kind"] = "reused" if _kept is not None else "opened"
            _ser = _kept if _kept is not None else open_port(cfg, device, baud)
            try:  # A-③：打开端口这件事本身也记一行（heartbeat 慢条就看得见了）
                from . import send_tx as _st_hb
                _st_hb.heartbeat(cfg, why=str(cfg.get("_reason") or ""),
                                 ms=(time.time() - _t_open) * 1000.0, ok=True)
            except Exception:
                pass
            return _ser
        except BridgeError as exc:
            cfg["_opened_kind"] = "failed"   # 显式三态：reused / opened / failed
            if exc.kind != "port_busy":
                raise
            last = exc
            if may_yield and not yielded:
                yielded = True
                if _yield_session_once(cfg, device):
                    continue                 # 让开了就立刻再开一次，不睡
            if may_yield and wait_kept_port(cfg, device):
                continue
            from .registry import sibling_owner
            sibling = sibling_owner(cfg, device) if may_yield else None
            if sibling:
                try:
                    from . import listener as _listener
                    root = str((cfg or {}).get("runtime_root") or ".")
                    _listener.request_pause(root, timeout=2.0)
                except Exception as exc:
                    swallow("io.py:341", exc)
                time.sleep(0.05)
                continue
            if index < attempts - 1:
                time.sleep(min(gap_s, max(0.0, (deadline - time.time())) if deadline else gap_s))
    raise last
