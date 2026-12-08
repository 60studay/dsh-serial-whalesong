#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""鲸歌（dsh-whalesong）启动器（插件层的唯一入口）。

B60：这里现在有两条路——
  · 常驻会话在跑：只做 socket 转发（不 import cli，墙钟约 0.1~0.3s）；
  · 没有常驻：照旧直接 import cli 跑命令，并顺手在后台拉起常驻（下一次就快）。
代码一变（serial_bridge/**/*.py 的大小/mtime 变了）：客户端带的戳对不上，
常驻进程回 stale 并退役，这一条命令退回直发，下一次用新进程。
"""

import json
import os
import socket
import subprocess
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

# 能走常驻的命令（都在一条命令内结束；daemon/web 这类会长期占用/再起进程的不转发）
PROXY_SUBS = {
    "send", "read", "status", "scan", "info", "webctl", "prefs", "usage",
    "help", "scene-check", "list", "notes", "control", "wait", "clock",
}
RESIDENT_SUB = "__resident__"


def _runtime_root():
    env = os.environ.get("SERIAL_BRIDGE_RUNTIME_DIR")
    if env:
        return env
    cfg = {}
    try:
        with open(os.path.join(BASE, "config.json"), encoding="utf-8-sig") as handle:
            cfg = json.load(handle) or {}
    except (OSError, ValueError):
        cfg = {}
    if cfg.get("runtime_root"):
        return str(cfg["runtime_root"])
    log_root = os.environ.get("SERIAL_BRIDGE_LOG_DIR") or cfg.get("log_root")
    if not log_root:
        if os.name == "nt":
            home = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"),
                                                                 "AppData", "Local")
            log_root = os.path.join(home, "dsh-whalesong")
        else:
            xdg = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"),
                                                                   ".local", "state")
            log_root = os.path.join(xdg, "dsh-whalesong")
    return os.path.join(str(log_root), ".runtime")


def _state_file():
    return os.path.join(_runtime_root(), "state", "resident.json")


def _stamp():
    from serial_bridge.resident import package_stamp
    return package_stamp(os.path.join(BASE, "serial_bridge"))


def _proxy(argv):
    """常驻可用就转发；返回 None 表示“没走成，退回直发”。"""
    try:
        with open(_state_file(), encoding="utf-8") as handle:
            info = json.load(handle)
        port = int(info.get("port") or 0)
        if not port:
            return None
    except (OSError, ValueError, TypeError):
        return None
    stamp = _stamp()
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5) as sock:
            sock.settimeout(120.0)
            sock.sendall((json.dumps({"argv": argv, "stamp": stamp,
                                      "cwd": os.getcwd()}) + "\n").encode("utf-8"))
            raw = b""
            while b"\n" not in raw:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                raw += chunk
        reply = json.loads(raw.decode("utf-8", "replace").strip().splitlines()[-1])
        if reply.get("stale"):
            return None
        out = reply.get("out") or ""
        err = reply.get("err") or ""
        if out:
            sys.stdout.write(out)
            sys.stdout.flush()
        if err:
            sys.stderr.write(err)
            sys.stderr.flush()
        return int(reply.get("code") or 0)
    except Exception:
        return None


def _spawn():
    """后台拉起常驻会话（不阻塞当前命令；失败就算了）。

    已有活着的常驻才跳过；文件在但连不上（被杀/退役/过期）就重起。
    """
    try:
        with open(_state_file(), encoding="utf-8") as handle:
            port = int((json.load(handle) or {}).get("port") or 0)
        if port:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return
    except Exception:
        pass
    creation = 0x08000000 if os.name == "nt" else 0
    try:
        subprocess.Popen(
            [sys.executable, os.path.abspath(__file__), RESIDENT_SUB],
            cwd=BASE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            close_fds=True,
            start_new_session=True,
            creationflags=creation,
        )
    except Exception:
        pass


def main():
    argv = sys.argv[1:]
    if argv and argv[0] == RESIDENT_SUB:
        from serial_bridge.resident import serve
        return serve()
    if argv and argv[0] in PROXY_SUBS and not os.environ.get("WHALESONG_NO_RESIDENT"):
        code = _proxy(argv)
        if code is not None:
            return code
        _spawn()
    from serial_bridge.cli import main as cli_main
    return cli_main()


if __name__ == "__main__":
    sys.exit(main())
