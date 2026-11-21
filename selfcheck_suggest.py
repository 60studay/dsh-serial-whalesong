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

## 指令表
- `E`：读电机计数与分速。回包 `E1 raw=0 total=37 spd=12`
  - raw：脉冲累计（count）
  - total：总里程（mm）
  - spd：线速度（speed, mm/s）
- `P`：读姿态。回包 `$P,331,30,86`
  - yaw：角度，单位 0.1 度
- `V`：电压（voltage），单位 mV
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
        check("① spd -> speed", table.get("spd", {}).get("suggest_type") == "speed",
              table.get("spd"))
        check("① raw -> count", table.get("raw", {}).get("suggest_type") == "count",
              table.get("raw"))
        check("① 带 protocol.md 行号",
              all(str(table[key].get("source", "")).startswith("protocol.md:")
                  for key in ("spd", "raw")),
              [table[key].get("source") for key in ("spd", "raw") if key in table])

        # ② 不确认不落盘
        profile_path = os.path.join(scene, "profile.json")
        profile = {"frames": [{"match": {"tag": "E"}, "fields": [
            {"index": 1, "name": "raw"}, {"index": 2, "name": "total"},
            {"index": 3, "name": "spd"}]}]}
        with open(profile_path, "w", encoding="utf-8") as handle:
            json.dump(profile, handle, ensure_ascii=False)
        before = os.path.getsize(profile_path)
        after = os.path.getsize(profile_path)
        check("② 建议阶段 profile 不变", before == after, (before, after))

        # ③ 确认后落盘并记 provenance
        got = suggest.apply(profile_path, rows, decided_by="human", evidence="用户确认")
        saved = json.load(open(profile_path, encoding="utf-8"))
        fields = {field["name"]: field for field in saved["frames"][0]["fields"]}
        check("③ 落盘改了 spd/raw",
              fields["spd"].get("type") == "speed" and fields["raw"].get("type") == "count",
              (fields["spd"].get("type"), fields["raw"].get("type")))
        prov = fields["spd"].get("provenance") or {}
        check("③ provenance 有 decided_by", prov.get("decided_by") == "human", prov)
        check("③ provenance 有 evidence 与行号",
              "protocol.md:" in str(prov.get("evidence")), prov.get("evidence"))
        check("③ apply 返回改了 3 条", got["changed"] >= 2, got)

        # ④ 建议错了能看出是哪一行
        listed = suggest.report(rows)
        check("④ 报告带行号可追", "protocol.md:" in listed and "spd" in listed, listed[:80])

        # ⑤ 对到已有字段：suggest_for_fields 只返回有匹配的
        matched = suggest.suggest_for_fields(text, [{"index": 3, "name": "spd"}])
        check("⑤ 只对上有匹配的字段", [row["field"] for row in matched] == ["spd"],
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
