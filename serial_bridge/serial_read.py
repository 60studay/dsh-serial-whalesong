# -*- coding: utf-8 -*-
"""串口读方向的互斥（A：单一互斥，别用两个标记互相等）。

state/serial-read.lock：O_CREAT|O_EXCL 抢；锁里写 {"pid":…,"ts":…}。
超过 STALE_S（3 秒）视为僵尸锁，可以直接抢过来。
"""
import contextlib
import io
import json
import os
import time

STALE_S = 10.0


def _path(paths):
    root = str((paths or {}).get("runtime_root") or ".")
    return os.path.join(root, "state", "serial-read.lock")


def _read_stamp(path):
    try:
        with io.open(path, encoding="utf-8") as handle:
            data = json.load(handle) or {}
        return float(data.get("ts") or 0)
    except (OSError, ValueError):
        return 0.0


def try_acquire(paths):
    """抢到返回 fd（int），抢不到返回 None。僵尸锁会被直接接管。"""
    path = _path(paths)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        if time.time() - _read_stamp(path) > STALE_S:
            try:
                os.unlink(path)
            except OSError:
                return None
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except OSError:
                return None
        else:
            return None
    except OSError:
        return None
    try:
        os.write(fd, json.dumps({"pid": os.getpid(), "ts": time.time()}).encode("utf-8"))
    except OSError:
        pass
    return fd


def release(paths, fd):
    try:
        os.close(fd)
    except OSError:
        pass
    try:
        os.unlink(_path(paths))
    except OSError:
        pass


@contextlib.contextmanager
def held(paths, wait_s=2.0):
    """手动发送用：最多等 wait_s 秒抢到；抢不到也继续（宁可发，不要静默不发）。"""
    deadline = time.time() + max(0.0, float(wait_s))
    fd = None
    while time.time() < deadline:
        fd = try_acquire(paths)
        if fd is not None:
            break
        time.sleep(0.02)
    got = fd is not None
    try:
        yield got
    finally:
        if got:
            release(paths, fd)


def touch(paths):
    """刷新 ts（长单拍期间由心跳线程调用，避免被别人当僵尸锁抢走）。"""
    path = _path(paths)
    try:
        with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps({"pid": os.getpid(), "ts": time.time()}))
        return True
    except OSError:
        return False


class _Heartbeat(object):
    """持有锁期间每 interval 秒刷一次 ts。"""

    def __init__(self, paths, interval=1.0):
        import threading
        self.paths = paths
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name="read-lock-hb", daemon=True)
        self.interval = float(interval)
        self.thread.start()

    def _run(self):
        while not self.stop.wait(self.interval):
            if not touch(self.paths):
                return

    def close(self):
        self.stop.set()
