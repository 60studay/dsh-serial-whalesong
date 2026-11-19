# -*- coding: utf-8 -*-
"""`bridge.py ask`：推断不出来时，把"值得看的那点材料"整理成问题交给 AI（S4b）。

它不是"再猜一次"，而是把样本压到 600 字 + 说清缺什么 + 给回答格式，
让人（或 AI）用领域知识补上，然后 `profile --action draft --from` 导入。
"""
from . import ask_ai, capture, infer, raw_view
from .cli_base import _ok


def add_ask_parser(sub):
    node = sub.add_parser("ask")
    node.add_argument("--channel", default="", help="从哪个通道取样本（比如 COM7）")
    node.add_argument("--scene", default="", help="只用于把问题包标上场景名")
    node.add_argument("--from-ms", type=int, default=0)
    node.add_argument("--to-ms", type=int, default=0)
    node.add_argument("--tail", type=int, default=200)
    node.add_argument("--format", default="text", choices=["text", "json"])
    return node


def cmd_ask(paths, args):
    channel = str(getattr(args, "channel", "") or "").strip()
    if not channel:
        return _ok({"error": "需要 --channel（比如 COM7）"})
    from_ms = int(getattr(args, "from_ms", 0) or 0)
    to_ms = int(getattr(args, "to_ms", 0) or 0)
    if not from_ms and not to_ms:
        from_ms, to_ms = capture.recent_window_ms(int(getattr(args, "minutes", 0) or 10))
    mixed = capture.recent_mixed(paths, channel, from_ms, to_ms)
    got = capture.read_any(paths, channel, from_ms, to_ms, 0)
    rows = raw_view.lines_of(got["chunks"])
    tail = int(getattr(args, "tail", 200) or 0)
    if tail > 0:
        rows = rows[-tail:]
    data = b"\n".join(row["bytes"] for row in rows)
    inferred = infer.infer(data) if data else {}
    # A3：先找该场景的 confirmed profile，有就不再问 frames
    active = None
    scene_name = str(getattr(args, "scene", "") or "")
    if scene_name:
        try:
            from . import profile as profile_mod
            folder = profile_mod.scene_dir(paths, scene_name)
            active = profile_mod.load_active(folder) if folder else None
        except Exception:
            active = None
    # 新需求【2】（对面 02:50）：先按阈值判"要不要问"，再决定怎么问
    from . import confidence
    decision = confidence.decide(inferred, paths["runtime_root"], channel=channel, data=data)
    if decision.get("action") == "accept":
        return _ok({"action": "accept", "decision": decision,
                    "message": "置信够高，直接采信，不用问（要建 draft 请用 profile --action draft）",
                    "infer": {k: (v.decode("latin-1") if isinstance(v, (bytes, bytearray)) else v)
                              for k, v in (inferred or {}).items()}})
    if decision.get("action") == "skip":
        return _ok({"action": "skip", "decision": decision,
                    "message": decision.get("reason")})
    result = ask_ai.pack(data, inferred, scene=scene_name,
                         channel=channel, profile=active)
    # 低置信要**明说**"这是低置信"，别让 AI 以为结论已经定了
    if decision.get("band") == "low":
        result["question"] = ("（低置信，请先确认或纠正）" + str(result.get("question") or ""))
    result["decision"] = decision
    confidence.mark_asked(paths["runtime_root"], decision, channel=channel,
                          scene=scene_name)
    # JSON 里不能有 bytes：infer 的 sep/header 转成可读形式
    info = dict(result.get("infer") or {})
    if isinstance(info.get("sep"), (bytes, bytearray)):
        info["sep"] = info["sep"].decode("latin-1")
    if isinstance(info.get("header"), (bytes, bytearray)):
        info["header"] = info["header"].hex(" ")
    result["infer"] = info
    result["window_ms"] = [from_ms, to_ms]
    if mixed.get("warn"):
        result["warning"] = mixed["warn"]
    if str(getattr(args, "format", "text")) == "json":
        return _ok(result)
    return _ok({"summary": ask_ai.render(result), **result})
