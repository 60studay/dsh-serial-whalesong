# -*- coding: utf-8 -*-
"""保活句柄（keep）：从 io.py 拆出来，给 B60 常驻会话/发送路径共用。

规矩没变：
- keep_port_s 秒内复用同一个句柄，到点看门狗一定关（不续命也放）
- locks/<device>.keep.json 是跨进程"这个口是自家网页保活"的标记，
  别人撞到 port_busy 可以据此等一会儿（wait_kept_port）
"""

import json
import os
import threading
import time

from .swallow import swallow

_KEEP = {"ser": None, "device": "", "baud": 0, "until": 0.0, "thread": None}
_keep_lock = threading.Lock()
KEEP_DEFAULT_S = 3.0
def _keep_seconds(cfg):
    try:
        return float((cfg or {}).get("keep_port_s") or 0.0)
    except (TypeError, ValueError):
        return 0.0
def _keep_marker_path(cfg, device):
    """保活标记文件：让**别的进程**知道"这个口是我家网页保活着的，几秒后自己放"。
    没有它的话，别人撞到 port_busy 会把自家网页当成"外部程序占用"（1.47 那类误报），
    而且只能硬失败。有了它就能"等一下再开"。
    """
    root = str((cfg or {}).get("_runtime_root") or "")
    if not root:
        try:
            from .locking import _default_runtime_root
            root = _default_runtime_root()
        except Exception:
            return ""
    safe = "".join(ch if (ch.isalnum() or ch in "-_.") else "_" for ch in str(device or ""))
    return os.path.join(root, "locks", "%s.keep.json" % (safe or "unknown"))
def _keep_marker_write(cfg, device, baud, until):
    path = _keep_marker_path(cfg, device)
    if not path:
        return
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"pid": os.getpid(), "device": device, "baud": baud,
                       "until": until}, handle, ensure_ascii=False)
    except OSError:
        pass
def _keep_marker_clear(cfg, device):
    path = _keep_marker_path(cfg, device)
    if not path:
        return
    try:
        os.unlink(path)
    except OSError:
        pass
def wait_kept_port(cfg, device, max_s=3.5):
    """别人要口、撞到 port_busy 时：若是**自家网页的保活**在占着，就等它放。
    返回 True 表示"等它放开了，可以重试打开"。没有标记/标记是死的 → False（照常报错）。
    """
    path = _keep_marker_path(cfg, device)
    if not path or not os.path.exists(path):
        return False
    try:
        with open(path, encoding="utf-8-sig") as handle:
            info = json.load(handle)
    except (OSError, ValueError):
        return False
    try:
        from .locking import _pid_alive
        if not _pid_alive(info.get("pid")):
            _keep_marker_clear(cfg, device)
            return False
    except Exception as exc:
        swallow("io.py:101", exc)
    budget = float(max_s)
    deadline = (cfg or {}).get("_deadline")
    if deadline:
        budget = min(budget, max(0.0, float(deadline) - time.time()))
    waited = 0.0
    while waited < budget:
        if not os.path.exists(path):
            return True
        time.sleep(0.1)
        waited += 0.1
    return not os.path.exists(path)
def _keep_drop_locked():
    ser = _KEEP["ser"]
    device = _KEEP["device"]
    _KEEP["ser"] = None
    _KEEP["until"] = 0.0
    if ser is not None:
        try:
            ser.close()
        except Exception as exc:
            swallow("io.py:124", exc)
    if device:
        _keep_marker_clear(None, device)
def _keep_take(cfg, device, baud):
    """有同口同波特率的保活句柄就拿去用；否则返回 None（照常新开）。"""
    if _keep_seconds(cfg) <= 0:
        return None
    with _keep_lock:
        ser = _KEEP["ser"]
        if ser is None:
            return None
        same = (_KEEP["device"] == str(device or "")
                and int(_KEEP["baud"] or 0) == int(baud or 0))
        if not same:
            _keep_drop_locked()          # 换了口/波特率：旧的先放掉
            return None
        _KEEP["ser"] = None              # 交出去用，看门狗别再管它
        _KEEP["until"] = 0.0
        _keep_marker_clear(cfg, _KEEP["device"])
        return ser
def _keep_put(cfg, device, baud, ser):
    """用完别关，交给看门狗保活 keep 秒。返回 True 表示"接管了，别关"。"""
    seconds = _keep_seconds(cfg)
    if seconds <= 0 or ser is None:
        return False
    with _keep_lock:
        old = _KEEP["ser"]
        if old is not None and old is not ser:
            try:
                old.close()
            except Exception as exc:
                swallow("io.py:159", exc)
        _KEEP["ser"] = ser
        _KEEP["device"] = str(device or "")
        _KEEP["baud"] = int(baud or 0)
        _KEEP["until"] = time.time() + seconds
        _keep_marker_write(cfg, _KEEP["device"], _KEEP["baud"], _KEEP["until"])
        if _KEEP["thread"] is None:
            thread = threading.Thread(target=_keep_watchdog, name="keep-port", daemon=True)
            _KEEP["thread"] = thread
            thread.start()
    return True

def _keep_watchdog():
    """到点就关句柄（不续命一定放）。句柄被拿走用的时候自己退出，下轮再起。"""
    while True:
        time.sleep(0.1)
        with _keep_lock:
            if _KEEP["ser"] is None:
                _KEEP["thread"] = None
                return
            if time.time() < _KEEP["until"]:
                continue
            _keep_drop_locked()
            _KEEP["thread"] = None
            return

def release_kept_port():
    """把本进程里保活着的口立刻放掉（页面切模式/关闭时用）。"""
    with _keep_lock:
        _keep_drop_locked()
