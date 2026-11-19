# -*- coding: utf-8 -*-
"""capture 的 owner 管理（真 bug 1：僵死 owner 导致静默丢数据）。

单独一个模块的原因：capture.py 已经贴着 700 行结构守卫，这些逻辑放里面就顶穿。
"""
import json
import os
import time

HEARTBEAT_S = 60.0
OWNER_NAME = "owner.json"


def _channel_dir(paths, channel):
    from . import capture
    return capture.channel_dir(paths, channel)


def _pid_alive(pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return False


def claim_writer(paths, channel, baud=None):
    """返回 "writer" / "reader"。同通道只允许一个写者。

    owner 僵死（pid 还在但早就不写）占着位是**最严重的坑**：对面 20:10 实测，
    COM7 一下午的数据一个字没落盘，calls.jsonl 里只有 "reader"。
    所以：pid 活着 **且** 心跳在 HEARTBEAT_S 内才算真写者，否则夺权。
    """
    from . import capture

    base = _channel_dir(paths, channel)
    os.makedirs(base, exist_ok=True)
    path = os.path.join(base, OWNER_NAME)
    me = os.getpid()
    try:
        with open(path, encoding="utf-8-sig") as handle:
            owner = json.load(handle) or {}
    except (OSError, ValueError):
        owner = {}
    pid = int(owner.get("pid") or 0)
    alive = bool(pid) and pid != me and _pid_alive(pid)
    beat = float(owner.get("heartbeat") or owner.get("started_at") or 0)
    fresh = beat and (time.time() - beat) <= HEARTBEAT_S
    if alive and fresh:
        mark_blocked(paths, channel, pid)
        return "reader"
    took_over = pid if (alive and not fresh) else 0
    payload = {"pid": me, "started_at": int(time.time()),
               "heartbeat": round(time.time(), 3)}
    if baud:
        payload["baud"] = int(baud)
    elif owner.get("baud"):
        payload["baud"] = owner["baud"]
    if took_over:
        payload["took_over_from"] = took_over
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        return "reader"
    if took_over:
        capture.log_call(paths, channel, 0, "takeover", "took over from pid %d" % took_over)
    clear_blocked(paths, channel)
    return "writer"


def touch_owner(paths, channel):
    """刷新 owner 心跳（每次真写入都刷，证明"我还在写"）。"""
    try:
        path = os.path.join(_channel_dir(paths, channel), OWNER_NAME)
        with open(path, encoding="utf-8-sig") as handle:
            owner = json.load(handle) or {}
        owner["heartbeat"] = round(time.time(), 3)
        owner.setdefault("pid", os.getpid())
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(owner, handle, ensure_ascii=False)
    except (OSError, ValueError):
        pass


def _blocked_path(paths):
    from . import capture
    root = str((paths or {}).get("runtime_root") or
               os.path.dirname(capture._root(paths) or ""))
    return os.path.join(root, "state", "capture-blocked.json")


def mark_blocked(paths, channel, pid):
    """被拒时留一个**对外可见**的记号（页面/复盘能读到）。"""
    try:
        path = _blocked_path(paths)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        row = {"channel": str(channel), "owner_pid": int(pid), "at": round(time.time(), 3)}
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(row, handle, ensure_ascii=False)
    except (OSError, ValueError):
        pass


def clear_blocked(paths, channel=""):
    try:
        path = _blocked_path(paths)
        if os.path.isfile(path):
            os.remove(path)
    except OSError:
        pass


def blocked(paths):
    """当前有没有"capture 被别人占着、我们没落盘"的状态。"""
    try:
        path = _blocked_path(paths)
        if not os.path.isfile(path):
            return None
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def takeover(paths, channel):
    """强制夺权（CLI：capture --action takeover）。"""
    from . import capture

    base = _channel_dir(paths, channel)
    if not base:
        return {"ok": False, "error": "没有这个通道"}
    path = os.path.join(base, OWNER_NAME)
    old = 0
    try:
        with open(path, encoding="utf-8-sig") as handle:
            old = int((json.load(handle) or {}).get("pid") or 0)
    except (OSError, ValueError):
        old = 0
    try:
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"pid": os.getpid(), "started_at": int(time.time()),
                       "heartbeat": round(time.time(), 3),
                       "took_over_from": old}, handle, ensure_ascii=False)
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    clear_blocked(paths, channel)
    capture.log_call(paths, channel, 0, "takeover", "manual takeover (was pid %d)" % old)
    return {"ok": True, "channel": channel, "was": old, "now": os.getpid()}
