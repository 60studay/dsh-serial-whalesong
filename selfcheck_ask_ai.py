# -*- coding: utf-8 -*-
"""S4b 判据：问 AI 兜底（问题包要够小、说清缺什么；导入的候选能被 validator 读）。

1. 推断不出来时，问题包给出 sample_text <=600 字、sha256、缺什么、回答格式
2. 问题包不把整段原始数据塞进去（否则"问 AI"就等于把上下文烧光）
3. 导入的候选：provenance.source=ai、status=draft/incomplete、能被 load_active 判为"未确认"
4. 形状不对（缺 splitter.mode）要报错，不写盘
"""
import io
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import ask_ai, infer, profile  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


def main():
    root = tempfile.mkdtemp(prefix="askai-")
    paths = {"runtime_root": root, "protocol_root": os.path.join(root, "protocols"),
             "protocol_roots": [os.path.join(root, "protocols")]}
    try:
        # 一段"看不懂"的二进制
        data = bytes([(i * 37 + 11) % 256 for i in range(400)])
        inferred = infer.infer(data)
        got = ask_ai.pack(data, inferred, scene="怪设备", channel="COM9")

        check("① 样本被截到 600 字内", len(got["sample_text"]) <= 600, len(got["sample_text"]))
        check("① 不给整段原始数据", got["sample_bytes"] == 400 and len(got["sample_hex"]) <= 240)
        check("① 带 sha256", len(got["sha256"]) == 64, got["sha256"])
        check("① 说清缺什么", bool(got["missing"]), got["missing"])
        check("① 给出回答格式", "profile --action draft" in got["how_to_answer"], got["how_to_answer"])
        check("① 能渲染成人话", "问 AI" in ask_ai.render(got), ask_ai.render(got))

        # ② 导入 AI 写的候选：source=ai、不能直接当规则
        scene_dir = os.path.join(paths["protocol_root"], "怪设备")
        candidate = {"splitter": {"mode": "header", "header": "aa 55"},
                     "frames": [{"match": {"tag": "AA55"},
                                 "fields": [{"index": 1, "name": "cmd"}]}],
                     "notes": "看首字节像帧头"}
        draft = profile.import_draft(scene_dir, candidate, source="ai")
        check("② 来源标成 ai", (draft.get("provenance") or {}).get("source") == "ai",
              draft.get("provenance"))
        check("② 状态是 draft（有 frames）", draft.get("status") == "draft", draft.get("status"))
        check("② 不参与规则", profile.load_active(scene_dir) is None,
              profile.load_active(scene_dir))
        check("② 落盘了", os.path.isfile(profile.draft_path(scene_dir)))

        # ③ 只有分帧、没有 frames -> incomplete
        only_splitter = profile.import_draft(scene_dir, {"splitter": {"mode": "lines"}})
        check("③ 无 frames -> incomplete", only_splitter.get("status") == "incomplete",
              only_splitter.get("status"))

        # ④ 形状不对要报错、不写盘
        before = io.open(profile.draft_path(scene_dir), encoding="utf-8").read()
        try:
            profile.import_draft(scene_dir, {"frames": []})
            check("④ 缺 splitter.mode 要报错", False, "没有报错")
        except ValueError as exc:
            check("④ 缺 splitter.mode 要报错", "splitter.mode" in str(exc), str(exc))
        after = io.open(profile.draft_path(scene_dir), encoding="utf-8").read()
        check("④ 报错时不覆盖旧 draft", before == after)
        # ⑤ 10:05 对面那四条：问题文案必须跟 infer 结果一致
        lines_data = b"".join(b"$P,%d,0,-1\r\n$M,-1,15,%d\r\n" % (i, i) for i in range(60))
        lines_infer = infer.infer(lines_data)
        lines_pack = ask_ai.pack(lines_data, lines_infer, scene="文本行", channel="COM1")
        check("⑤ 文本行不写'推断不出'",
              "推断不出分帧方式" not in lines_pack["question"], lines_pack["question"])
        check("⑤ 文本行说'已经推到'", "已经推到" in lines_pack["question"],
              lines_pack["question"])
        check("⑤ 文本行问题里带 lines", "lines" in lines_pack["question"],
              lines_pack["question"])

        # ⑥ 随机二进制：才说"推断不出"，且 hex 非空
        noise = bytes([(i * 91 + 7) % 256 for i in range(300)])
        noise_pack = ask_ai.pack(noise, infer.infer(noise), scene="噪声", channel="COM2")
        check("⑥ 噪声说'推断不出'", "推断不出分帧方式" in noise_pack["question"],
              noise_pack["question"])
        check("⑥ 噪声带 hex", bool(noise_pack["sample_hex"]), noise_pack["sample_hex"][:20])

        # ⑦ missing 要真的列出缺什么（frames/fields）
        check("⑦ 文本行缺 fields", any("field" in item.lower() or "frames" in item.lower()
                                       for item in lines_pack["missing"]),
              lines_pack["missing"])

        # ⑧ infer 与 ask.infer 逐字段一致（今天一致，以后别漂）
        subset = {k: lines_infer.get(k) for k in lines_pack["infer"]}
        check("⑧ infer 两处一致", subset == lines_pack["infer"], (subset, lines_pack["infer"]))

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
