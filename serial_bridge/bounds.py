# -*- coding: utf-8 -*-
"""第三批 ⑤：视图自报边界（includes / excludes）。

规则（对面 10:40）：
  · includes 从**场景配置**来：profile 的 frames[]（标签 + 字段名）+ extra_polls 的字段
  · excludes 由"配置里没有的东西"来：没配 extra_polls -> 明确写
    "多路分速/单轮计数 不含，要查请开 E 轮询或 $D 流"
  · 不许凭空声称"已含"：全部按配置推导
"""
import io
import json
import os


def _scene_dir(paths, scene):
    try:
        from . import profile as profile_mod
        return profile_mod.scene_dir(paths, scene)
    except Exception:
        return ""


def _load_json(path):
    try:
        with io.open(path, encoding="utf-8-sig") as handle:
            return json.load(handle) or {}
    except (OSError, ValueError):
        return {}


def describe(paths, scene):
    """返回 {"includes": [...], "excludes": [...]}（尽量短，页面/返回各两行）。"""
    scene_dir = _scene_dir(paths, scene) if scene else ""
    includes = []
    excludes = []
    cfg = _load_json(os.path.join(scene_dir, "config.json")) if scene_dir else {}
    active = {}
    if scene_dir:
        for name in ("profile.json", "profile.draft.json"):
            got = _load_json(os.path.join(scene_dir, name))
            if got:
                active = got
                break

    for frame in active.get("frames") or []:
        tag = str((frame.get("match") or {}).get("tag") or "").strip()
        raw_names = [str(f.get("name") or "") for f in frame.get("fields") or []]
        names = [name for name in raw_names if name and not name.startswith("f")]
        if not names:                      # 没起过名就显示 f1/f2，别写"未命名字段"
            names = [name for name in raw_names if name][:3]
        if tag:
            includes.append("%s %s" % (tag, "/".join(names) or "（字段未命名）"))

    polls = cfg.get("extra_polls") or []
    if polls:
        fields = []
        for poll in polls:
            fields += list((poll.get("parse") or {}).get("fields") or [])
        includes.append("补采 %s（%s）" % (
            "、".join(str(poll.get("command") or "?") for poll in polls),
            "/".join(fields[:6]) or "未声明字段"))
    else:
        excludes.append("多路分速（本场景未配通道级轮询） / 单轮计数（没配 extra_polls，要查请开 E 轮询或 $D 流）")

    if not includes:
        includes.append("文本行（按行切分，字段未配置）")
    if not any("单轮" in item for item in includes):
        excludes.append("单轮累计（需要设备侧计数命令 + extra_polls 解析）")
    return {"includes": includes[:6], "excludes": excludes[:4]}
