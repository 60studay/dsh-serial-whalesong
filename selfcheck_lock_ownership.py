# -*- coding: utf-8 -*-
"""selfcheck_lock_ownership：R3（token/租约/心跳/归属/audit）—— 不需要硬件。

要点：判"持有者活着"必须用**另一个活着的进程**的 pid（同一个 pid 会被当成
"自己上一次的残留"清掉，那是另一条规则，不是 R3 要测的东西）。
"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("SERIAL_BRIDGE_RUNTIME_DIR", str(ROOT / "logs" / ".runtime-locktest"))

from serial_bridge import locking  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name if cond else "%s | %s" % (name, detail))


def main():
    root = tempfile.mkdtemp(prefix="lockchk-")
    device = "COM_TEST"
    path = locking.lock_path(device, root)
    os.makedirs(os.path.dirname(path), exist_ok=True)

    holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        # a) 持有者活着 + 锁龄 31 秒（租约仍有效）-> 抢不走
        old = {"device": device, "pid": holder.pid, "host": "h", "ts": time.time(),
               "token": "TOKEN_B", "expires_at": time.time() + 60}
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(old, handle)
        os.utime(path, (time.time() - 31, time.time() - 31))
        got = None
        try:
            got = locking.acquire(device, root, timeout_s=0.6, stale_s=30.0)
        except Exception:  # noqa: BLE001
            pass
        check("a 活着的锁抢不走", got is None, "居然抢到了")
        if got:
            locking.release(got[0], got[1], token=(locking.read_lock(device, root) or {}).get("token"))
        check("a 锁文件还在", os.path.isfile(path))

        # b) A 用错 token 释放，不会删掉 B 的锁
        locking.release(path, None, token="TOKEN_A")
        check("b 别人释放不动我的锁", os.path.isfile(path), "文件被误删")

        # c) 心跳续期（用文件里真实的 token）
        before = (locking.read_lock(device, root) or {}).get("expires_at")
        token = (locking.read_lock(device, root) or {}).get("token")
        locking.start_heartbeat(path, token, interval_s=0.4)
        time.sleep(1.2)
        after = (locking.read_lock(device, root) or {}).get("expires_at")
        locking.stop_heartbeat(path)
        row = locking.read_lock(device, root) or {}
        ok_c = bool(row.get("heartbeat_at")) and abs(
            float(row.get("expires_at") or 0) - (time.time() + locking.LEASE_S)) < 5
        check("c 心跳续期", ok_c, "%s -> %s" % (before, after))

        # d) 租约过期 -> 允许偷，并写 audit
        expired = dict(old, expires_at=time.time() - 1, token="TOKEN_OLD")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(expired, handle)
        audit = os.path.join(os.path.dirname(os.path.dirname(path)), "state",
                             "lock-audit.jsonl")
        if os.path.isfile(audit):
            os.remove(audit)
        got2 = locking.acquire(device, root, timeout_s=1.0)
        check("d 过期锁能拿到", bool(got2))
        locking.release(got2[0], got2[1], token="TOKEN_WRONG")   # 错 token：不删
        text = open(audit, encoding="utf-8").read() if os.path.isfile(audit) else ""
        check("d 偷锁有 audit", "lease_expired" in text, (text[:80] or "没有 audit"))
    finally:
        holder.terminate()

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
