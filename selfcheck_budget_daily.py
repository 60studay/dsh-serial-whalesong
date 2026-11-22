# -*- coding: utf-8 -*-
"""判据（对面 01:10）：
 1. 连读到 20K -> 下一次只给路径
 2. 换进程（新解释器）再读 -> 仍然只给路径（落盘生效）
 3. 隔天 -> 恢复给正文（日期重置）
 4. status 能报"今天已读 N / 20K"
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from serial_bridge import budget  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="budget2-")
    try:
        text = "x" * 500
        last = None
        for _ in range(budget.SESSION_CAP // 500 + 5):
            last = budget.allow(text, root, file_path="a.txt")
        check("① 60 次后还有正文或刚好到界", last is not None, "")
        blocked = budget.allow(text, root, file_path="a.txt")
        check("① 超 20K 后只给路径", blocked["blocked"] is True and blocked["text"] == "",
              blocked["note"][:60])
        check("① 说明里带路径", "a.txt" in blocked["note"], blocked["note"][:80])

        state = json.load(open(os.path.join(root, "state", "read-budget.json"), encoding="utf-8"))
        check("① 账本落盘", state.get("chars", 0) >= budget.SESSION_CAP, state)

        # ② 新进程仍被拦
        code = ("import sys,json; sys.path.insert(0, %r); from serial_bridge import budget;"
                "r=budget.allow('y'*100, %r, file_path='b.txt');"
                "print(json.dumps({'blocked': r['blocked']}))" % (HERE, root))
        out = subprocess.run([sys.executable, "-c", code], capture_output=True,
                             text=True, encoding="utf-8", errors="replace")
        check("② 换进程仍被拦", '"blocked": true' in out.stdout.lower(), out.stdout.strip()[:80])

        # ③ 隔天重置
        state["date"] = "2000-01-01"
        json.dump(state, open(os.path.join(root, "state", "read-budget.json"), "w",
                              encoding="utf-8"))
        fresh = budget.allow("z" * 100, root, file_path="c.txt")
        check("③ 隔天恢复给正文", fresh["blocked"] is False and len(fresh["text"]) == 100, fresh)

        # ④ status
        info = budget.status(root)
        check("④ status 有可用文案", "今天已读" in info["line"], info["line"])
        check("④ status 字段齐", info["cap"] == budget.SESSION_CAP and "chars" in info, info)
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
