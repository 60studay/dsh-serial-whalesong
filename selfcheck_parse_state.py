# -*- coding: utf-8 -*-
"""A1/A2/A3 判据：解析四态 + observe 文案 + ask 先看 confirmed profile。"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import ask_ai, fieldview, infer, observe, parse_state, pipeline, profile, uiprefs  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


def payload(lines=40):
    text = "".join("$P,%d,0,-1\r\n$M,-1,15,%d\r\n" % (i, -1300 + i) for i in range(lines))
    return {"scene": "A场", "port": "COM7", "response": text, "bytes": len(text)}


def make_profile(paths, name):
    folder = os.path.join(paths["protocol_root"], name)
    os.makedirs(folder, exist_ok=True)
    profile._write(profile.profile_path(folder), {
        "profile_version": 2, "status": "confirmed",
        "splitter": {"mode": "lines", "sep": "\r\n"},
        "frames": [{"match": {"tag": "$P"}, "fields": [{"index": 1, "name": "x"}]},
                   {"match": {"tag": "$M"}, "fields": [{"index": 3, "name": "v"}]}],
        "confirmed": {"by": "human", "at": "x"}})


def main():
    root = tempfile.mkdtemp(prefix="parse4-")
    paths = {"runtime_root": root, "protocol_root": os.path.join(root, "protocols"),
             "protocol_roots": [os.path.join(root, "protocols")]}
    try:
        uiprefs.write_prefs(paths, {"pipeline_mode": "processed"})
        make_profile(paths, "A场")

        # A1-① 正常遥测：ok
        got = pipeline.decorate(payload(), paths, "A场")
        check("A1 正常遥测=ok", (got.get("view") or {}).get("parse") == "ok", got.get("view"))

        # A1-② V 那种回包（没有 profile 认识的帧）-> no-match，不是 failed
        v = {"scene": "A场", "port": "COM7", "response": "OK VER stc8g-lab v5\r\n",
             "bytes": 22}
        got_v = pipeline.decorate(v, paths, "A场")
        state = (got_v.get("view") or {}).get("parse")
        check("A1 V 回包=no-match", state == "no-match", state)
        check("A1 no-match 不算 failed", state != "failed", state)

        # A1-③ 部分行落进已知帧 -> partial
        mixed = dict(payload())
        mixed["response"] = mixed["response"] + "OK TELEM 1\r\nHELLO\r\n"
        got_m = pipeline.decorate(mixed, paths, "A场")
        check("A1 混合样本=partial", (got_m.get("view") or {}).get("parse") == "partial",
              (got_m.get("view") or {}).get("parse"))

        # A1-④ 分帧方式不支持 -> failed
        folder = os.path.join(paths["protocol_root"], "B场")
        os.makedirs(folder, exist_ok=True)
        profile._write(profile.profile_path(folder), {
            "profile_version": 2, "status": "confirmed",
            "splitter": {"mode": "fixed", "size": 4}, "frames": [],
            "confirmed": {"by": "human", "at": "x"}})
        got_f = pipeline.decorate(dict(payload(), scene="B场"), paths, "B场")
        check("A1 不支持的分帧=failed", (got_f.get("view") or {}).get("parse") == "failed",
              (got_f.get("view") or {}).get("parse"))

        # A2 observe 文案：no-match 不能说成"解析失败"
        observe.remember(paths, {"mode": "fields", "parse": "no-match",
                                 "before": 22, "after": 22})
        line = observe.render_line(observe.panel(paths, "A场", "COM7"))
        check("A2 no-match 用人话", "没有匹配帧" in line, line)
        check("A2 不写解析失败", "解析失败" not in line, line)

        # A3 ask：有 confirmed profile 时不再问 frames
        data = b"".join(b"$P,%d,0,-1\r\n" % i for i in range(30))
        inferred = infer.infer(data)
        active = profile.load_active(os.path.join(paths["protocol_root"], "A场"))
        pack_with = ask_ai.pack(data, inferred, scene="A场", channel="COM7", profile=active)
        check("A3 有 profile 时不问 frames",
              "frames[]" not in pack_with["question"], pack_with["question"])
        check("A3 提到已有 confirmed profile",
              "confirmed profile" in pack_with["question"], pack_with["question"])
        pack_without = ask_ai.pack(data, inferred, scene="A场", channel="COM7")
        check("A3 没 profile 时仍问 frames",
              "frames[]" in pack_without["question"], pack_without["question"])

        # 四态标签
        check("A2 四态标签齐全",
              all(parse_state.label(s) for s in parse_state.STATES), parse_state.STATES)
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
