# -*- coding: utf-8 -*-
"""命令表解析判据（2026-11-18 修：`###` 子表不再被当成结尾）。

坏掉的现场：STC8G 场景的 protocol.md 是
    ## 命令表 v5
    ### 礼貌命令      <- 旧代码 startswith("##") 直接 break
    | 命令 | 回包 | 用途 |
    ### v5 新增 …
-> /scene-commands 返回 0 条，面板回退白名单，用户以为"场景没覆盖命令"。
"""
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import commands_table  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


def read(path):
    return io.open(path, encoding="utf-8").read()


def main():
    stc = read(os.path.join(HERE, "_dev", "protocols", "STC8G测试板", "protocol.md"))
    rows = commands_table.commands_of(stc)
    check("STC8G 解析出命令", len(rows) >= 25, len(rows))
    cmds = [r["cmd"] for r in rows]
    check("含 v5 遥测 T1", "T1" in cmds, cmds[:12])
    check("含复位 *", "*" in cmds)
    check("含故障注入 B", "B" in cmds)
    check("M0/M1 拆成两条", "M0" in cmds and "M1" in cmds)

    first = rows[0]
    check("表头感知 note=用途", "探活" in first["note"], first)
    check("表头感知 expect=回包", first["expect"].startswith("OK HELP"), first)
    check("命令无反引号", "`" not in first["cmd"], first["cmd"])

    truck = read(os.path.join(HERE, "protocols", "车底盘", "protocol.md"))
    trows = commands_table.commands_of(truck)
    check("车底盘命令表 >=17 条", len(trows) >= 17, len(trows))
    check("车底盘 cmd 干净", trows[0]["cmd"] == "A", trows[0])
    check("车底盘 expect 正确", "RUNNING" in trows[0]["expect"], trows[0])

    # 回归：三级子标题不得终止解析；二级标题必须终止
    demo = (
        "## 命令\n\n### 甲\n\n| 命令 | 说明 | 回包 |\n|---|---|---|\n| `X` | 停车 | `OK` |\n\n"
        "### 乙\n\n| 命令 | 说明 | 回包 |\n|---|---|---|\n| `Y` | 启动 | `OK2` |\n\n"
        "## 别的东西\n\n| 命令 | 说明 | 回包 |\n|---|---|---|\n| `Z` | 不该被收 | `NO` |\n"
    )
    drows = commands_table.commands_of(demo)
    dcmds = [r["cmd"] for r in drows]
    check("多张三级子表都收", dcmds == ["X", "Y"], dcmds)
    check("二级标题确实终止", "Z" not in dcmds, dcmds)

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
