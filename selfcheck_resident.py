# -*- coding: utf-8 -*-
"""B60 自检：常驻会话的协议、代码版本戳、stale 退役、空闲退出。"""

import io
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from serial_bridge import resident                         # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name if cond else "%s | %s" % (name, detail))


def request(port, payload, timeout=30.0):
    with socket.create_connection(("127.0.0.1", int(port)), timeout=2.0) as sock:
        sock.settimeout(timeout)
        sock.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        raw = b""
        while b"\n" not in raw:
            chunk = sock.recv(65536)
            if not chunk:
                break
            raw += chunk
    return json.loads(raw.decode("utf-8", "replace").strip().splitlines()[-1])


def wait_state(path, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with io.open(path, encoding="utf-8") as handle:
                data = json.load(handle)
            if data.get("port"):
                return data
        except (OSError, ValueError):
            pass
        time.sleep(0.1)
    return {}


# 1) 版本戳：同内容不变，改 mtime 就变
root = tempfile.mkdtemp(prefix="whb60_")
try:
    pkg = os.path.join(root, "serial_bridge")
    os.makedirs(pkg)
    sample = os.path.join(pkg, "sample.py")
    io.open(sample, "w", encoding="utf-8").write("x = 1\n")
    first = resident.package_stamp(pkg)
    second = resident.package_stamp(pkg)
    check("版本戳稳定", first == second, (first, second))
    time.sleep(0.05)
    os.utime(sample, None)
    time.sleep(0.02)
    check("改了文件（mtime）版本戳会变", resident.package_stamp(pkg) != first)

    # 2) 空闲秒数可覆盖（测试友好）
    os.environ["WHALESONG_RESIDENT_IDLE"] = "2"
    check("空闲秒数读环境变量", resident._idle_seconds() == 2.0, resident._idle_seconds())

    # 3) 起一个常驻（状态文件指到临时 runtime）
    paths = {"runtime_root": root}
    state_file = resident.state_path(paths)
    stamp = resident.package_stamp()
    thread = threading.Thread(target=resident.serve, args=(paths,), daemon=True)
    thread.start()
    state = wait_state(state_file)
    check("常驻启动并写状态文件", bool(state.get("port")), state)
    check("状态文件带版本戳", state.get("stamp") == stamp, state.get("stamp"))
    port = state.get("port")

    reply = request(port, {"ping": True, "stamp": stamp})
    check("ping 通", reply.get("pong") is True, reply)

    reply = request(port, {"argv": ["usage", "--json"], "stamp": stamp, "cwd": root})
    check("代理执行返回 ok", reply.get("ok") is True and reply.get("code") == 0, reply)
    check("代理执行带回 stdout", "{" in str(reply.get("out") or ""), reply.get("out", "")[:80])

    reply = request(port, {"argv": ["usage", "--json"], "stamp": "bogus"})
    check("版本戳不符 -> stale", reply.get("stale") is True, reply)
    thread.join(timeout=8)
    check("stale 后常驻退出", not thread.is_alive(), thread.is_alive())
    check("stale 退出后清状态文件", not os.path.isfile(state_file), state_file)

    # 4) 空闲退出
    os.environ["WHALESONG_RESIDENT_IDLE"] = "1"
    thread = threading.Thread(target=resident.serve, args=(paths,), daemon=True)
    thread.start()
    state = wait_state(state_file)
    check("空闲测试的常驻已启动", bool(state.get("port")), state)
    thread.join(timeout=10)
    check("空闲后自动退出", not thread.is_alive(), thread.is_alive())
    check("空闲退出后清状态文件", not os.path.isfile(state_file), state_file)
finally:
    os.environ.pop("WHALESONG_RESIDENT_IDLE", None)
    shutil.rmtree(root, ignore_errors=True)

print("=" * 70)
print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
for item in FAIL:
    print("  · " + item)
print("=" * 70)
sys.exit(0 if not FAIL else 1)
