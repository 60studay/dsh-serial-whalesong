# -*- coding: utf-8 -*-
"""D3 判据：示例场景不参与自动匹配；歧义场景已移除；抢口提示收窄。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import ports  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


PORTS = [
    {"device": "COM7", "description": "USB-SERIAL CH340", "vid_pid": "1A86:7523",
     "hwid": "USB VID:PID=1A86:7523 LOCATION=1-9", "location": "1-9", "real": True},
]


def main():
    # ① 示例场景（auto_match=false）不猜
    got = ports.guess_port({"match": "CH340", "auto_match": False}, PORTS)
    check("① 示例场景不自动匹配", got is None, got)

    # ② 车底盘 靠 match_location 仍能认
    got2 = ports.guess_port({"match_location": "1-9"}, PORTS)
    check("② 位置匹配仍有效", bool(got2) and str(got2.get("device")) == "COM7", got2)

    # ③ 普通场景靠 match 仍能认
    got3 = ports.guess_port({"match": "CH340"}, PORTS)
    check("③ 描述匹配仍有效", bool(got3) and str(got3.get("device")) == "COM7", got3)

    # ④ 歧义场景目录已挪走
    root = os.path.dirname(os.path.abspath(__file__))
    check("④ 测试歧义 已移出 protocols",
          not os.path.isdir(os.path.join(root, "protocols", "测试歧义")))

    # ⑤ 示例场景的 config 都标了 auto_match=false
    import io
    import json
    for name in ("默认", "蓝牙AT", "Modbus从站"):
        path = os.path.join(root, "protocols", name, "config.json")
        if not os.path.isfile(path):
            check("⑤ %s 存在" % name, False, path)
            continue
        cfg = json.load(io.open(path, encoding="utf-8-sig"))
        check("⑤ %s auto_match=false" % name, cfg.get("auto_match") is False, cfg.get("auto_match"))

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
