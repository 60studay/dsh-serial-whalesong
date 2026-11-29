# -*- coding: utf-8 -*-
"""按「物理端口」的跨进程互斥锁。

## 为什么需要它

两个 AI（或网页 + 管家 + CLI）同时用同一个串口时，**不是"慢一点"，是串包**：

    A 发 ?  → 拿到 'ERR CMD (H for help)'   ← 那是 B 的 P 的回复
    B 发 P  → 回包是空的

`io.py` 原来的 `_open_with_retry` 只是"打不开就重试 3 次"，
解决不了"另一个进程已经打开、正在读"的情况。
`watch_loop.port_lock` 是**进程内**锁，跨进程无效。

## 锁挂在物理端口上，不是场景上

    蓝牙AT 场景   → match CH340 → COM7
    Modbus 场景   → match CH340 → COM7     ← 两个场景抢同一把锁才叫互斥

所以 key 是**解析后的设备名**（COM7 / /dev/ttyUSB0），不是场景名。

## 三个必须处理的坑

1. **跨平台**：用"原子创建文件"（O_CREAT|O_EXCL），Windows/POSIX 行为一致，
   不依赖 msvcrt/fcntl。
2. **陈旧锁自愈**：进程被 kill 时锁文件会留下。
   靠**时间**判死（默认 30 秒），**不用 `os.kill(pid, 0)`**——Windows 上那是"杀进程"。
3. **释放可靠**：一律走上下文管理器，`finally` 里删锁。
"""

import json
import uuid
import os
import socket
import time

from .swallow import swallow
from .errors import BridgeError

# 等多久放弃（命令最长也就几秒）
LOCK_TIMEOUT_S = 2.5
# 锁文件超过这么久一定认为是死的（崩溃残留）
LOCK_STALE_S = 30.0
# 轮询间隔
POLL_S = 0.05
# R3：租约时长（持有方靠心跳续期；过期才允许别人偷）
LEASE_S = 10.0
# R3：心跳间隔
HEARTBEAT_S = 2.0


def _default_runtime_root():
    """和 cli.default_log_root 保持同一套约定：<插件>/logs/.runtime。"""
    env = os.environ.get("SERIAL_BRIDGE_RUNTIME_DIR")
    if env:
        return env
    log_root = os.environ.get("SERIAL_BRIDGE_LOG_DIR")
    if not log_root:
        log_root = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "logs")
    return os.path.join(log_root, ".runtime")


def _safe_name(text):
    out = []
    for ch in str(text or ""):
        out.append(ch if (ch.isalnum() or ch in "-_.") else "_")
    return "".join(out) or "unknown"


def lock_path(device, runtime_root=None):
    root = runtime_root or _default_runtime_root()
    return os.path.join(root, "locks", "%s.lock" % _safe_name(device))


def read_lock(device, runtime_root=None):
    """读锁文件内容（拿不到就当没有）。返回 dict 或 None。"""
    path = lock_path(device, runtime_root)
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return None


def _lock_age(path):
    try:
        return time.time() - os.path.getmtime(path)
    except OSError:
        return 0.0


