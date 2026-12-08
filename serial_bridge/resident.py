# -*- coding: utf-8 -*-
"""B60：常驻会话（CLI 变薄客户端，热进程持有已 import 的代码 + 配置缓存）。

设计要点：
  · 常驻进程在 127.0.0.1 的随机端口上收一行 JSON，回一行 JSON；
    端口/pid/代码版本戳写在 state/resident.json。
  · 代码版本戳 = serial_bridge/**/*.py 的 (相对路径,大小,mtime) 摘要。
    客户端请求带上自己的戳；对不上 -> 常驻进程自觉退役（回 stale 并退出），
    客户端退回直发并拉起新进程（这就是“改一行代码旧进程退役”）。
  · 空闲 N 秒自动退出（默认 600，可用 WHALESONG_RESIDENT_IDLE 覆盖，测试用）。
  · 常驻进程只是“热着的 CLI”：请求还是走 cli.main(argv)，串口锁/页面优先
    等规则与现在完全一致，没有第二套发送逻辑。
"""

import hashlib
import io
import json
import os
import socket
import sys
import threading
import time
from contextlib import redirect_stderr, redirect_stdout

IDLE_DEFAULT = 600.0


def package_stamp(package_dir=None):
    """代码版本戳：只 stat，不读内容（毫秒级）。"""
    root = package_dir or os.path.dirname(os.path.abspath(__file__))
    digest = hashlib.md5()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(name for name in dirnames if name != "__pycache__")
        for name in sorted(filenames):
            if not name.endswith(".py"):
                continue
            path = os.path.join(dirpath, name)
            try:
                stat = os.stat(path)
            except OSError:
                continue
            rel = os.path.relpath(path, root).replace("\\", "/")
            digest.update(("%s:%d:%d;" % (rel, stat.st_size, stat.st_mtime_ns)).encode("utf-8"))
    return digest.hexdigest()[:16]


def _idle_seconds():
    try:
        return max(1.0, float(os.environ.get("WHALESONG_RESIDENT_IDLE") or IDLE_DEFAULT))
    except ValueError:
        return IDLE_DEFAULT


def state_path(paths):
    return os.path.join(str(paths["runtime_root"]), "state", "resident.json")


def _read_state(path):
    try:
        with io.open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_state(path, payload):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with io.open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        pass


def _cleanup_state(path, field, value):
    data = _read_state(path)
    if str(data.get(field)) == str(value):
        try:
            os.remove(path)
        except OSError:
            pass


def _already_running(port, stamp):
    """同版本且能连通 -> 不再起第二个。"""
    if not port:
        return False
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=0.3) as sock:
            sock.sendall((json.dumps({"ping": True, "stamp": stamp}) + "\n").encode("utf-8"))
            sock.settimeout(0.5)
            data = sock.recv(4096)
        reply = json.loads(data.decode("utf-8", "replace").strip().splitlines()[-1])
        return bool(reply.get("pong"))
    except Exception:
        return False


def serve(paths=None):
    """常驻进程主循环。paths 传 None 时用 cli_base 的真实路径。"""
    from . import cli
    from .cli_base import _paths

    paths = paths or _paths()
    stamp = package_stamp()
    path = state_path(paths)
    current = _read_state(path)
    if _already_running(current.get("port"), stamp):
        return 0
    idle = _idle_seconds()
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", 0))
    server.listen(8)
    port = server.getsockname()[1]
    _write_state(path, {"port": port, "pid": os.getpid(), "stamp": stamp,
                        "at": int(time.time() * 1000), "idle": idle})
    server.settimeout(1.0)
    last_active = time.time()
    try:
        while True:
            if time.time() - last_active > idle:
                break
            try:
                conn, _addr = server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            last_active = time.time()
            try:
                conn.settimeout(5.0)
                raw = b""
                while b"\n" not in raw:
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    raw += chunk
                if not raw.strip():
                    continue
                request = json.loads(raw.decode("utf-8", "replace").strip().splitlines()[-1])
                if request.get("ping"):
                    conn.sendall((json.dumps({"pong": True}) + "\n").encode("utf-8"))
                    continue
                if str(request.get("stamp") or "") != stamp:
                    conn.sendall((json.dumps({"ok": False, "stale": True,
                                              "stamp": stamp}) + "\n").encode("utf-8"))
                    break
                argv = [str(item) for item in (request.get("argv") or [])]
                out, err = io.StringIO(), io.StringIO()
                code = 0
                try:
                    with redirect_stdout(out), redirect_stderr(err):
                        code = int(cli.main(argv) or 0)
                except SystemExit as exc:
                    code = int(exc.code or 0)
                except Exception as exc:      # 绝不让常驻进程被一条坏命令打死
                    err.write("resident: %s: %s" % (type(exc).__name__, exc))
                    code = 1
                reply = {"ok": code == 0, "code": code,
                         "out": out.getvalue(), "err": err.getvalue()}
                conn.sendall((json.dumps(reply, ensure_ascii=False) + "\n").encode("utf-8"))
            except Exception:
                continue
            finally:
                try:
                    conn.close()
                except OSError:
                    pass
    finally:
        try:
            server.close()
        except OSError:
            pass
        _cleanup_state(path, "pid", os.getpid())
    return 0


def _threaded_serve(paths=None):       # 预留：将来需要并发时用
    thread = threading.Thread(target=serve, args=(paths,), daemon=True)
    thread.start()
    return thread


if __name__ == "__main__":
    sys.exit(serve())
