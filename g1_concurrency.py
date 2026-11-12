# -*- coding: utf-8 -*-
"""G1 并发判据：两个场景**同时**对同一个物理口各发 20 条 `V`，逐条核对。

判据（测试方 21:25 派单）：
- 序列完整：40 条都有结果
- 无交错：每条回显都是完整的 `OK VER stc8g-lab v4`（不是半截、不是两条拼一起）
- 无丢字节：`bytes` 恒为 21

用法：python _g1_concurrency.py [场景A] [场景B] [口号] [条数]
"""

import json
import os
import subprocess
import sys
import threading

ROOT = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
ENV = dict(os.environ)
ENV["PYTHONPATH"] = ROOT + ";" + os.path.join(ROOT, "vendor", "pyserial-3.5")
ENV["SERIAL_BRIDGE_LOG_DIR"] = os.path.join(ROOT, "logs")

EXPECT = "OK VER stc8g-lab v4\r\n"


def run_one(scene, com):
    proc = subprocess.run([PY, "bridge.py", "send", "--scene", scene, "--com", com,
                           "--command", "V", "--as", "ai"],
                          cwd=ROOT, env=ENV, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=180)
    payload = {}
    for line in (proc.stdout or "").splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                payload = json.loads(line)
            except ValueError:
                continue
    return payload


def worker(scene, com, count, sink, name):
    rows = []
    for _ in range(count):
        rows.append(run_one(scene, com))
    sink[name] = rows


def summarize(name, rows):
    ok = [r for r in rows
          if r.get("ok") and (r.get("data") or {}).get("response") == EXPECT]
    bad = [r for r in rows if r not in ok]
    print("%s：共 %d，完整 OK VER %d，异常 %d" % (name, len(rows), len(ok), len(bad)))
    for item in bad[:4]:
        if item.get("ok"):
            data = item.get("data") or {}
            print("   回显异常: %r bytes=%s" % (data.get("response"), data.get("bytes")))
        else:
            err = item.get("error") or {}
            print("   错误: %s / %s" % (err.get("kind"), str(err.get("message"))[:60]))
    return len(ok), len(bad)


def main():
    scene_a = sys.argv[1] if len(sys.argv) > 1 else "蓝牙AT"
    scene_b = sys.argv[2] if len(sys.argv) > 2 else "STC8G测试板"
    com = sys.argv[3] if len(sys.argv) > 3 else "COM7"
    count = int(sys.argv[4]) if len(sys.argv) > 4 else 20

    for scene in (scene_a, scene_b):
        subprocess.run([PY, "bridge.py", "control", "--scene", scene, "--action", "ai"],
                       cwd=ROOT, env=ENV, capture_output=True, timeout=60)

    print("并发：%s 与 %s 各 %d 条 → %s" % (scene_a, scene_b, count, com))
    sink = {}
    threads = [
        threading.Thread(target=worker, args=(scene_a, com, count, sink, "A")),
        threading.Thread(target=worker, args=(scene_b, com, count, sink, "B")),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    ok_a, bad_a = summarize(scene_a, sink.get("A") or [])
    ok_b, bad_b = summarize(scene_b, sink.get("B") or [])
    total_ok, total_bad = ok_a + ok_b, bad_a + bad_b
    print("-" * 60)
    print("合计：完整 %d / %d，异常 %d" % (total_ok, count * 2, total_bad))
    print("G1：%s" % ("通过" if total_bad == 0 and total_ok == count * 2 else "未通过"))
    return 0 if total_bad == 0 and total_ok == count * 2 else 1


if __name__ == "__main__":
    sys.exit(main())
