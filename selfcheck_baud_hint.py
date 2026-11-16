# -*- coding: utf-8 -*-
"""波特率提示的判据（对面 2026-11-17 07:00 ③）。

三条：口径不同就提示 / 相同不提示 / 该口没历史不提示（不猜）。
"""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge.web.ports import PortMixin as Ports  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


class Stub(object):
    """只带 baud_hint 需要的那几个属性。"""

    def __init__(self, root, scene_name, scene_baud):
        self.paths = {"runtime_root": root,
                      "common_config": os.path.join(root, "common.json"),
                      "protocol_root": os.path.join(root, "protocols")}
        self.scene = type("S", (), {"name": scene_name,
                                    "cfg": {"baud": scene_baud}})()
        os.makedirs(self.paths["protocol_root"], exist_ok=True)
        # 造一个"上次用过的场景"，波特率 115200
        scene_dir = os.path.join(self.paths["protocol_root"], "STC8G测试板")
        os.makedirs(scene_dir, exist_ok=True)
        with open(os.path.join(scene_dir, "config.json"), "w", encoding="utf-8") as handle:
            json.dump({"baud": 115200, "origin": "user"}, handle)
        os.makedirs(os.path.join(root, "state"), exist_ok=True)


def write_history(root, mapping):
    path = os.path.join(root, "state", "port-history.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({"by_port": mapping, "ports": {}, "scenes": {}}, handle)


def main():
    root = tempfile.mkdtemp(prefix="baudhint-")
    try:
        stub = Stub(root, "车底盘", 38400)

        # ① 口径不同 -> 提示，且带两个选项
        write_history(root, {"COM10": "STC8G测试板"})
        hint = Ports.baud_hint(stub, "COM10")
        check("① 不同波特率要提示", bool(hint), hint)
        check("① 带上次/场景两个值",
              hint and hint["last_baud"] == 115200 and hint["scene_baud"] == 38400, hint)
        check("① 给两个选项", hint and len(hint["options"]) == 2, hint and hint["options"])

        # ② 相同 -> 不提示
        stub2 = Stub(root, "STC8G测试板", 115200)
        write_history(root, {"COM10": "STC8G测试板"})
        check("② 相同不提示", Ports.baud_hint(stub2, "COM10") is None)

        # ③ 该口没历史 -> 不提示（不猜）
        write_history(root, {"COM7": "车底盘"})
        check("③ 没历史不提示", Ports.baud_hint(stub, "COM99") is None)

        # ④ 历史文件缺失 -> 不抛、不提示
        os.remove(os.path.join(root, "state", "port-history.json"))
        check("④ 没有历史文件也不炸", Ports.baud_hint(stub, "COM10") is None)

        # ⑤ 空口号 -> None
        check("⑤ 空口号不提示", Ports.baud_hint(stub, "") is None)
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("\n没通过：")
        for item in FAIL:
            print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
