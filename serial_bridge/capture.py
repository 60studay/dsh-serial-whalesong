# -*- coding: utf-8 -*-
"""capture 层：把串口收到的**原始字节**按通道落盘（任务 1）。

为什么先做它
------------
后面所有"计算"（解析/统计/压缩/回放）都要有一份**没被处理过**的原始数据做地基，
否则压缩错了就永远回不去。所以 capture 是唯一允许"只写不读"的一层。

目录与文件
----------
    <runtime_root>/capture/<通道>/<YYYY-MM-DD>.raw    原始字节（纯 bytes，不加工）
    <runtime_root>/capture/<通道>/<YYYY-MM-DD>.idx    索引，一行一条：
        {"o": 偏移, "n": 长度, "t": 毫秒时间戳, "s": 序号}
    <runtime_root>/capture/<通道>/owner.json          写者（pid + 启动时间）

三条硬规矩
----------
① **写者唯一**：owner.json 里的 pid 活着且不是自己 -> 本次只读，一个字节都不写。
   （2026-11-16 派工表 §一⑦⑧：页面实例写、AI 侧只读）
② **开关默认关**：偏好 `capture_enabled=false`。关着时 record() 立刻返回，开销一个 if。
③ **绝不影响收发**：所有异常都吞掉（capture 挂了也不能让一次 send 失败）。
"""
import hashlib
import json
import os
import time

from . import uiprefs

LOCK_SUFFIX = ".lock"
OWNER_NAME = "owner.json"
LOCK_STALE_S = 2.0
# io.transact 那一层拿不到 paths（它只认 cfg），所以由 CLI 入口把 runtime_root 记在这里。
# 没设过 = 未初始化 = record() 直接返回 0（比猜一个目录安全）。
_DEFAULT_ROOT = ""


def set_root(runtime_root):
    """CLI 入口调用一次，给 io 层一个落盘根。"""
    global _DEFAULT_ROOT
    _DEFAULT_ROOT = str(runtime_root or "")


def _paths(paths):
    if paths:
        return paths
    return {"runtime_root": _DEFAULT_ROOT} if _DEFAULT_ROOT else None


def _root(paths):
    paths = _paths(paths)
    if not paths:
        return ""
    return os.path.join(str(paths.get("runtime_root") or ""), "capture")


def channel_dir(paths, channel):
    root = _root(paths)
    if not root:
        return ""
    safe = "".join(ch for ch in str(channel or "unknown")
                   if ch not in '\\/:*?"<>| ')[:40] or "unknown"
    return os.path.join(root, safe)


def enabled(paths):
    """capture 开着吗（默认关）。"""
    paths = _paths(paths)
    if not paths:
        return False
    try:
        return bool(uiprefs.read_prefs(paths).get("capture_enabled"))
    except Exception:
        return False


def _day_paths(paths, channel, ts=None):
    stamp = time.strftime("%Y-%m-%d", time.localtime(ts or time.time()))
    base = channel_dir(paths, channel)
    return os.path.join(base, stamp + ".raw"), os.path.join(base, stamp + ".idx")


def _pid_alive(pid):
    """进程还在吗（Windows：OpenProcess；不要用 os.kill(pid,0)，那会杀进程）。"""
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


def _claim_writer(paths, channel):
    """返回 "writer" / "reader"。同通道只允许一个写者。"""
    base = channel_dir(paths, channel)
    os.makedirs(base, exist_ok=True)
    path = os.path.join(base, OWNER_NAME)
    me = os.getpid()
    try:
        with open(path, encoding="utf-8-sig") as handle:
            owner = json.load(handle) or {}
    except (OSError, ValueError):
        owner = {}
    pid = int(owner.get("pid") or 0)
    if pid and pid != me and _pid_alive(pid):
        return "reader"
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump({"pid": me, "started_at": round(time.time(), 3)}, handle)
        os.replace(tmp, path)
    except OSError:
        return "reader"
    return "writer"


class _Lock:
    """同通道的追加锁：O_CREAT|O_EXCL 文件，2 秒陈旧就抢过来。"""

    def __init__(self, base):
        self.path = os.path.join(base, LOCK_SUFFIX)

    def __enter__(self):
        deadline = time.time() + 0.5
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(fd)
                return self
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.path) > LOCK_STALE_S:
                        os.remove(self.path)
                        continue
                except OSError:
                    pass
                if time.time() > deadline:
                    raise TimeoutError("capture lock busy")
                time.sleep(0.02)

    def __exit__(self, *exc):
        try:
            os.remove(self.path)
        except OSError:
            pass


