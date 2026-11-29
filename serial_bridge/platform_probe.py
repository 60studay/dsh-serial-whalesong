# -*- coding: utf-8 -*-
"""跨平台"进程是否还活着"（E：原来 7 个文件各写一份 ctypes.windll）。

is_pid_alive(pid) -> True / False / None（无法判定）
  语义约定：None 表示"不确定"，调用方要保守（当成活着、不清理死登记）。
"""
import os

STILL_ACTIVE = 259


def is_pid_alive(pid):
    try:
        pid = int(pid or 0)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if os.name == "nt":
        return _windows_alive(pid)
    return _posix_alive(pid)


def _windows_alive(pid):
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            # 5 = ACCESS_DENIED（进程存在但没权限）-> 视为活着；87 = 不存在
            kernel32.GetLastError.restype = ctypes.c_ulong
            code = kernel32.GetLastError()
            if code == 5:
                return True
            if code == 87:
                return False
            return None
        try:
            exit_code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return None
            return exit_code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return None


def _posix_alive(pid):
    try:
        import errno
        os.kill(pid, 0)
        return True
    except OSError as exc:
        name = getattr(exc, "errno", None)
        if name == 3:      # ESRCH
            return False
        if name == 1:      # EPERM（存在但没权限）
            return True
        if os.path.isdir("/proc"):
            return os.path.isdir("/proc/%d" % pid)
        return None
    except Exception:
        return None
