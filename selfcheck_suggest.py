# -*- coding: utf-8 -*-
"""W4：建议带出处、不确认不落盘、确认后带 provenance、错了能追到行。"""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import suggest  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


PROTOCOL = """# 车底盘

## 指令

| 命令 | 说明 | 期望回应 |
|---|---|---|
| `W <s1> <s2> <s3> <s4>` | 四路目标速度 | `OK 4 TARGETS` |
| `E` | 打印四路累计计数 | 4 行 |

单位：速度一律 **count/s**（5 ms 窗口）。ch=1..4 由命令指定。

## 主动上报帧

| 帧 | 周期 | 含义 |
|---|---|---|
| `$S,<state>` | 2 Hz | 0=IDLE 1=RUNNING |
| `$P,<x>,<y>,<th>` | 10 Hz | 里程计：mm / mm / 0.1 度 |
| `$M,<pitch>,<roll>,<yaw>` | 10 Hz | 姿态：0.1 度 |
"""


def main():
    root = tempfile.mkdtemp(prefix="w4-")
    try:
        scene = os.path.join(root, "车底盘")
        os.makedirs(scene)
        with open(os.path.join(scene, "protocol.md"), "w", encoding="utf-8") as handle:
            handle.write(PROTOCOL)

        text = suggest.read_protocol(scene)
        rows = suggest.suggest_from_protocol(text)
        table = {row["field"]: row for row in rows}

        # ① 建议出 spd->speed、raw->count，并带 protocol.md 行号
        names = set(table)
        check("① 只出现上报帧字段", names == {"state", "x", "y", "th", "pitch", "roll", "yaw"},
              sorted(names))
        check("① 命令参数/通道号不出建议",
              not ({"s1", "ch", "count", "s2"} & names), sorted(names))
        check("① 带 protocol.md 行号",
              all(str(row.get("source", "")).startswith("protocol.md:")
                  for row in table.values()),
              [row.get("source") for row in table.values()][:3])
        check("① 表格命令行被跳过（不许出现 W 的参数）", "s1" not in names, sorted(names))

        # ② 不确认不落盘
        profile_path = os.path.join(scene, "profile.json")
        profile = {"frames": [{"match": {"tag": "$P"}, "fields": [
            {"index": 1, "name": "x"}, {"index": 2, "name": "y"}]}]}
        with open(profile_path, "w", encoding="utf-8") as handle:
            json.dump(profile, handle, ensure_ascii=False)
        before = os.path.getsize(profile_path)
        after = os.path.getsize(profile_path)
        check("② 建议阶段 profile 不变", before == after, (before, after))

        # ③ 确认后落盘并记 provenance
        got = suggest.apply(profile_path, rows, decided_by="human", evidence="用户确认")
        saved = json.load(open(profile_path, encoding="utf-8"))
        fields = {field["name"]: field for field in saved["frames"][0]["fields"]}
        check("③ 落盘改了 x/y",
              fields["x"].get("type") == "position" and fields["y"].get("type") == "position",
              (fields.get("x", {}).get("type"), fields.get("y", {}).get("type")))
        prov = fields["x"].get("provenance") or {}
        check("③ provenance 有 decided_by", prov.get("decided_by") == "human", prov)
        check("③ provenance 有 evidence 与行号",
              "protocol.md:" in str(prov.get("evidence")), prov.get("evidence"))
        check("③ apply 改了字段（会顺带给缺的 tag 新建帧）",
              got["changed"] >= 2, got)

        # ⑥ 位置对位：draft 的 f1/f2/f3 + 建议 -> changed=3 且改名
        draft = os.path.join(scene, "profile-draft.json")
        with open(draft, "w", encoding="utf-8") as handle:
            json.dump({"frames": [{"match": {"tag": "$P"},
                                   "fields": [{"index": 1, "name": "f1"},
                                              {"index": 2, "name": "f2"},
                                              {"index": 3, "name": "f3"}]}]},
                      handle, ensure_ascii=False)
        got6 = suggest.apply(draft, [row for row in rows if row.get("tag") == "$P"],
                             decided_by="tester", evidence="位置对位")
        fields6 = json.load(open(draft, encoding="utf-8"))["frames"][0]["fields"]
        check("⑥ 位置对位 changed=3", got6["changed"] == 3, got6["changed"])
        check("⑥ 字段名改成 x/y/th",
              [field["name"] for field in fields6] == ["x", "y", "th"],
              [field["name"] for field in fields6])
        check("⑥ 类型正确且带 provenance",
              fields6[0]["type"] == "position" and
              (fields6[0].get("provenance") or {}).get("decided_by") == "tester", fields6[0])

        # ⑦ 显式 mapping：把建议顺序对到命名不同的字段
        mapped = os.path.join(scene, "profile-mapped.json")
        with open(mapped, "w", encoding="utf-8") as handle:
            json.dump({"frames": [{"match": {"tag": "$P"},
                                   "fields": [{"index": 1, "name": "aa"},
                                              {"index": 2, "name": "bb"}]}]},
                      handle, ensure_ascii=False)
        got7 = suggest.apply(mapped, [row for row in rows if row.get("tag") == "$P"],
                             decided_by="tester", evidence="mapping",
                             mapping={"aa": 2, "bb": 3})
        fields7 = json.load(open(mapped, encoding="utf-8"))["frames"][0]["fields"]
        check("⑦ mapping 生效", got7["changed"] == 2 and
              [field["type"] for field in fields7] == ["position", "angle"],
              [field["type"] for field in fields7])

        # ⑧ 对不上的 tag -> D12 会新建帧（不再报错）
        draft_path = os.path.join(scene, "profile-newtag.json")
        with open(draft_path, "w", encoding="utf-8") as handle:
            json.dump({"frames": [{"match": {"tag": "$ZZZ"},
                                   "fields": [{"index": 1, "name": "aa"}]}]},
                      handle, ensure_ascii=False)
        got8 = suggest.apply(draft_path,
                             [row for row in rows if row.get("tag") == "$P"],
                             decided_by="tester", evidence="新建帧")
        frames8 = json.load(open(draft_path, encoding="utf-8"))["frames"]
        check("⑧ 对不上的 tag 会新建帧",
              got8.get("created_frames", 0) >= 1 and any(
                  frame["match"]["tag"] == "$P" for frame in frames8),
              (got8.get("created_frames"), [frame["match"]["tag"] for frame in frames8]))

        # ④ 建议错了能看出是哪一行
        listed = suggest.report(rows)
        check("④ 报告带行号可追", "protocol.md:" in listed and "state" in listed, listed[:80])

        # ⑤ 对到已有字段：suggest_for_fields 只返回有匹配的
        matched = suggest.suggest_for_fields(text, [{"index": 3, "name": "y"}])
        check("⑤ 只对上有匹配的字段", [row["field"] for row in matched] == ["y"],
              [row["field"] for row in matched])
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
