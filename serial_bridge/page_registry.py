# -*- coding: utf-8 -*-
"""N17：多页面同口保护。

- page_registry：state/pages.json 记"哪个 pid 用哪个场景、哪个口、哪个 URL"
- 页面启动时登记、退出时注销（死 pid 自动清）
- /status 暴露 shared_with：同口还有别的页面在跑
- polls.boot：发现同口已有别的页面 -> 不起补采（避免两个页面互相抢出乱码），并记日志
"""
import io
import json
import os
import time

NAME = "pages.json"


def _path(paths):
    return os.path.join(str((paths or {}).get("runtime_root") or "."), "state", NAME)


def _alive(pid):
    if not pid:
        return False
    try:
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
        if handle:
            ctypes.windll.kernel32.CloseHandle(handle)
            return True
        error = ctypes.windll.kernel32.GetLastError()
        # 87 = ERROR_INVALID_PARAMETER（pid 真的不存在）；5 = 拒绝访问（活着，只是不给查）
        return error != 87
    except Exception:
        return True


def _load(paths):
    try:
        with io.open(_path(paths), encoding="utf-8-sig") as handle:
            data = json.load(handle)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save(paths, rows):
    path = _path(paths)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with io.open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(rows, handle, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        pass


def alive_rows(paths):
    """清掉死进程后返回还活着的登记。"""
    rows = [row for row in _load(paths) if _alive(row.get("pid"))]
    if len(rows) != len(_load(paths)):
        _save(paths, rows)
    return rows


def register(paths, scene, port, url="", pid=None):
    rows = alive_rows(paths)
    mine = {"pid": int(pid or os.getpid()), "scene": str(scene or ""),
            "port": str(port or "").upper(), "url": str(url or ""),
            "since": round(time.time(), 3)}
    rows = [row for row in rows if row.get("pid") != mine["pid"]]
    rows.append(mine)
    _save(paths, rows)
    return mine


def unregister(paths, pid=None):
    mine = int(pid or os.getpid())
    rows = [row for row in alive_rows(paths) if row.get("pid") != mine]
    _save(paths, rows)


def shared_with(paths, port, pid=None):
    """同口、但不是我自己的其它页面。"""
    mine = int(pid or os.getpid())
    target = str(port or "").upper()
    if not target:
        return []
    return [row for row in alive_rows(paths)
            if str(row.get("port") or "").upper() == target and row.get("pid") != mine]


def register_self(server):
    """页面进程自登记：端口优先用场景 config 的 com（快），没有再解析。"""
    device = ""
    try:
        device = str((getattr(server, "scene", None).cfg or {}).get("com") or "")
    except Exception:
        device = ""
    if not device:
        try:
            device = str(server.current_device().get("device") or "")
        except Exception:
            device = ""
    return register(server.paths, getattr(server, "scene_name", ""), device,
                    "http://127.0.0.1:%d" % int(getattr(server, "port", 0) or 0))


def own_row(paths, pid=None):
    """自己那条登记（没有就 None）。"""
    mine = int(pid or os.getpid())
    for row in alive_rows(paths):
        if row.get("pid") == mine:
            return row
    return None


def forget_pid(paths, pid):
    """B32：按 pid 从 pages.json 里摘掉自己（关页面/退出时调）。"""
    try:
        pid = int(pid or 0)
    except (TypeError, ValueError):
        return 0
    rows = _load(paths)
    keep = [row for row in rows if int(row.get("pid") or 0) != pid]
    if len(keep) != len(rows):
        _save(paths, keep)
    return len(rows) - len(keep)
