# -*- coding: utf-8 -*-
"""`bridge.py profile` 的命令行入口（任务 12）。

三条动作：draft（从 capture 推断并写 profile.draft.json）/ show / activate。
**activate 是"人工确认"动作**：只能人（或人明确指示的 AI）调用。
"""
import hashlib
import os

from . import capture, infer, profile, raw_view
from .cli_base import _ok, _paths, _scene


def add_profile_parser(sub):
    node = sub.add_parser("profile")
    node.add_argument("--action", default="show", choices=["show", "draft", "activate"])
    node.add_argument("--scene", default="", help="场景名（draft/activate 必填）")
    node.add_argument("--channel", default="", help="从哪个通道取样本（默认场景解析出的口）")
    node.add_argument("--tail", type=int, default=300)
    node.add_argument("--baud", type=int, default=0)
    node.add_argument("--note", default="")
    # S4b：导入"AI/人写好的"候选（--from 指向一个 JSON 文件）
    node.add_argument("--from", dest="from_file", default="",
                      help="导入 JSON 候选（与 --action draft 连用）")
    node.add_argument("--source", default="ai", help="来源标记（默认 ai）")
    return node


def _scene_dir(paths, name):
    """场景目录：protocol_root 可能是**多个根用 ; 拼起来的**（2026-11-17 踩到），
    必须找"这个场景真的在哪个根下"，不能直接拼。"""
    for root in (paths.get("protocol_roots") or str(paths.get("protocol_root") or "").split(";")):
        root = str(root).strip()
        if root and os.path.isdir(os.path.join(root, name)):
            return os.path.join(root, name)
    root = str((paths.get("protocol_roots") or [paths.get("protocol_root") or ""])[0]).strip()
    return os.path.join(root, name)


def cmd_profile(paths, args):
    action = str(getattr(args, "action", "show") or "show")
    name = str(getattr(args, "scene", "") or "").strip()
    if not name:
        return _ok({"error": "需要 --scene（比如 --scene 示例设备）"})
    scene_dir = _scene_dir(paths, name)
    if action == "show":
        published = profile._read(profile.profile_path(scene_dir))
        draft = profile._read(profile.draft_path(scene_dir))
        return _ok({"scene": name,
                    "profile": published, "draft": draft,
                    "summary": profile.describe(published or draft)})
    if action == "draft":
        from_file = str(getattr(args, "from_file", "") or "").strip()
        if from_file:
            # S4b：导入 AI/人写好的候选（不推断，只校验形状 + 记 provenance）
            import json
            try:
                with open(from_file, encoding="utf-8-sig") as handle:
                    payload = json.load(handle)
            except (OSError, ValueError) as exc:
                return _ok({"ok": False, "error": "读不了候选文件：%s" % exc})
            try:
                draft = profile.import_draft(scene_dir, payload,
                                             source=str(getattr(args, "source", "ai") or "ai"),
                                             note=str(getattr(args, "note", "") or ""))
            except ValueError as exc:
                return _ok({"ok": False, "error": str(exc)})
            return _ok({"scene": name, "action": "draft", "draft": draft,
                        "summary": profile.describe(draft),
                        "note": "导入的是候选（draft/incomplete）；确认后才 activate"})
        channel = str(getattr(args, "channel", "") or "").strip() or name
        # bug 2：一天一个 capture 文件，"整份抽 400 行"会抽到别台设备的数据
        minutes = int(getattr(args, "minutes", 0) or 10)
        from_ms = int(getattr(args, "from_ms", 0) or 0)
        to_ms = int(getattr(args, "to_ms", 0) or 0)
        if not from_ms and not to_ms:
            from_ms, to_ms = capture.recent_window_ms(minutes)
        mixed = capture.recent_mixed(paths, channel, from_ms, to_ms)
        got = capture.read_any(paths, channel, from_ms, to_ms, 0)
        rows = raw_view.lines_of(got["chunks"])
        tail = int(getattr(args, "tail", 300) or 0)
        if tail > 0:
            rows = rows[-tail:]
        # 对面 17:05：跨 chunk 拼接必须保留分隔符，否则多行会被当成一行
        clean = []
        for row in rows:
            body = row["bytes"].replace(b"\r\n", b"\n").replace(b"\r", b"\n")
            for line in body.split(b"\n"):
                if line.strip():
                    clean.append(line)
        data = b"\n".join(clean) + b"\n"
        result = infer.infer(data)
        sample = {"sha256": hashlib.sha256(data).hexdigest(),
                  "head_hex": data[:4].hex(" "), "lines": len(rows)}
        draft = profile.write_draft(scene_dir, result, sample)
        out = {"scene": name, "action": "draft", "draft": draft,
               "summary": profile.describe(draft),
               "window_ms": [from_ms, to_ms], "mixed": mixed,
               "note": "draft 不会被 processed 采用；确认后跑 --action activate"}
        if mixed.get("warn"):
            out["warning"] = mixed["warn"]
        return _ok(out)
    if action == "activate":
        baud = int(getattr(args, "baud", 0) or 0)
        ok, why = profile.activate(paths, scene_dir, baud=baud, by="human",
                                   note=str(getattr(args, "note", "") or ""))
        return _ok({"scene": name, "action": "activate", "ok": bool(ok), "note": why})
    return _ok({"error": "action 只能是 show / draft / activate"})
