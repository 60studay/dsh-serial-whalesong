# -*- coding: utf-8 -*-
"""路径一致性自检：防止"插件和网页各写一份 state"再次发生（Bug 3）。

背景：控制权、告警、定时开关都存在 log_root/.runtime 下。
Python 侧（cli.py）和 JS 侧（index.js）如果默认值不一致，
就会出现"网页点了[交给AI]，工具却还报 human"——这个 bug 反复出现过两次。

运行：python selfcheck_paths.py
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
        print("  PASS %s" % name)
    else:
        FAIL.append("%s %s" % (name, detail))
        print("  FAIL %s %s" % (name, detail))


def main():
    from serial_bridge.cli import BASE, default_log_root, _paths

    print("\n[1] Python 侧默认根 = 用户可写目录")
    expected = default_log_root()
    if os.environ.get("SERIAL_BRIDGE_LOG_DIR"):
        print("  SKIP 环境变量 SERIAL_BRIDGE_LOG_DIR 生效中：%s" % expected)
    else:
        check("default_log_root() 落在 dsh-whalesong 目录",
              os.path.basename(expected).lower() == "dsh-whalesong",
              expected)
        check("default_log_root() 可写", os.access(expected, os.W_OK), expected)

    print("\n[2] index.js 与 Python 同规则")
    with open(os.path.join(BASE, "index.js"), encoding="utf-8") as handle:
        source = handle.read()
    check("index.js 用 userStateRoot() 决定默认根",
          "DEFAULT_LOG_ROOT = userStateRoot()" in source,
          "index.js 里没找到 DEFAULT_LOG_ROOT = userStateRoot()")
    check("index.js 认 SERIAL_BRIDGE_LOG_DIR 覆盖",
          "SERIAL_BRIDGE_LOG_DIR" in source, "index.js 里没提 SERIAL_BRIDGE_LOG_DIR")
    check("index.js 默认目录名是 dsh-whalesong",
          "dsh-whalesong" in source, "index.js 里没看到 dsh-whalesong")


    print("\n[3] 没有显式配置时，_paths() 回落到同一个值")
    # 两个环境变量都要摘掉：只摘 LOG_DIR 的话，跑测试时若外面设了
    # SERIAL_BRIDGE_RUNTIME_DIR，runtime 就会指向别处，这条断言会假失败。
    env_keys = ("SERIAL_BRIDGE_LOG_DIR", "SERIAL_BRIDGE_RUNTIME_DIR")
    saved_env = {key: os.environ.pop(key, None) for key in env_keys}
    try:
        from serial_bridge.config import read_json
        common = read_json(os.path.join(BASE, "config.json"), {}) or {}
        configured = str(common.get("log_root") or "").strip()
        if configured:
            print("  SKIP config.json 里显式配置了 log_root=%r" % configured)
        else:
            paths = _paths()
            check("_paths().log_root == default_log_root()",
                  paths["log_root"] == default_log_root(), paths["log_root"])
            check("runtime 目录就在 log_root 下",
                  paths["runtime_root"] == os.path.join(paths["log_root"], ".runtime"),
                  paths["runtime_root"])
    finally:
        for key, value in saved_env.items():
            if value is not None:
                os.environ[key] = value

    print()
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        for item in FAIL:
            print("  - %s" % item)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
