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
        return _ok({"error": "需要 --scene（比如 --scene 车底盘）"})
    scene_dir = _scene_dir(paths, name)
    if action == "show":
        published = profile._read(profile.profile_path(scene_dir))
        draft = profile._read(profile.draft_path(scene_dir))
        return _ok({"scene": name,
                    "profile": published, "draft": draft,
                    "summary": profile.describe(published or draft)})
    if action == "draft":
        channel = str(getattr(args, "channel", "") or "").strip() or name
        got = capture.read_any(paths, channel, 0, 0, 0)
        rows = raw_view.lines_of(got["chunks"])
        tail = int(getattr(args, "tail", 300) or 0)
        if tail > 0:
            rows = rows[-tail:]
        data = b"\n".join(r["bytes"] for r in rows)
        result = infer.infer(data)
        sample = {"sha256": hashlib.sha256(data).hexdigest(),
                  "head_hex": data[:4].hex(" "), "lines": len(rows)}
        draft = profile.write_draft(scene_dir, result, sample)
        return _ok({"scene": name, "action": "draft", "draft": draft,
                    "summary": profile.describe(draft),
                    "note": "draft 不会被 processed 采用；确认后跑 --action activate"})
    if action == "activate":
        baud = int(getattr(args, "baud", 0) or 0)
        ok, why = profile.activate(paths, scene_dir, baud=baud, by="human",
                                   note=str(getattr(args, "note", "") or ""))
        return _ok({"scene": name, "action": "activate", "ok": bool(ok), "note": why})
    return _ok({"error": "action 只能是 show / draft / activate"})
