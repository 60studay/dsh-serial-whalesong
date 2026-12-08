# -*- coding: utf-8 -*-
"""H28 自检：一个场景都没有时，网页也能起来（临时“直连”场景）。"""

import io
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from serial_bridge import direct_scene                      # noqa: E402
from serial_bridge import cli_web                           # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name if cond else "%s | %s" % (name, detail))


root = tempfile.mkdtemp(prefix="wh28check_")
try:
    proto = os.path.join(root, "protocols")
    os.makedirs(proto)
    paths = {
        "protocol_root": proto,
        "protocol_roots": [proto],
        "common_config": os.path.join(root, "config.json"),
        "runtime_root": os.path.join(root, "runtime"),
        "log_root": os.path.join(root, "logs"),
    }

    check("零场景被识别", direct_scene.is_zero(paths) is True, direct_scene.scene_names(paths))
    scene = direct_scene.build(paths)
    check("临时场景叫「直连」", scene.name == direct_scene.DIRECT_NAME, scene.name)
    check("临时场景有默认波特率", int(scene.cfg.get("baud") or 0) == 115200, scene.cfg)
    check("webctl 场景解析回退到直连",
          cli_web._web_scene(paths, "") == direct_scene.DIRECT_NAME,
          cli_web._web_scene(paths, ""))
    check("显式要直连也接受",
          cli_web._web_scene(paths, direct_scene.DIRECT_NAME) == direct_scene.DIRECT_NAME)

    # 有一个真实场景时，不允许再回退（行为必须与现在一致）
    real = os.path.join(proto, "示例设备")
    os.makedirs(real)
    io.open(os.path.join(real, "config.json"), "w", encoding="utf-8").write(json.dumps({"baud": 9600}))
    io.open(os.path.join(real, "protocol.md"), "w", encoding="utf-8").write("# 示例")
    check("有场景时不再零场景", direct_scene.is_zero(paths) is False)
    check("有场景时按名字解析", cli_web._web_scene(paths, "示例设备") == "示例设备")
    try:
        cli_web._web_scene(paths, "不存在的场景")
        check("有场景时未知名字仍报错", False, "没抛异常")
    except Exception as exc:
        check("有场景时未知名字仍报错", "no such scene" in str(exc), str(exc)[:80])
finally:
    shutil.rmtree(root, ignore_errors=True)

print("=" * 70)
print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
for item in FAIL:
    print("  · " + item)
print("=" * 70)
sys.exit(0 if not FAIL else 1)