def record(paths, channel, data, ts=None):
    """把一段原始字节追加进 capture。返回写入字节数；关着/只读/出错都返回 0。"""
    if not data:
        return 0
    paths = _paths(paths)
    if not paths:
        return 0
    try:
        if not enabled(paths):
            return 0
        if _claim_writer(paths, channel) != "writer":
            return 0
        stamp = float(ts or time.time())
        raw_path, idx_path = _day_paths(paths, channel, stamp)
        os.makedirs(os.path.dirname(raw_path), exist_ok=True)
        payload = bytes(data)
        with _Lock(channel_dir(paths, channel)):
            offset = os.path.getsize(raw_path) if os.path.exists(raw_path) else 0
            with open(raw_path, "ab") as handle:
                handle.write(payload)
                handle.flush()
                try:
                    os.fsync(handle.fileno())
                except OSError:
                    pass
            with open(idx_path, "a", encoding="utf-8", newline="\n") as handle:
                # 索引用**逗号纯文本**而不是 JSON：3 万行时 json.loads 要 ~80ms，
                # 这一行只有三个整数，split 一下就行（判据要求 <100ms）。
                handle.write("%d,%d,%d\n" % (offset, len(payload), int(stamp * 1000)))
        return len(payload)
    except Exception:
        return 0


def _read_idx(idx_path):
    """读索引：每行 `offset,length,ts_ms`（旧的 JSON 行也认，方便过渡）。"""
    rows = []
    try:
        with open(idx_path, encoding="utf-8-sig") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                if line[0] == "{":
                    try:
                        item = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(item, dict) and "o" in item and "n" in item:
                        rows.append({"o": int(item["o"]), "n": int(item["n"]),
                                     "t": int(item.get("t") or 0)})
                    continue
                parts = line.split(",")
                if len(parts) < 3:
                    continue
                try:
                    rows.append({"o": int(parts[0]), "n": int(parts[1]), "t": int(parts[2])})
                except ValueError:
                    continue
    except OSError:
        return []
    return rows


def read(paths, channel, from_ms=0, to_ms=0, limit=0):
    """按时间区间取原始字节（区间用 .idx 二分，不是逐行扫）。

    返回 {"chunks": [{ts_ms, offset, size, bytes}], "bytes": n, "truncated": bool}
    """
    day = time.strftime("%Y-%m-%d", time.localtime((from_ms or time.time() * 1000) / 1000.0))
    raw_path = os.path.join(channel_dir(paths, channel), day + ".raw")
    idx_path = os.path.join(channel_dir(paths, channel), day + ".idx")
    rows = _read_idx(idx_path)
    if not rows:
        return {"chunks": [], "bytes": 0, "truncated": False}
    lo, hi = 0, len(rows)
    while lo < hi:                                  # 第一个 t >= from_ms
        mid = (lo + hi) // 2
        if int(rows[mid].get("t") or 0) < from_ms:
            lo = mid + 1
        else:
            hi = mid
    picked = []
    total = 0
    truncated = False
    try:
        with open(raw_path, "rb") as handle:
            for item in rows[lo:]:
                if to_ms and int(item.get("t") or 0) > to_ms:
                    break
                if limit and len(picked) >= int(limit):
                    truncated = True
                    break
                handle.seek(int(item["o"]))
                chunk = handle.read(int(item["n"]))
                picked.append({"ts_ms": int(item.get("t") or 0), "offset": int(item["o"]),
                               "size": len(chunk), "bytes": chunk})
                total += len(chunk)
    except OSError:
        return {"chunks": [], "bytes": 0, "truncated": False}
    return {"chunks": picked, "bytes": total, "truncated": truncated}


def stats(paths, channel):
    """一行概览：今天写了多少字节、多少段、时间跨度。"""
    raw_path, idx_path = _day_paths(paths, channel)
    rows = _read_idx(idx_path)
    span = 0
    if rows:
        span = int(rows[-1].get("t") or 0) - int(rows[0].get("t") or 0)
    size = os.path.getsize(raw_path) if os.path.exists(raw_path) else 0
    return {"channel": str(channel), "raw_bytes": size, "chunks": len(rows),
            "span_ms": max(0, span), "enabled": enabled(paths),
            "sha256_head": _sha256_head(raw_path)}


def _sha256_head(path, limit=1 << 20):
    """前 1MB 的 sha256（给"落盘对不对"当指纹，不读整份大文件）。"""
    try:
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            digest.update(handle.read(limit))
        return digest.hexdigest()[:16]
    except OSError:
        return ""
