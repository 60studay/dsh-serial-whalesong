# -*- coding: utf-8 -*-
"""`bridge.py help`：速查（1~2K 字符）。"""

import io


def add_help_parser(sub):
    node = sub.add_parser("help", help="速查：常用能力与典型命令（1~2K）")
    node.add_argument("--scene", default="")
    node.add_argument("--topic", default="")   # S1：tools = 列工具清单
    return node


GROUP_HINT = {
    "scene": "场景管理（建/查/建议/拒绝）",
    "web": "串口页面 / 托管",
    "guard": "值守 / 守护",
    "probe": "设备探针",
    "kb": "知识库检索",
    "index": "事件索引 / 回放",
}


def _tools_index(root):
    """S1：列出"已加载（core）"和"未加载（其余）"的工具，并说明怎么开。"""
    import glob
    import json
    import os
    import re

    profile_path = os.path.join(root, "tools", "tool-profile.json")
    try:
        with io.open(profile_path, encoding="utf-8") as handle:
            core = json.load(handle).get("core") or []
    except (OSError, ValueError):
        core = []
    found = {}
    for path in glob.glob(os.path.join(root, "tools", "*.js")):
        text = io.open(path, encoding="utf-8").read()
        group = os.path.splitext(os.path.basename(path))[0]
        for name in re.findall(r"name:\s*'(serial_[a-z_]+)'", text):
            found[name] = group
    loaded = [name for name in core if name in found]
    rest = sorted(name for name in found if name not in loaded)
    lines = []
    lines.append("已加载（%d 个，core）" % len(loaded))
    for name in loaded:
        lines.append("  · %s" % name)
    if rest:
        lines.append("")
        lines.append("默认不加载（%d 个）—— 要开就把插件配置 toolProfile 设成 full，"
                     "或直接点名要哪个：" % len(rest))
        groups = {}
        for name in rest:
            groups.setdefault(found.get(name, "other"), []).append(name)
        for group in sorted(groups):
            hint = GROUP_HINT.get(group, group)
            lines.append("  [%s] %s" % (hint, "、".join(groups[group])))
    else:
        lines.append("")
        lines.append("当前是 full 模式：全部工具都已加载。")
    lines.append("")
    lines.append("注意：core 模式只有 %d 个工具进上下文（省 token）；"
                 "没列出的能力不是不存在，是没加载。" % len(loaded))
    return "\n".join(lines)


def cmd_help(paths, args):
    from . import cli_base, helpdoc

    topic = str(getattr(args, "topic", "") or "").strip().lower()
    if topic == "tools":
        import os
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        text = _tools_index(root)
        return cli_base._ok({"text": text, "chars": len(text)})

    text = helpdoc.help_text(paths.get("runtime_root") or "", paths)
    scene = str(getattr(args, "scene", "") or "").strip()
    if scene:
        extra = helpdoc.extend_for_scene(paths, scene)
        if extra:
            text = text + "\n" + extra
    return cli_base._ok({"text": text, "chars": len(text)})
