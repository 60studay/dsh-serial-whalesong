# -*- coding: utf-8 -*-
"""D8：场景体检（scene_check）。

一次跑完，逐条列出"缺什么 + 影响 + 怎么补"：
  字段名是 f1/f2/f3 / 字段没 type / 没 unit / 没有状态帧 / 缺 ack_pattern /
  com 写死 / extra_polls 有但 parse 空 / protocol.md 没写关键约定
每条给 {id, problem, impact, fix, fix_file}，可直接照着改。
"""
import io
from .swallow import swallow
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
        found = profile_mod.scene_dir(paths, scene)
    except Exception:
        found = ""
    if found and os.path.isdir(found):
        return found
    # 兜底：直接按协议根找（工具/测试里可能只给了 protocol_root）
    roots = paths.get("protocol_roots") or paths.get("protocol_root") or ""
    if isinstance(roots, str):
        roots = [part for part in roots.split(";") if part.strip()]
    for root in roots:
        root = str(root).strip()
        if not root:
            continue
        candidate = os.path.join(root, scene)
        if os.path.isdir(candidate):
            return candidate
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

    # 多行回复的场景建议显式配 max_lines（不配默认 8；0 = 不限）
    for poll in (cfg.get("extra_polls") or []):
        parse = poll.get("parse") or {}
        if parse.get("pattern") and "max_lines" not in parse:
            issues.append({"id": "max-lines-default", "problem": "补采没配 max_lines",
                           "impact": "默认按 8 行封顶；若设备回行更多，靠 match_regex+quiet 收尾",
                           "fix": "多行回复建议写 parse.max_lines（如 4）；想不按行数截断就配 0",
                           "fix_file": "protocols/%s/config.json" % name})
            break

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

    # N13：配了补采却没有匹配行规则 -> 每次都要等全局静默（慢约 8 倍）
    if cfg.get("extra_polls") and not (cfg.get("match_regex") or any(
            (poll.get("parse") or {}).get("pattern") for poll in cfg["extra_polls"])):
        issues.append({"id": "no-match-regex",
                       "problem": "补采没有匹配行规则（match_regex / parse.pattern）",
                       "impact": "每次补采都会等全局静默（实测慢 8 倍左右）",
                       "fix": "给 extra_polls[].parse 写 pattern（会自动派生 match_regex）",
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

    # N4：命令覆盖度（外部 AI 改了权威指令表、却没同步场景文档）
    if protocol:
        if not (re.search(r"\bF0\b", protocol) or re.search(r"\bF1\b", protocol)):
            issues.append({"id": "no-cmd-switch", "problem": "场景文档里没有 F0/F1 开关命令",
                           "impact": "看不出周期帧怎么开/关（v0.9 的 $P/$M 默认关）",
                           "fix": "把 F0/F1 两组命令补进 protocol.md（可与权威指令表对照）",
                           "fix_file": "protocols/%s/protocol.md" % name})
        if not re.search(r"错误|ERR|NAK|FAIL", protocol):
            issues.append({"id": "no-cmd-error", "problem": "场景文档里没有错误回包表",
                           "impact": "出错时看不出设备回了什么、AI 只能瞎猜",
                           "fix": "补一段错误回包表（错误码/含义/怎么恢复）",
                           "fix_file": "protocols/%s/protocol.md" % name})

    if protocol and not re.search(r"死区|低速|raw|total", protocol):
        issues.append({"id": "doc-thin", "problem": "protocol.md 没写关键约定",
                       "impact": "低速死区、raw/total 关系这类坑要现猜",
                       "fix": "在 protocol.md 补：低速死区、raw 与 total 的关系、每圈计数",
                       "fix_file": "protocols/%s/protocol.md" % name})

    # M1：补采成功率（低成功率意味着设备可能根本不回这条命令）
    try:
        from . import polls as polls_mod
        st = polls_mod.read_state(paths) or {}
        rate = st.get("rate_recent", st.get("rate_1h"))
        if cfg.get("extra_polls") and rate is not None and rate < 0.5:
            issues.append({"id": "polls-rate", "problem": "补采成功率 %.0f%%（近 %d 次）"
                           % (rate * 100, int(st.get("samples_1h") or 0)),
                           "impact": "设备可能不响应补采命令，单轮计数/增量会缺",
                           "fix": "确认设备是否支持该命令；或把 extra_polls 的 command 改对",
                           "fix_file": "protocols/%s/config.json" % name})
    except Exception as exc:  swallow("scenecheck.py:174", exc)

    # G1：config 被整体重写后最容易丢的三处
    if not str(cfg.get("com") or "").strip() and not (cfg.get("match") or cfg.get("match_location")):
        issues.append({"id": "no-port", "problem": "没有 com，也没有 match/match_location",
                       "impact": "解析不到串口，设备根本连不上",
                       "fix": '补 "com": "COMx"，或写 "match": "CH340" / "match_location": "1-4"',
                       "fix_file": "protocols/%s/config.json" % name})
    if not cfg.get("extra_polls") and re.search(r"E\d|轮|计数|四路", protocol):
        issues.append({"id": "no-polls", "problem": "协议里像是有多通道计数，但 config 没配 extra_polls",
                       "impact": "单轮计数、按通道增量这些维度会整块丢失",
                       "fix": '加 "extra_polls": [{"command": "E", "every_ms": 300}]',
                       "fix_file": "protocols/%s/config.json" % name})

    lines = []
    for index, issue in enumerate(issues, start=1):
        lines.append("%d. %s\n   影响：%s\n   怎么补：%s（%s）"
                     % (index, issue["problem"], issue["impact"], issue["fix"],
                        issue["fix_file"]))
    if not issues:
        lines.append("场景配置看起来齐全：字段有名字与类型、有状态帧、有确认句规则")
    # G2：改场景的安全提醒（每次都给，避免"更新场景把别人配置删了"）
    lines.append("提醒：改场景时不要整体重写 config.json / profile.json，"
                 "只增删你需要的键，其它键保留；改完再跑一次 scene-check。")
    score = max(0, 100 - 15 * len(issues))
    return {"issues": issues, "score": score, "text": "\n".join(lines)}
