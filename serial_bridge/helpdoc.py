# -*- coding: utf-8 -*-
"""N21：速查（L2 层）。

目标：AI 不必读全文档，一次 help 就能拿到"有哪些能力、怎么调、典型命令"，
正文控制在 1~2K 字符（超了就等于把文档塞回上下文）。
"""
import io
from .swallow import swallow
import os

MAX_CHARS = 2000
MIN_CHARS = 800

SECTIONS = (
    ("读数据", (
        ("serial_raw", "按时间区间取原始字节：--channel COM7 --from-ms … --to-ms …"),
        ("serial_window", "自适应窗口读一次（只交整行）：window --channel COM7"),
        ("serial_live", "现场连收 N 秒给摘要（不占口）：live --channel COM7 --seconds 5"),
        ("ladder", "升级链（索引->取数->回取->补采）：ladder --channel COM7 --question \"…\""),
    )),
    ("发命令", (
        ("serial_send", "发一条：send --scene 示例设备 --command P"),
        ("serial_seq", "连发多条给耗时：seq --scene X --commands \"A|W 300 300 300 300|X\""),
        ("serial_diff", "和上次比：diff --scene X --command P"),
    )),
    ("索引与线索", (
        ("index", "建/取/查：index --action build|fetch|query|mark|marks|bypass|recent"),
        ("segments", "按段摘要：segments --channel COM7 --from-ms … --to-ms …"),
        ("events", "事件流：events --channel COM7"),
    )),
    ("场景与配置", (
        ("serial_scene_create", "建场景（可带 prompt / extra_polls）"),
        ("serial_info", "看场景：info --scene X（回 prompt_text / extra_polls / commands）"),
        ("poll", "补采状态：poll --action status|start|stop"),
    )),
    ("窗口与口子", (
        ("ai-knobs", "state/ai-knobs.json 六个键：read_seconds/window_hint/watch_for/monitor_s/detail/note"),
        ("calib", "调窗记录：state/calib.jsonl；报告看够用率 vs t"),
    )),
)


def help_text(runtime_root="", paths=None):
    """生成速查正文（1~2K 字符，超了截断并给 -v 提示）。"""
    lines = ["〔鲸歌速查〕常用能力（要细节用 serial_kb_search 或 --help）",
             "## 第一次用（三步）",
             "- 1) 插上设备，发一条命令看有没有回包",
             "- 2) 告诉我这台设备的指令集/上报帧格式，我建场景（scene-create）",
             "- 3) 跑 scene-check 看还缺什么（字段名/类型/单位/状态帧/确认句）"]
    for title, items in SECTIONS:
        lines.append("## " + title)
        for name, usage in items:
            lines.append("- %s：%s" % (name, usage))
    text = "\n".join(lines)
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS - 20] + "\n…（更长用 --help）"
    return text


def stats(paths=None):
    """自报：正文长度、段落数（自检/调试用）。"""
    text = help_text()
    return {"chars": len(text), "sections": len(SECTIONS),
            "min_ok": len(text) >= MIN_CHARS, "max_ok": len(text) <= MAX_CHARS}


def extend_for_scene(paths, scene=""):
    """场景相关的补充（有 profile 报字段，有 extra_polls 报补采）。"""
    extra = []
    try:
        from . import bounds
        scope = bounds.describe(paths or {}, scene)
        if scope.get("includes"):
            extra.append("本场景字段：" + "；".join(scope["includes"][:3]))
        if scope.get("excludes"):
            extra.append("本场景不含：" + "；".join(scope["excludes"][:2]))
    except Exception as exc:  swallow("helpdoc.py:76", exc)
    return "\n".join(extra)
