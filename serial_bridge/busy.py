# -*- coding: utf-8 -*-
"""B29：自检用的"口是不是被别的活进程占着"。

为什么需要：页面开着跑 run_all 时，有 2 条自检会因为"口被自己另一个进程占着"而红，
那不是功能错。这里统一判断，让相关自检退成 ENV/SKIP。
"""
import os


def _alive(pid):
    pid = int(pid or 0)
    if pid <= 0 or pid == os.getpid():
        return False
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        code = ctypes.c_ulong()
        kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel32.CloseHandle(handle)
        return code.value == 259      # STILL_ACTIVE
    except Exception:
        return False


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
