# -*- coding: utf-8 -*-
"""selfcheck_share_hint：用假 DOM 跑 web/js/share.js 的 paintShared。
（node 执行；不用浏览器也能验"该显示时显示、该隐藏时隐藏、痕迹只写一次"）"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
NODE_HINT = ("import('file:///%s/web/js/share.js').then(function (m) {"
             "  const calls = [];"
             "  const events = [];"
             "  const node = { hidden: true, textContent: '' };"
             "  const $ = (id) => (id === 'shareHint' ? node : null);"
             "  const push = (kind, text) => events.push(text);"
             "  m.paintShared($, { port: 'COM3', shared_with: [{ scene: 'A', pid: 11 }] }, push);"
             "  calls.push([node.hidden, node.textContent, events.length]);"
             "  m.paintShared($, { port: 'COM3', shared_with: [{ scene: 'A', pid: 11 }] }, push);"
             "  calls.push([node.hidden, node.textContent, events.length]);"
             "  m.paintShared($, { port: 'COM3', shared_with: [] }, push);"
             "  calls.push([node.hidden, node.textContent, events.length]);"
             "  console.log(JSON.stringify(calls));"
             "});") % HERE.replace("\\", "/")

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    import shutil
    candidates = [shutil.which("node"), os.environ.get("NODE_EXE") or "",
                  os.path.expanduser(
                      "~/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/node/bin/node.exe")]
    for candidate in [item for item in candidates if item]:
        try:
            run = subprocess.run([candidate, "-e", NODE_HINT], capture_output=True,
                                 text=True, encoding="utf-8", timeout=30)
        except (OSError, subprocess.SubprocessError):
            continue
        if run.returncode != 0:
            continue
        rows = json.loads(run.stdout.strip().splitlines()[-1])
        await_name = "① 有 shared_with 时显示并带痕迹"
        check(await_name, rows[0][0] is False and "也在用 COM3" in rows[0][1]
              and rows[0][2] == 1, rows[0])
        check("② 同一内容不重复写痕迹", rows[1][2] == 1, rows[1])
        check("③ shared_with 空时隐藏并清空", rows[2][0] is True and rows[2][1] == "", rows[2])
        break
    else:
        check("node 可用（跑 share.js）", False, "没找到 node，无法验证")

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
