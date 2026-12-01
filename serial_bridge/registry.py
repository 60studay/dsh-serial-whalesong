# -*- coding: utf-8 -*-
"""端口注册表（L1 步骤 1）：以**物理口**为键，记"谁在写、为什么、从什么时候开始"。

## 为什么要有它

以前所有权是"散着记"的：
- `locks/<口>.lock` —— 跨进程互斥（只有 pid 和主机）
- `state/<场景>.json` —— 场景自己的 port
- `state/session-<口>.json` —— --hold 会话
- `state/<场景>.web.json` —— 页面实例

于是问"**现在这个口为什么被占**"没人答得上来，只能一个一个翻。L1 要把它们收成
**一份以物理口为键的记录**。这一步只做"写者互斥 + 所有权信息"，不迁移历史文件（步骤 2）。

## 边界（步骤 1 只做这些）

- 写路径统一 `with registry.acquire(device, scene=..., reason=...)`：进程内 Lock + 跨进程锁文件
- 读路径 `registry.owner(device)` / `registry.snapshot()`：只读，不加锁，允许多读者
- `reason` 只允许 `manual / autosend / watch / tool / session / cli`（其它值一律归 `other`，
  宁可粗一点，也别让调用方各起名字）

## 和旧代码的关系

`registry.acquire()` 内部**复用** `locking.port_lock`（同一把跨进程锁文件），
所以老的 `port_lock` 调用点和新代码天然互斥 —— 这轮不要求一次全改完。
"""

import json
from .swallow import swallow
import os
import sys
import threading
import time

from .locking import lock_path, port_lock

VALID_REASONS = ("manual", "autosend", "watch", "tool", "session", "cli", "other")

_local_lock = threading.Lock()
def _stack_of_thread(tid, limit=3):
    """取某个线程的调用栈（文件名:行号 函数名），用于"谁占着口"的诊断。"""
    try:
        import traceback
        frames = sys._current_frames()
        frame = frames.get(tid)
        if frame is None:
            return []
        rows = traceback.extract_stack(frame)[-limit:]
        return ["%s:%d %s" % (os.path.basename(item.filename), item.lineno, item.name)
                for item in rows]
    except Exception:
        return []


_local_owners = {}          # device -> {scene, reason, since, thread}


def _norm_reason(reason):
    text = str(reason or "").strip().lower()
    return text if text in VALID_REASONS else "other"


def owner_path(runtime_root, device):
    safe = "".join(ch if ch.isalnum() else "-" for ch in str(device or ""))
    return os.path.join(runtime_root, "locks", "%s.owner.json" % safe)


def _write_owner(runtime_root, device, payload):
    """写所有权信息（读路径会读它；写失败不影响收发）。"""
    path = owner_path(runtime_root, device)
    tmp = path + ".tmp%d" % os.getpid()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass


def _clear_owner(runtime_root, device, pid):
    """释放后**不删**，只标 `active=False` + `released_at`。

    为什么：`/status.port_owner` 要能回答"刚才这个口是谁在用、为什么"，
    删掉就只剩空。读取方按 `active` 判断当前是否仍被占。
    """
    path = owner_path(runtime_root, device)
    try:
        with open(path, encoding="utf-8-sig") as handle:
            payload = json.load(handle)
        if int(payload.get("pid") or 0) != int(pid):
            return                  # 已经被别人接手了，别动别人的
    except (OSError, ValueError):
        return
    payload["active"] = False
    payload["released_at"] = time.time()
    _write_owner(runtime_root, device, payload)


