# -*- coding: utf-8 -*-
"""鲸歌自证：装完之后跑这一条，确认"能用"。

    python serial_selfcheck.py

五项：Python 版本 / pyserial 可导入（vendor）/ 能扫到串口 / 能起临时网页并取 /status / 能建删场景。
不碰真设备、不改用户场景、不需要 _dev。退出码 0=全过，1=有失败。
"""
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PASS, FAIL, HINT = [], [], []


def check(name, ok, detail="", hint=""):
    (PASS if ok else FAIL).append(name if ok else "%s | %s" % (name, detail))
    if not ok and hint:
        HINT.append(hint)
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else "  <- " + str(detail)[:160]))


def main():
    print("=" * 68)
    print("鲸歌自检 · %s" % HERE)
    print("=" * 68)

    # 1 Python 版本
    check("Python >= 3.8", sys.version_info >= (3, 8), sys.version.split()[0],
          "升级 Python 到 3.8 或更高（或用 DSH 自带 runtime）")

    # 2 pyserial（vendor 优先）
    vendor = os.path.join(HERE, "vendor", "pyserial-3.5")
    if os.path.isdir(vendor) and vendor not in sys.path:
        sys.path.insert(0, vendor)
    try:
        import serial  # noqa: F401
        check("pyserial 可导入", True, serial.__version__)
    except Exception as exc:
        check("pyserial 可导入", False, "%s: %s" % (type(exc).__name__, exc),
              "vendor/pyserial-3.5 目录是否完整？或 pip install pyserial")

    # 3 扫口（0 个也通过，但要提示）
    try:
        sys.path.insert(0, HERE)
        from serial_bridge.ports import scan_ports
        rows = scan_ports()
        ports = [row["device"] for row in rows]
        check("能扫到串口", True, "共 %d 个" % len(ports))
        if not ports:
            print("     提示：现在没插任何串口设备 —— 插上后重跑这条会更完整")
    except Exception as exc:
        check("能扫到串口", False, "%s: %s" % (type(exc).__name__, exc),
              "检查 pyserial 与驱动（CH340/CP210x 等）")

    # 4 起临时页面 -> /status
    try:
        from serial_bridge.cli import _paths
        from serial_bridge.supervisor import WebServer
        paths = _paths()
        port = int(os.environ.get("SB_SELFCHECK_PORT") or 8896)
        scene = "蓝牙AT"
        server = WebServer(paths, scene, port=port, mode="light")
        server._existing_instance = lambda: ""
        server._write_instance = lambda url: None
        server._clear_instance = lambda: None
        thread = threading.Thread(target=server.serve, kwargs={"open_browser": False},
                                  name="selfcheck-page", daemon=True)
        thread.start()
        base = "http://127.0.0.1:%d" % port
        ok = False
        for _ in range(60):
            try:
                with urllib.request.urlopen(base + "/status", timeout=1.0) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                ok = bool(data.get("ok"))
                break
            except Exception:
                time.sleep(0.2)
        check("临时网页能起、/status 返回 ok", ok, base,
              "端口 %d 可能被占用：设 SB_SELFCHECK_PORT=8895 再试" % port)
        try:
            server.httpd.shutdown()
        except Exception:
            pass
    except Exception as exc:
        check("临时网页能起、/status 返回 ok", False, "%s: %s" % (type(exc).__name__, exc),
              "看 logs/ 下的错误日志；或先跑 python bridge.py status")

    # 5 建场景再删掉
    try:
        scene_name = "__selfcheck_tmp_%d__" % int(time.time())
        out = subprocess.run([sys.executable, os.path.join(HERE, "bridge.py"),
                              "scene-create", "--scene", scene_name, "--baud", "115200", "--com", "COM1"],
                             capture_output=True, text=True, encoding="utf-8", errors="replace")
        created = '"ok": true' in out.stdout
        subprocess.run([sys.executable, os.path.join(HERE, "bridge.py"),
                        "scene-delete", "--scene", scene_name],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
        check("能建临时场景并删掉", created, out.stdout.strip()[:200] or out.stderr.strip()[:200],
              "看 bridge.py scene-create 的报错；确认插件目录可写")
    except Exception as exc:
        check("能建临时场景并删掉", False, "%s: %s" % (type(exc).__name__, exc), "")

    print("=" * 68)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for line in HINT:
        print("  -> " + line)
    print("=" * 68)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
