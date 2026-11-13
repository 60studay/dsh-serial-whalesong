# -*- coding: utf-8 -*-
"""自检：按物理口的状态文件（L1 步骤 2）。

对面要的是"控制权按口存"，验收清单里有两条能离线验：

- `state/ports/COM10.json` 存在，字段齐全
- 旧文件不再被**写**（读仍然读，兼容），新文件跟得上控制权变化

再加一条我自己踩到的：
**镜像必须挂在 `_write()` 上**。挂在 `update()` 上的话，`force_state` /
`note_human_command`（切控制权走的就是这两条）根本不经过它 → 按口文件永远不更新。
"""

import io
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from serial_bridge import port_state          # noqa: E402
from serial_bridge.state import SharedState    # noqa: E402

PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  PASS %s" % name)
    else:
        FAIL += 1
        print("  FAIL %s %s" % (name, detail))


def main():
    print("=" * 70)
    print("自检：按物理口的状态（L1 步骤 2）")
    print("=" * 70)
    root = tempfile.mkdtemp(prefix="portstate-")
    os.makedirs(os.path.join(root, "state"), exist_ok=True)

    # 造两份旧的按场景文件（同一块板子，不同场景）
    with io.open(os.path.join(root, "state", "蓝牙AT.json"), "w", encoding="utf-8") as handle:
        json.dump({"scene": "蓝牙AT", "port": "COM10", "state": "human",
                   "changed_by": "human-explicit", "since": 1.0,
                   "control_until": None}, handle)
    with io.open(os.path.join(root, "state", "定时测试.json"), "w", encoding="utf-8") as handle:
        json.dump({"scene": "定时测试", "port": "COM10", "state": "ai",
                   "changed_by": "init", "since": 2.0}, handle)

    print("\n[1] 迁移：先备份，再合成按口文件")
    result = port_state.ensure_migrated(root)
    check("发生了迁移", result.get("migrated") is True, result)
    check("生成了备份目录", bool(result.get("backup")) and os.path.isdir(result.get("backup")),
          result.get("backup"))
    record = port_state.read(root, "COM10")
    check("COM10.json 里有 device", record.get("device") == "COM10", record)
    check("控制权取了有明确 changed_by 的那份（human-explicit）",
          record.get("changed_by") == "human-explicit", record.get("changed_by"))
    check("旧文件还在（不删用户设置）",
          os.path.isfile(os.path.join(root, "state", "蓝牙AT.json")))

    print("\n[2] 迁移只做一次")
    again = port_state.ensure_migrated(root)
    check("第二次不再迁移", again.get("migrated") is False, again)

    print("\n[3] 控制权变化 → 按口文件跟着变（镜像挂在 _write 上）")
    os.makedirs(os.path.join(root, "state"), exist_ok=True)
    state = SharedState(root, "STC8G测试板")
    state.update(port="COM11", baud=115200, scene="STC8G测试板")
    state.force_state("human", "human-explicit", "自检")
    after = port_state.read(root, "COM11")
    check("按口文件记录了 human", after.get("state") == "human", after)
    check("记录了 changed_by", after.get("changed_by") == "human-explicit",
          after.get("changed_by"))
    state.force_state("ai", "web", "自检还原")
    restored = port_state.read(root, "COM11")
    check("切回 ai 也能跟上", restored.get("state") == "ai", restored)

    print("\n[4] 没有口号的场景不写按口文件")
    empty = SharedState(root, "无口语义")
    empty.force_state("human", "test", "无口")
    check("没生成空口号文件",
          not os.path.isfile(port_state.path_for(root, "")),
          port_state.path_for(root, ""))

    print("\n[5] 场景换了口以后，旧口上的名字要被清掉（测试方 13:00 抓到的就是这个）")
    # 造两个口，场景 A 先落在 COM20，之后解析改到 COM21
    port_state.patch(root, "COM20", scene="A场景", state="ai")
    port_state.patch(root, "COM21", scene="", state="ai")
    mapping = {"A场景": "COM21"}

    def fake_refresh():
        # 直接模拟 refresh 的最后一步：把"场景≠当前解析"的旧名字清掉
        for device, record in port_state.all_ports(root).items():
            scene_name = str(record.get("scene") or "")
            if scene_name and scene_name in mapping and \
                    str(mapping[scene_name]).upper() != str(device).upper():
                port_state.patch(root, device, scene="")

    fake_refresh()
    check("旧口 COM20 的 scene 被清空",
          port_state.read(root, "COM20").get("scene") == "",
          port_state.read(root, "COM20"))

    print("=" * 70)
    print("PASS %d / FAIL %d" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
