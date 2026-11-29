# -*- coding: utf-8 -*-
"""B29：自检用的"口是不是被别的活进程占着"。

为什么需要：页面开着跑 run_all 时，有 2 条自检会因为"口被自己另一个进程占着"而红，
那不是功能错。这里统一判断，让相关自检退成 ENV/SKIP。
"""
import os


def _alive(pid):
    from .platform_probe import is_pid_alive
    value = is_pid_alive(pid)
    return bool(value) if value is not None else True   # E：None=未知，保守当作活着


def busy_by_other(paths):
    """(True, pid) —— 有别的活进程占着某个串口；否则 (False, 0)。"""
    root = str((paths or {}).get("runtime_root") or "")
    if not root:
        return False, 0
    try:
        from . import page_registry
        for row in page_registry.alive_rows(paths) or []:
            pid = row.get("pid")
            if _alive(pid):
                return True, int(pid)
    except Exception:
        pass
    try:
        from . import registry
        snapshot = registry.PortRegistry({"runtime_root": root}).snapshot()
        for row in (snapshot or {}).values():
            if isinstance(row, dict) and _alive(row.get("pid")):
                return True, int(row.get("pid"))
    except Exception:
        pass
    return False, 0


def has_real_device():
    """有没有真 USB 串口设备（B36：没设备时自检该判 ENV，不是 FAIL）。"""
    try:
        from .ports import scan_ports, real_ports
        return bool(real_ports(scan_ports()))
    except Exception:
        return False


def has_responding_device(timeout_ms=400):
    """有没有**会回包**的设备（B36：口在但板子断电时，自检该判 ENV）。"""
    try:
        from .ports import scan_ports, real_ports
        devices = [row["device"] for row in real_ports(scan_ports())]
    except Exception:
        return False
    if not devices:
        return False
    try:
        from .transport import SerialTransport
        import time as _time
        for device in devices[:2]:
            for baud in (115200, 9600):
                transport = SerialTransport({"baud": baud, "newline": "\r\n"}, device, baud)
                try:
                    transport.open()
                except Exception:
                    continue
                try:
                    transport.write(b"?\r\n")
                    deadline = _time.time() + timeout_ms / 1000.0
                    while _time.time() < deadline:
                        chunk = transport.read(64)
                        if chunk:
                            return True
                        _time.sleep(0.02)
                finally:
                    try:
                        transport.close()
                    except Exception:
                        pass
    except Exception:
        pass
    return False
