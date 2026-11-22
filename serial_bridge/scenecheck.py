# -*- coding: utf-8 -*-
"""D8：场景体检（scene_check）。

一次跑完，逐条列出"缺什么 + 影响 + 怎么补"：
  字段名是 f1/f2/f3 / 字段没 type / 没 unit / 没有状态帧 / 缺 ack_pattern /
  com 写死 / extra_polls 有但 parse 空 / protocol.md 没写关键约定
每条给 {id, problem, impact, fix, fix_file}，可直接照着改。
"""
import io
import json
import os
import re

AUTO_NAME = re.compile(r"^f\d+$")


def _read_json(path):
    try:
        with io.open(path, encoding="utf-8-sig") as handle:
            return json.load(handle) or {}
    except (OSError, ValueError):
        return {}


def _scene_dir(paths, scene):
    try:
        from . import profile as profile_mod
        return profile_mod.scene_dir(paths, scene)
    except Exception:
        return ""


def check(paths, scene):
    """返回 {"issues": [...], "score": 0..100, "text": 人读清单}。"""
    name = str(scene or "").strip()
    scene_dir = _scene_dir(paths, name) if name else ""
    if not scene_dir or not os.path.isdir(scene_dir):
        return {"issues": [{
            "id": "no-scene", "problem": "这台设备还没建场景",
            "impact": "算不了数值、认不出字段，只能看原文",
            "fix": "告诉我指令集/上报帧格式，我用 scene-create 建一个",
            "fix_file": "protocols/<场景>/config.json"}],
            "score": 0, "text": "这台设备还没建场景 —— 建了之后才能算数值、认字段"}

    cfg = _read_json(os.path.join(scene_dir, "config.json"))
    profile = _read_json(os.path.join(scene_dir, "profile.json")) or _read_json(
        os.path.join(scene_dir, "profile.draft.json"))
    protocol_path = os.path.join(scene_dir, "protocol.md")
    protocol = ""
    if os.path.isfile(protocol_path):
        try:
            with io.open(protocol_path, encoding="utf-8") as handle:
                protocol = handle.read()
        except OSError:
            protocol = ""

    issues = []
    fields = [field for frame in (profile.get("frames") or [])
              for field in (frame.get("fields") or [])]
    tags = ["$" + str((frame.get("match") or {}).get("tag") or "").lstrip("$")
            for frame in (profile.get("frames") or [])]

    auto = [str(field.get("name")) for field in fields
            if AUTO_NAME.match(str(field.get("name") or ""))]
    if auto:
        issues.append({"id": "auto-name", "problem": "字段名还是自动编号（%s）"
                       % "、".join(auto[:4]),
                       "impact": "看不出这列是什么意思，只能说\"第 N 个数\"",
                       "fix": "去 protocol.md 找真名，用 suggest 生成建议后再 apply",
                       "fix_file": "protocols/%s/profile.json" % name})

    untyped = [str(field.get("name")) for field in fields if not field.get("type")]
    if untyped:
        issues.append({"id": "no-type", "problem": "字段没有 type（%s）"
                       % "、".join(untyped[:4]),
                       "impact": "算不了速率/抖动，也显示不出单位",
                       "fix": "给每个字段补 type（angle/voltage/count/state…），"
                              "可用 suggest 从 protocol.md 提建议",
                       "fix_file": "protocols/%s/profile.json" % name})

    if fields and not any(field.get("unit") for field in fields):
        issues.append({"id": "no-unit", "problem": "字段都没有单位",
                       "impact": "显示不出 °/V/mm 这类单位",
                       "fix": "在字段上写 unit（或在 type 上让单位自动带出）",
                       "fix_file": "protocols/%s/profile.json" % name})

    if tags and "$S" not in tags:
        issues.append({"id": "no-state", "problem": "没有状态帧（$S）",
                       "impact": "看不到设备处于 IDLE/RUNNING/TEST 哪一态",
                       "fix": "把状态帧写进 profile.frames（tag=$S）",
                       "fix_file": "protocols/%s/profile.json" % name})

    if not cfg.get("ack_pattern"):
        # D13：按 protocol.md 里实际出现的确认词给建议（如 OK / ERR / +START 的 "+"）
        words = [("\\+" if word == "+" else word)
                 for word in ("OK", "ERR", "+") if word in protocol]
        pattern = "^(%s)" % "|".join(words) if words else "^(OK|ERR)"
        issues.append({"id": "no-ack", "problem": "config 里没有 ack_pattern",
                       "impact": "动作命令的确认句（OK RUNNING / +START）会被当普通行丢掉",
                       "fix": '建议写成 "ack_pattern": "%s"' % pattern,
                       "suggest": {"ack_pattern": pattern},
                       "fix_file": "protocols/%s/config.json" % name})

    if str(cfg.get("com") or "").strip():
        issues.append({"id": "hardcoded-com", "problem": "config 里 com 写死了（%s）"
                       % cfg.get("com"),
                       "impact": "换机器/换口就会失效",
                       "fix": "改用 match（描述子串）或 match_location（USB 位置）",
                       "fix_file": "protocols/%s/config.json" % name})

    for index, poll in enumerate(cfg.get("extra_polls") or [], start=1):
        parse = (poll.get("parse") or {})
        if not parse.get("pattern") or not parse.get("fields"):
            issues.append({"id": "poll-no-parse", "problem": "第 %d 条补采没有解析规则"
                           % index,
                           "impact": "补采只落原始行，算不出数值",
                           "fix": "给 extra_polls[%d].parse 写 pattern 与 fields"
                                  % (index - 1),
                           "fix_file": "protocols/%s/config.json" % name})

    if protocol and not re.search(r"死区|低速|raw|total", protocol):
        issues.append({"id": "doc-thin", "problem": "protocol.md 没写关键约定",
                       "impact": "低速死区、raw/total 关系这类坑要现猜",
                       "fix": "在 protocol.md 补：低速死区、raw 与 total 的关系、每圈计数",
                       "fix_file": "protocols/%s/protocol.md" % name})

    lines = []
    for index, issue in enumerate(issues, start=1):
        lines.append("%d. %s\n   影响：%s\n   怎么补：%s（%s）"
                     % (index, issue["problem"], issue["impact"], issue["fix"],
                        issue["fix_file"]))
    if not issues:
        lines.append("场景配置看起来齐全：字段有名字与类型、有状态帧、有确认句规则")
    score = max(0, 100 - 15 * len(issues))
    return {"issues": issues, "score": score, "text": "\n".join(lines)}
