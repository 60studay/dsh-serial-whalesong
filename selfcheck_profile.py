# -*- coding: utf-8 -*-
"""任务 12 判据：draft -> 人工确认 -> 激活（五条，逐条对面对 18:15 的要求）。

1. infer -> 生成 profile.draft.json，含 provenance/confidence/profile_version
2. 未确认前指纹不写
3. 确认后 profile.json 出现、status=confirmed、指纹写入
4. 已人工确认的字段再跑推断不被覆盖，冲突进 conflicts[]
5. 两遍推断幂等（除 at 时间戳）
"""
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import infer, profile  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


def sample(data):
    return {"sha256": hashlib.sha256(data).hexdigest(),
            "head_hex": data[:4].hex(" "), "lines": data.count(b"\n")}


def main():
    root = tempfile.mkdtemp(prefix="profile-")
    paths = {"runtime_root": root}
    scene_dir = os.path.join(root, "protocols", "test-scene")
    os.makedirs(scene_dir, exist_ok=True)
    data = b"".join(b"$P,%d,0,-1\r\n" % i for i in range(20))
    try:
        # ① draft 生成，带三样必填
        got = infer.infer(data)
        draft = profile.write_draft(scene_dir, got, sample(data))
        check("① 写了 profile.draft.json",
              os.path.isfile(profile.draft_path(scene_dir)), profile.draft_path(scene_dir))
        check("① status=draft", draft.get("status") == "draft", draft.get("status"))
        check("① profile_version 是整数",
              isinstance(draft.get("profile_version"), int), draft.get("profile_version"))
        prov = draft.get("provenance") or {}
        check("① provenance 有 source/by/at",
              prov.get("source") == "inferred" and prov.get("by") and prov.get("at"), prov)
        check("① provenance 带 sha256 与样本行数",
              len(prov.get("sample_sha256") or "") == 64 and prov.get("lines") == 20, prov)
        check("① 分帧方式写进了 splitter",
              (draft.get("splitter") or {}).get("mode") == "lines", draft.get("splitter"))

        # ② 未激活：没有 profile.json、没有指纹
        check("② 未确认时没有 profile.json",
              not os.path.isfile(profile.profile_path(scene_dir)))
        check("② 未确认时指纹不写", profile._read(profile.index_path(paths)) is None)

        # ⑤ 幂等：两遍推断除 at 外相同
        again = profile.write_draft(scene_dir, infer.infer(data), sample(data))
        a = dict(draft["provenance"]); b = dict(again["provenance"])
        a.pop("at", None); b.pop("at", None)
        check("⑤ 两遍推断幂等", a == b, (a, b))

        # ③ 激活
        ok, why = profile.activate(paths, scene_dir, baud=115200, by="human", note="自检")
        check("③ 激活成功", ok, why)
        saved = profile._read(profile.profile_path(scene_dir)) or {}
        check("③ status=confirmed", saved.get("status") == "confirmed", saved.get("status"))
        check("③ 留痕 confirmed.by", (saved.get("confirmed") or {}).get("by") == "human",
              saved.get("confirmed"))
        index = profile._read(profile.index_path(paths)) or {}
        check("③ 指纹写入", any(k.startswith("115200_") for k in index), index)
        check("③ 激活后 draft 清掉",
              not os.path.isfile(profile.draft_path(scene_dir)))

        # ④ 人工确认过的字段不被覆盖，冲突进 conflicts
        cur = dict(saved)
        cur["confirmed"] = {"by": "human", "at": cur.get("confirmed", {}).get("at"),
                            "note": "确认过 splitter", "fields": ["splitter"]}
        cur["splitter"] = {"mode": "lines", "sep": "\n"}      # 人改成了 LF
        profile._write(profile.profile_path(scene_dir), cur)
        merged = profile.merge(cur, {"splitter": {"mode": "lines", "sep": "\r\n"}})
        check("④ 人工确认的 splitter 不被覆盖",
              merged["splitter"] == {"mode": "lines", "sep": "\n"}, merged["splitter"])
        check("④ 冲突进了 conflicts",
              any(c["key"] == "splitter" for c in merged.get("conflicts") or []),
              merged.get("conflicts"))
        # ⑥ 状态三档（18:40）：frames 空 = incomplete；非空 = draft；确认后 = confirmed
        empty_draft = {"status": "draft", "frames": [], "splitter": {"mode": "raw"}}
        check("⑥ 无 frames -> incomplete",
              profile.status_of(empty_draft) == "incomplete", profile.status_of(empty_draft))
        with_frames = {"status": "draft", "frames": [{"match": {"tag": "$P"}}]}
        check("⑥ 有 frames 未确认 -> draft",
              profile.status_of(with_frames) == "draft", profile.status_of(with_frames))
        check("⑥ 有 confirmed 字段 -> confirmed",
              profile.status_of({"confirmed": {"by": "human"}, "frames": []}) == "confirmed")
        check("⑥ draft 里确实生成了 frames", bool(draft.get("frames")), draft.get("frames"))
        tags = {(f.get("match") or {}).get("tag") for f in draft.get("frames") or []}
        check("⑥ frames 按报文类型分开", "$P" in tags, tags)

        # ⑦ processed 不许用 draft/incomplete 当规则（用一个**没激活过**的新目录验）
        fresh = os.path.join(root, "protocols", "fresh-scene")
        profile.write_draft(fresh, got, sample(data))
        check("⑦ draft 不算 active", profile.load_active(fresh) is None,
              profile.load_active(fresh))
        check("⑦ confirmed 才算 active（激活后）",
              (profile.load_active(scene_dir) or {}).get("status") == "confirmed")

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