class _Held(object):
    def __init__(self, registry, device, scene, reason):
        self.registry = registry
        self.device = device
        self.scene = scene
        self.reason = _norm_reason(reason)
        self.ctx = None
        self.since = 0.0

    def __enter__(self):
        with _local_lock:
            current = _local_owners.get(self.device)
            # 18:45（测试方）：等待结束后的第一条命令被"自己"挡住 —— owner 里是**已经释放**
            # 的残留记录（线程早退出/已 release）。判定前先清一遍死人记录。
            if current is not None:
                thread_obj = current.get("thread_obj")
                dead = False
                if thread_obj is not None and not thread_obj.is_alive():
                    dead = True
                else:
                    ident = current.get("thread")
                    alive_idents = set(t.ident for t in threading.enumerate())
                    if ident is not None and ident not in alive_idents:
                        dead = True
                if dead:
                    _local_owners.pop(self.device, None)
                    current = None
            # 13:25：**本进程的另一个线程**正在用这个口（网页的读线程 / 定时发送）时，
            # 不该立刻报 busy —— 先等它一小会儿（一次发送通常几十毫秒）。
            # 等不到再报，并且要如实说明"是自家在用"，不能说成外部程序。
            if current is not None and current.get("thread") != threading.get_ident():
                # 等别的线程时**不能超总预算**（14:25 ③：单次 send 3 秒硬上限）
                # 19:0x 实测：页面连发两条命令时，第一条要等回显 ~1.8 秒（设备一直在刷数据），
                # 第二条 2 秒就判失败 —— 用户看到的是"同一个口老报被占用"。
                # 放到 4 秒：真冲突就排队，慢一点但能发出去。
                budget = 4.0
                total_deadline = (self.registry.cfg or {}).get("_deadline")
                if total_deadline:
                    budget = max(0.0, min(budget, float(total_deadline) - time.time()))
                _t_wait = time.time()
                _holder0 = dict(current)
                deadline = time.time() + budget
                while time.time() < deadline:
                    _local_lock.release()
                    try:
                        time.sleep(0.05)
                    finally:
                        _local_lock.acquire()
                    current = _local_owners.get(self.device)
                    if current is None or current.get("thread") == threading.get_ident():
                        break
                    _waited = time.time() - _t_wait
                    if _waited > 0.3:
                        try:
                            import json as _json_w
                            root = str((self.registry.cfg or {}).get("_runtime_root") or "")
                            if root:
                                path = os.path.join(root, "state", "wait-owner.json")
                                os.makedirs(os.path.dirname(path), exist_ok=True)
                                with open(path, "w", encoding="utf-8") as handle:
                                    handle.write(_json_w.dumps(
                                        {"waited_ms": round(_waited * 1000.0),
                                         "device": self.device,
                                         "holder_scene": _holder0.get("scene"),
                                         "holder_reason": _holder0.get("reason"),
                                         "holder_thread": _holder0.get("thread"),
                                         "holder_thread_name": _holder0.get("thread_name"),
                                         "holder_stack": _stack_of_thread(
                                             _holder0.get("thread") or 0),
                                         "holder_since": _holder0.get("since")},
                                        ensure_ascii=False))
                        except Exception:
                            pass
            if current is not None:
                # 同一个口被同一进程的第二个写者进来：明确报错，别静默排队到卡死
                from .errors import BridgeError
                holder = dict(current)
                holder.setdefault("scene", self.scene)
                holder["pid"] = os.getpid()
                if current.get("thread") is not None:
                    # 本进程内的另一条发送（最常见：页面上连着点两下）
                    raise BridgeError(
                        "port_busy",
                        "上一条命令还没发完（还在等回显），这条排队等了 %.1f 秒没轮到。"
                        % max(0.0, time.time() - float(current.get("since") or time.time())),
                        hint=["同一条线上一个口同时只能有一个写者",
                              "等上一条的回显回来（设备一直刷数据时最长约 1.8 秒）再发",
                              "连续发命令时别并着发，一条一条来"])
                try:
                    from . import diag
                    message, hint = diag.busy_report(self.device, self.registry.runtime_root, holder, 0.0)
                except Exception:
                    message = "%s 正被本插件自己用着（%s / %s），这次没发出去。" % (
                        self.device, current.get("scene") or "本进程",
                        current.get("reason") or "other")
                    hint = ["等它完成再发；如果是卡住了，先关掉那个页面/会话"]
                raise BridgeError("port_busy", message, hint=hint)
            _local_owners[self.device] = {"scene": self.scene, "reason": self.reason,
                                          "since": time.time(),
                                          "thread": threading.get_ident(),
                                          "thread_name": threading.current_thread().name,
                                          "thread_obj": threading.current_thread()}
        self.since = time.time()
        self.ctx = port_lock(self.registry.cfg, self.device)
        try:
            self.ctx.__enter__()
        except BaseException:
            with _local_lock:
                _local_owners.pop(self.device, None)
            raise
        _write_owner(self.registry.runtime_root, self.device, {
            "device": self.device,
            # 14:25 ②：owner 文件自己回答"占着吗 / 谁 / 多久 / 还活着吗"
            "alive": True,
            "kind": ("web" if str(self.reason) in ("watch", "web", "forward") else
                     ("hold" if str(self.reason) == "hold" else "cli")),
            "started_at": time.time(), "scene": self.scene, "reason": self.reason,
            "since": self.since, "pid": os.getpid(), "active": True,
            "host": os.uname().nodename if hasattr(os, "uname") else "",
        })
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            if self.ctx is not None:
                self.ctx.__exit__(exc_type, exc, tb)
        finally:
            _clear_owner(self.registry.runtime_root, self.device, os.getpid())
            with _local_lock:
                _local_owners.pop(self.device, None)
        return False


