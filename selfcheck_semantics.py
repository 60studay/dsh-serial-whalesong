# -*- coding: utf-8 -*-
"""W3 自检（4 条判据）+ 静默回归（对面 09:10 的隐患）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import reader, semantics  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    specs = [
        {"match": {"tag_re": r"^\$([A-Za-z])(\d+),", "ch_group": 2}, "type": "raw",
         "shape": "numbers", "mode_after": "A"},
        {"match": {"tag_re": r"^\$([A-Za-z])(\d+),", "ch_group": 2, "tag": "$D"},
         "type": "position", "shape": "numbers", "mode_before": "A"},
        {"match": {"tag_re": r"^T(\d+)=", "ch_group": 1, "tag": "T"}, "type": "temperature",
         "shape": "keyvalue"},
    ]
    sem = semantics.Semantics(specs)

    # ① 两条不同 tag 共存
    sem.note_command("A")
    got = sem.parse_many(["$D1,10,20", "T2=25.5"])
    tags = [row.get("tag") for row in got["known"]]
    check("① 两种 tag 共存", "D" in tags and "T" in tags, tags)

    # ② mode_after 生效：A 之后 $D 走第一条（type=raw），A 之前走第二条（position）
    sem2 = semantics.Semantics(specs)
    before_a = sem2.parse("$D1,10,20")
    sem2.note_command("A")
    after_a = sem2.parse("$D1,10,20")
    check("② A 前后 type 不同",
          before_a.get("type") == "position" and after_a.get("type") == "raw",
          (before_a.get("type"), after_a.get("type")))

    # ③ 未知帧：原文可见、不进统计、pending 有样本
    res = sem.parse_many(["AB 500"])
    check("③ 未知帧原文可见", res["unknown"] and res["unknown"][0]["raw"] == "AB 500",
          res["unknown"][:1])
    check("③ 不进统计", all(row.get("matched") for row in res["known"]) and
          not any(row.get("raw") == "AB 500" for row in res["known"]), "")
    pend = [cell for cell in res["pending"] if cell["sample"] == "AB 500"]
    check("③ pending 含样本与首次时间",
          bool(pend) and "first_seen" in pend[0] and pend[0]["count"] >= 1, pend[:1])

    # ④ 升类型后重解析 -> 进统计、pending 消失
    sem.upgrade("AB 500", "count", tag="AB")
    again = sem.parse("AB 500")
    check("④ 升级后能解析", again.get("matched") is True, again)
    check("④ pending 里没了", "AB 500" not in sem.pending, list(sem.pending))

    # ⑨ mode_after 写成列表：任一命中即可（对面 09:55 问题 1）
    list_spec = [{"match": {"tag_re": r"^\$P,(\d+)$"}, "type": "position",
                  "shape": "numbers", "mode_after": ["A", "W"]}]
    sem3 = semantics.Semantics(list_spec)
    sem3.note_command("W")
    check("⑨ 列表里任一命中", sem3.parse("$P,3").get("matched") is True, sem3.parse("$P,3"))
    sem4 = semantics.Semantics(list_spec)
    sem4.note_command("X")
    check("⑨ 列表外不命中", sem4.parse("$P,3").get("matched") is False, sem4.parse("$P,3"))
    bad_mode = None
    try:
        semantics.Semantics([{"mode_after": 123}])
    except Exception as exc:
        bad_mode = str(exc)
    check("⑨ 数字 mode 报错", bool(bad_mode) and "字符串或字符串列表" in bad_mode, bad_mode)

    # ⑩ tag 取字面前缀；parse 返回 spec/fields
    tag_only = semantics.Semantics([{"match": {"tag_re": r"^\$P,(\d+)$"},
                                     "type": "position", "shape": "numbers",
                                     "fields": [{"name": "x"}]}])
    row = tag_only.parse("$P,3")
    check("⑩ tag 取字面前缀", row.get("tag") == "$P", row.get("tag"))
    check("⑩ 返回带 spec", row.get("spec") == "$P/position", row.get("spec"))
    check("⑩ 返回带 fields", row.get("fields") == {"x": "3"}, row.get("fields"))

    # ⑤ 静默回归：0 行不动 t、不写 calib
    import tempfile, shutil, json
    root = tempfile.mkdtemp(prefix="w3-")
    try:
        paths = {"runtime_root": root}
        first = reader.read_window(paths, "NOPE", seconds=5)
        second = reader.read_window(paths, "NOPE", seconds=5)
        check("⑤ 静默不放大窗口", first["window_s"] == second["window_s"] == 5.0,
              (first["window_s"], second["window_s"]))
        check("⑤ 静默有说明", "未计入窗口学习" in (first.get("note") or ""), first.get("note"))
        calib = os.path.join(root, "state", "calib.jsonl")
        check("⑤ 静默不写 calib", not os.path.isfile(calib), "calib 被写了")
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
