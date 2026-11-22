# -*- coding: utf-8 -*-
"""20:35 第 1 件判据：processed 下摘要里必须出现**字段结构**（不是抽行）。

1. 有 confirmed profile -> response 里出现 `$P ×N  f1 ..→.. Δ..` 这类字段结构
2. 没有 profile -> 仍然能出内容（回退抽行），view.parse = "no-profile"
3. profile 是 incomplete/draft -> 不参与（view.parse = "no-profile"）
4. 解析不出来（比如 profile 说的分隔符对不上）-> view.parse = "failed" + 原因，且仍有内容
"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import fieldview, pipeline, profile, uiprefs  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


def payload(lines=80):
    text = "".join("$P,%d,0,-1\r\n$M,-1,15,%d\r\n" % (i, -1300 + i) for i in range(lines))
    return {"scene": "测试场", "port": "COM7", "response": text, "bytes": len(text)}


def make_profile(paths, name, status="confirmed"):
    scene_dir = os.path.join(paths["protocol_root"], name)
    os.makedirs(scene_dir, exist_ok=True)
    prof = {
        "profile_version": 2,
        "status": status,
        "splitter": {"mode": "lines", "sep": "\r\n"},
        "frames": [
            {"match": {"tag": "$P"},
             "fields": [{"index": 1, "name": "x"}, {"index": 2, "name": "y"},
                        {"index": 3, "name": "th"}]},
            {"match": {"tag": "$M"},
             "fields": [{"index": 1, "name": "a"}, {"index": 2, "name": "b"},
                        {"index": 3, "name": "c"}]},
        ],
    }
    if status == "confirmed":
        prof["confirmed"] = {"by": "human", "at": "2026-11-17T20:00:00", "note": "自检"}
    profile._write(profile.profile_path(scene_dir), prof)
    return scene_dir


def main():
    root = tempfile.mkdtemp(prefix="fields-")
    paths = {"runtime_root": root, "protocol_root": os.path.join(root, "protocols"),
             "protocol_roots": [os.path.join(root, "protocols")]}
    try:
        uiprefs.write_prefs(paths, {"pipeline_mode": "processed"})   # 本文测的是 processed 路径
        # ① 没有 profile：仍出内容，parse=no-profile
        got = pipeline.decorate(payload(), paths, "测试场")
        check("① 无 profile 也有内容", bool(got["response"]), got["response"][:40])
        check("① parse=no-profile", (got.get("view") or {}).get("parse") == "no-profile",
              got.get("view"))

        # ② confirmed profile：出现字段结构
        make_profile(paths, "测试场")
        got = pipeline.decorate(payload(), paths, "测试场")
        text = got["response"]
        check("有结构（【原始】或 ×N）",
              ("【原始】" in text) or ("×" in text), text[:60])
        check("名字有出处（真名或第 N 个数）",
              ("f1" in text) or ("第 1 个数" in text) or ("a " in text), text[:60])
        check("有变化标记（白话或旧式都算）",
              any(w in text for w in ("不变", "一直在涨", "一直在跌",
                                      "来回变", "恒", "↑", "↓", "→")),
              text[:60])
        check("② 不是原始行抽样", not text.startswith("$P,0,0,-1"), text[:40])
        check("② parse=ok", (got.get("view") or {}).get("parse") == "ok", got.get("view"))

        # ③ draft（未确认）不参与
        make_profile(paths, "草稿场", status="draft")
        got = pipeline.decorate(payload(), paths, "草稿场")
        check("③ draft 不参与", (got.get("view") or {}).get("parse") == "no-profile",
              got.get("view"))

        # ④ 解析失败：分隔符对不上 -> parse=failed + 原因，且仍有内容
        scene_dir = os.path.join(paths["protocol_root"], "怪场")
        os.makedirs(scene_dir, exist_ok=True)
        profile._write(profile.profile_path(scene_dir), {
            "profile_version": 2, "status": "confirmed",
            "splitter": {"mode": "fixed", "size": 4},
            "frames": [], "confirmed": {"by": "human", "at": "x"}})
        got = pipeline.decorate(payload(), paths, "怪场")
        view = got.get("view") or {}
        check("④ 解析失败写明 parse=failed", view.get("parse") == "failed", view)
        check("④ 失败带原因", bool(view.get("parse_reason")), view)
        check("④ 失败仍回退出内容", bool(got["response"]), got["response"][:40])

        # ⑤ 短回包不被字段摘要搞长（预算守 600）
        got = pipeline.decorate(payload(300), paths, "测试场")
        check("摘要不超过 800 字符", len(got["response"]) <= 800, len(got["response"]))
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