class PortRegistry(object):
    """一个进程一份；`cfg` 里要有 `runtime_root`（和锁文件同一个根）。"""

    def __init__(self, cfg):
        self.cfg = dict(cfg or {})
        self.runtime_root = (self.cfg.get("runtime_root")
                             or os.path.join(os.getcwd(), "logs", ".runtime"))

    # ── 写路径 ────────────────────────────────────────────────────────────
    def acquire(self, device, scene="", reason="other"):
        return _Held(self, str(device or ""), str(scene or ""), reason)

    # ── 读路径（不加锁，允许多读者）────────────────────────────────────────
    def owner(self, device):
        """现在谁在写这个口？没有就返回 None。"""
        with _local_lock:
            mine = _local_owners.get(device)
        if mine:
            return {"device": device, "scene": mine.get("scene"),
                    "reason": mine.get("reason"), "since": mine.get("since"),
                    "pid": os.getpid(), "local": True,
                    "alive": True,
                    "kind": ("web" if str(mine.get("reason")) in ("watch", "web", "forward")
                             else ("hold" if str(mine.get("reason")) == "hold" else "cli")),
                    "started_at": mine.get("since")}
        path = owner_path(self.runtime_root, device)
        try:
            with open(path, encoding="utf-8-sig") as handle:
                payload = json.load(handle)
        except (OSError, ValueError):
            return None
        if not isinstance(payload, dict):
            return None
        if not payload.get("active"):
            # N11③：已释放的记录不该继续留在 locks 里（会让人以为还被占着）
            try:
                os.remove(path)
            except OSError:
                pass
            return None
        # 14:25 ②：pid 已死 = 没有占用者（不再让"陈旧记录"挡住发送）
        try:
            from .locking import _pid_alive
            if not _pid_alive(payload.get("pid")):
                payload["alive"] = False
                try:
                    os.remove(path)          # N11③：死进程的 owner 文件不留着
                except OSError:
                    pass
                return None
        except Exception as exc:  swallow("registry.py:244", exc)
        payload["alive"] = True
        payload["local"] = False
        return payload

    def snapshot(self):
        """所有已知所有权（给 /status 用）。"""
        out = {}
        with _local_lock:
            for device, item in _local_owners.items():
                out[device] = {"device": device, "scene": item.get("scene"),
                               "reason": item.get("reason"), "since": item.get("since"),
                               "pid": os.getpid(), "local": True}
        lock_dir = os.path.join(self.runtime_root, "locks")
        if os.path.isdir(lock_dir):
            for name in os.listdir(lock_dir):
                if not name.endswith(".owner.json"):
                    continue
                device = name[: -len(".owner.json")].replace("-", "")
                try:
                    with open(os.path.join(lock_dir, name), encoding="utf-8-sig") as handle:
                        payload = json.load(handle)
                except (OSError, ValueError):
                    continue
                if isinstance(payload, dict):
                    out.setdefault(payload.get("device") or device, payload)
        return out


def for_cfg(cfg):
    """给一个 cfg 造注册表（调用方每次现造，便宜且无状态）。"""
    return PortRegistry(cfg)


def sibling_owner(cfg, device):
    """N11：占用者是不是"本插件的另一个进程"（页面/另一个 CLI）。

    返回 owner dict（含 pid/kind）或 None。判据：owner 文件是我们自己写的
    （有 kind 字段），且 pid 不是本进程；外部程序不会写这个文件。
    """
    try:
        result = PortRegistry(cfg).owner(device) or {}
    except Exception:
        return None
    pid = result.get("pid")
    if not pid or int(pid) == os.getpid():
        return None
    if not (result.get("kind") or result.get("reason")):
        return None
    return result