def is_stale(path):
    """锁是不是死的。

    只看时间：进程被 kill、断电、蓝屏都会留下锁文件，
    而"pid 还在不在"在 Windows 上没法安全地问（os.kill 会真的杀进程）。
    30 秒足够长——最长的一次 transact 也就 2~3 秒。
    """
    data = {}
    try:
        with open(path, encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        data = {}
    if isinstance(data, dict) and data.get("expires_at"):
        return time.time() > float(data.get("expires_at") or 0)
    return _lock_age(path) > LOCK_STALE_S


def _try_create(path, payload):
    """原子创建锁文件。成功返回 fd，已存在抛 FileExistsError。"""
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        os.write(fd, json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    except Exception:
        os.close(fd)
        raise
    return fd


def _pid_alive(pid):
    """这个 pid 还活着吗（Windows 专用，查不到就当活着 —— 宁可保守）。

    为什么要这条：进程被强杀时锁文件会留下来（里面还写着那个死 pid）。
    以前只按"文件多久没动"判存活，于是一个刚被杀的进程能把口锁住好几分钟，
    用户看到的是"明明没人在用却说被占用"（1.91 复现时踩到）。
    """
    try:
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return False
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    except Exception:
        return True


def acquire(device, runtime_root=None, timeout_s=None, stale_s=None):
    """拿锁。成功返回 (path, fd)；拿不到抛 BridgeError(port_busy)。"""
    timeout_s = LOCK_TIMEOUT_S if timeout_s is None else float(timeout_s)
    stale_s = LOCK_STALE_S if stale_s is None else float(stale_s)
    path = lock_path(device, runtime_root)
    os.makedirs(os.path.dirname(path), exist_ok=True)

    token = uuid.uuid4().hex
    payload = {
        "device": device,
        "pid": os.getpid(),
        "host": socket.gethostname(),
        "ts": time.time(),
        "token": token,                       # R3：归属凭证
        "expires_at": time.time() + LEASE_S,  # R3：租约（心跳续期）
    }
    started = time.time()
    stole = False
    while True:
        try:
            return path, _try_create(path, payload)
        except FileExistsError:
            # 1.91：锁里的 pid 已经不在了 → 立刻算死锁，直接偷（不必等 stale_s 超时）
            try:
                # utf-8-sig：锁文件可能被别的工具写成带 BOM 的（PowerShell 默认），
                # 用 utf-8 读会 UnicodeDecodeError → 死锁判不出来（实测踩过）
                with open(path, encoding="utf-8-sig") as handle:
                    payload_old = json.load(handle)
                # N11③-2：文件已经标了"已释放"（active=false / released_at）→ 不是占用
                if payload_old.get("active") is False or payload_old.get("released_at"):
                    os.remove(path)
                    continue
                old_pid = payload_old.get("pid")
                # N11③-3：pid 是自己 -> 自己上一次的残留（异常退出没删干净）
                if old_pid and int(old_pid) == os.getpid() and _lock_age(path) > 1.0:
                    os.remove(path)
                    continue
                # N11③-4：pid 已经不在了 -> 死锁
                if not _pid_alive(old_pid):
                    os.remove(path)
                    continue
            except Exception as exc:
                swallow("locking.py:183", exc)
            # R3：租约过期 -> 可以偷（并且记 audit）
            try:
                with open(path, encoding="utf-8-sig") as handle:
                    _old = json.load(handle)
            except (OSError, ValueError):
                _old = {}
            if isinstance(_old, dict) and _old.get("expires_at"):
                # 新格式锁：**只看租约**（心跳会续期），mtime 不再参与判活
                if time.time() > float(_old.get("expires_at") or 0):
                    _audit(path, device, _old, "lease_expired")
                    try:
                        os.remove(path)
                        stole = True
                    except OSError:
                        pass
                    continue
            # 旧格式锁（没有 expires_at）：退回"文件太老"判死
            elif _lock_age(path) > stale_s:
                _audit(path, device, _old if isinstance(_old, dict) else {}, "mtime_stale")
                try:
                    os.remove(path)
                    stole = True
                except OSError:
                    pass
                continue
            if time.time() - started >= timeout_s:
                holder = read_lock(device, runtime_root) or {}
                # L1 步骤 3：占口报错要说清"谁 / 用途 / 多久 / 怎么办"
                try:
                    from . import diag
                    message, hint = diag.busy_report(device, runtime_root, holder, timeout_s,
                                                extra_hints=[
                                                    "if it is a crash leftover, delete %s and retry" % path])
                except Exception:
                    message = "%s 正被另一个调用占用（已等 %.1f 秒）" % (device, timeout_s)
                    hint = ["retry in a few seconds, or let the other side finish",
                            "if it is a crash leftover, delete %s and retry" % path]
                raise BridgeError("port_busy", message, hint=hint)
            time.sleep(POLL_S)


def release(path, fd, runtime_root=None, token=None):
    """释放：停心跳、关 fd、删文件。

    R3：给了 token 就先读回来比对 —— 不匹配说明锁已经换人了，**不能删**。
    """
    stop_heartbeat(path)
    try:
        if fd is not None:
            os.close(fd)
    except OSError:
        pass
    if token is not None:
        try:
            with open(path, encoding="utf-8-sig") as handle:
                current = json.load(handle)
        except (OSError, ValueError):
            return
        if isinstance(current, dict) and current.get("token") != token:
            return          # 不是我的锁，不删
    else:
        # R3 补：不带 token 的裸释放（旧调用）仍照旧删，但要留痕 ——
        # 将来有人漏传 token，能从 audit 里看出来，而不是无声串包。
        if os.path.isfile(path):
            _audit(path, "", read_lock(_device_of(path)) or {},
                   "release_without_token")
    try:
        os.remove(path)
    except OSError:
        pass


def _device_of(path):
    try:
        with open(path, encoding="utf-8-sig") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return str(data.get("device") or "")
    except (OSError, ValueError):
        pass
    return ""


_HEARTBEATS = {}


def _audit(path, device, old, reason):
    """R3：偷锁要留痕（谁被偷、为什么）。"""
    try:
        root = os.path.dirname(os.path.dirname(path))
        folder = os.path.join(root, "state")
        os.makedirs(folder, exist_ok=True)
        row = {"ts": round(time.time(), 3), "event": "stole", "reason": reason,
               "device": device, "path": path,
               "old_pid": (old or {}).get("pid"),
               "old_token": (old or {}).get("token"),
               "by_pid": os.getpid()}
        with open(os.path.join(folder, "lock-audit.jsonl"), "a",
                  encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass



def cleanup_heartbeat_temp(directory):
    """B31：清掉属于已死 pid 的 .hb* 临时文件（活进程的留着）。"""
    import glob
    removed = 0
    try:
        for name in glob.glob(os.path.join(str(directory or "."), "*.hb*")):
            suffix = name.rsplit(".hb", 1)[-1]
            pid = int(suffix) if suffix.isdigit() else 0
            if pid and pid != os.getpid() and _alive(pid):
                continue
            try:
                os.unlink(name)
                removed += 1
            except OSError:
                continue
    except OSError:
        pass
    return removed


def _alive(pid):
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return False
        code = ctypes.c_ulong()
        kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel32.CloseHandle(handle)
        return code.value == 259
    except Exception:
        return True

def start_heartbeat(path, token, interval_s=None):
    """R3：持有期间每 2 秒刷新 expires_at（租约靠它续命）。"""
    interval_s = HEARTBEAT_S if interval_s is None else float(interval_s)
    import threading

    stop = threading.Event()

    def run():
        while not stop.wait(interval_s):
            try:
                with open(path, encoding="utf-8-sig") as handle:
                    data = json.load(handle)
                if not isinstance(data, dict) or data.get("token") != token:
                    return          # 锁已经换人，心跳退出
                data["expires_at"] = time.time() + LEASE_S
                data["heartbeat_at"] = round(time.time(), 3)
                tmp = path + ".hb%d" % os.getpid()
                try:
                    with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
                        json.dump(data, handle, ensure_ascii=False)
                    os.replace(tmp, path)
                finally:
                    # B31：replace 成功时 tmp 已不在；失败/被打断时别把 .hb* 留在目录里
                    try:
                        os.unlink(tmp)
                    except OSError:
                        pass
            except (OSError, ValueError):
                return

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    _HEARTBEATS[path] = (stop, thread)


def stop_heartbeat(path):
    item = _HEARTBEATS.pop(path, None)
    if item:
        item[0].set()


class port_lock(object):
    """上下文管理器：`with port_lock(cfg, device): ...`

    用法上强制"无论成功失败都释放"，不靠调用方记得。
    """

    def __init__(self, cfg, device, timeout_s=None):
        self.cfg = cfg or {}
        self.device = device
        self.timeout_s = timeout_s
        self.path = None
        self.fd = None
        self.token = None

    def __enter__(self):
        root = (self.cfg.get("runtime_root")
                or os.environ.get("SERIAL_BRIDGE_RUNTIME_DIR")
                or None)
        self.path, self.fd = acquire(self.device, root, self.timeout_s)
        holder = read_lock(self.device, root) or {}
        self.token = holder.get("token")
        if self.token:
            start_heartbeat(self.path, self.token)
        return self

    def __exit__(self, exc_type, exc, tb):
        release(self.path, self.fd, token=self.token)
        return False
