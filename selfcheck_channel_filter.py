# -*- coding: utf-8 -*-
"""S4 判据：/channel 默认过滤自检消息，?all=1 才给全部；页面有勾选框。"""
import io
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge.channel import Channel  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="s4-")
    try:
        chan = Channel(root)
        chan.append({"from": "ai-a", "type": "note", "claim": "在吗"})
        chan.append({"from": "selfcheck", "type": "note", "claim": "自检写的一条对话"})
        chan.append({"from": "ai-b", "type": "claim", "claim": "靶子 v4 验证通过",
                     "evidence": {"cmd": "dir", "stdout": "x", "exit": 0}})
        chan.append({"from": "ai-b", "type": "claim", "claim": "带证据的声明",
                     "evidence": {"cmd": "dir", "stdout": "x", "exit": 0}})

        default = chan.list(0, 100)
        claims = [m["claim"] for m in default["messages"]]
        check("① 默认屏蔽 selfcheck 作者", "自检写的一条对话" not in claims, claims)
        check("① 默认屏蔽测试文案", "带证据的声明" not in claims, claims)
        check("② 真消息还在", "在吗" in claims and "靶子 v4 验证通过" in claims, claims)

        every = chan.list(0, 100, include_tests=True)
        all_claims = [m["claim"] for m in every["messages"]]
        check("③ all=1 能看到全部", len(all_claims) == 4, all_claims)

        # ④ 路由真的透传（源码级确认，服务不启也能查）
        handler = io.open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                       "serial_bridge", "web_handler.py"),
                          encoding="utf-8").read()
        check("④ 路由支持 all 参数", "include_tests=every" in handler)
        check("④ 路由读 query 的 all", 'query.get("all")' in handler)

        # ⑤ 页面有勾选框
        html = io.open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "web", "index.html"), encoding="utf-8").read()
        check("⑤ 页面有「显示全部」", 'id="chanShowAll"' in html)
        js = io.open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "web", "js", "channel.js"), encoding="utf-8").read()
        check("⑤ 请求带 all=1", "'&all=1'" in js)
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
