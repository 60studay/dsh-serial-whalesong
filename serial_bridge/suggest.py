# -*- coding: utf-8 -*-
"""W4：建议式映射（从 protocol.md 给 type 建议，**不自动落盘**）。

规则（设计稿 §4）：
  · 从 protocol.md 的指令/字段描述 + 回包样本给出**建议**（带出处行号、置信度）
  · 不自动写入；确认后才落盘，并记 provenance {decided_by, evidence, at}
  · 不做全自动推断（推错一个 type 会让所有统计失效）
"""
import io
import json
import os
import re
import time

# 关键词 -> 语义类型（只做"建议"，命中就带出处行号）
KEYWORDS = (
    ("speed_rpm", ("rpm", "转/分", "转速 rpm")),
    ("speed", ("speed", "速度", "分速", "mm/s", "线速度")),
    ("count", ("count", "计数", "累计", "脉冲数")),
    ("angle", ("angle", "角度", "yaw", "pitch", "roll", "姿态")),
    ("angular_rate", ("角速度", "angular rate", "gyro")),
    ("distance", ("distance", "里程", "位移", "mm")),
    ("voltage", ("voltage", "电压", "mv", "volt")),
    ("current", ("current", "电流", "amp")),
    ("temperature", ("temperature", "温度", "℃", "temp")),
    ("state", ("state", "状态", "模式")),
    ("flags", ("flags", "标志位", "bit")),
    ("duty", ("duty", "占空比", "pwm")),
    ("freq", ("freq", "频率", "hz")),
)


NAME_HINTS = (
    ("spd", "speed"), ("speed", "speed"), ("vel", "speed"),
    ("rpm", "speed_rpm"), ("raw", "count"), ("cnt", "count"), ("total", "distance"),
    ("dist", "distance"), ("pos", "position"), ("yaw", "angle"), ("pitch", "angle"),
    ("x", "position"), ("y", "position"), ("z", "position"), ("th", "angle"), ("theta", "angle"),
    ("roll", "angle"), ("ang", "angle"), ("temp", "temperature"), ("volt", "voltage"),
    ("cur", "current"), ("st", "state"), ("state", "state"), ("flag", "flags"),
    ("duty", "duty"), ("freq", "freq"),
)


def resolve_scene_dir(scene_dir):
    """scene 目录可能是 "根1;根2" 这种多根拼法，逐个试到存在为止。"""
    raw = str(scene_dir or "")
    if os.path.isdir(raw):
        return raw
    name = os.path.basename(raw.rstrip("/\\"))
    for part in raw.replace(";", os.pathsep).split(os.pathsep):
        part = part.strip()
        if not part:
            continue
        candidate = part if os.path.isdir(part) else os.path.dirname(part)
        if candidate and os.path.isfile(os.path.join(candidate, "protocol.md")):
            return candidate
        if name:
            joined = os.path.join(part, name)
            if os.path.isdir(joined):
                return joined
    return raw


def read_protocol(scene_dir):
    path = os.path.join(resolve_scene_dir(scene_dir), "protocol.md")
    if not os.path.isfile(path):
        return ""
    try:
        with io.open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return ""


def _field_by_name(name):
    """按字段名的样子给一个语义 type（只是建议）。"""
    low = str(name or "").lower()
    for needle, type_name in NAME_HINTS:
        if needle in low:
            return type_name
    return ""


def _clean(line):
    """去掉 markdown 引用前缀与行内代码/加粗标记，但**保留** <占位符> 的尖括号。"""
    text = str(line or "").strip()
    if text.startswith(">"):
        text = text.lstrip(">").strip()
    return text.replace("`", "").replace("*", "").strip()


CHANNEL_WORDS = ("ch", "channel", "idx", "n", "id")
REPORT_HINTS = ("主动上报", "上报帧", "遥测", "telemetry", "上报", "回包格式")


def _in_report_section(heading):
    return any(word in str(heading or "") for word in REPORT_HINTS)


def _placeholders(line):
    """取 <x>/<th>/<pitch> 这类占位符当作字段名。"""
    return re.findall(r"<([A-Za-z_][A-Za-z0-9_]*)>", line)


def _frame_fields(line):
    """从 "$P,<x>,<y>,<th>" / "$P,x,y,th" 这类行里取字段名（去掉 tag 本身）。"""
    marks = _placeholders(line)
    if marks:
        return marks
    body = line.split("$", 1)[-1] if "$" in line else line
    parts = [part.strip() for part in re.split(r"[,;\s]+", body) if part.strip()]
    if len(parts) >= 2:
        return parts[1:]
    return []


def suggest_from_protocol(protocol_text):
    """只从主动上报的行给建议；命令表/单位说明不出建议。"""
    out = []
    heading = ""
    for number, raw in enumerate(str(protocol_text or "").splitlines(), start=1):
        line = _clean(raw)
        if not line:
            continue
        if raw.lstrip().startswith("#"):
            heading = line
            continue
        # ③ 表格行：只有"主动上报"小节里、且含 $ 的帧行才算；其余（命令表/单位）跳过
        if raw.lstrip().startswith("|"):
            if not (_in_report_section(heading) and "$" in raw):
                continue
        is_frame = line.startswith("$") or "$" in line
        if not is_frame and not _in_report_section(heading):
            continue
        fields = _frame_fields(line) if is_frame else []
        if is_frame and not fields:
            continue
        if not is_frame:
            # 上报小节里的说明行：只认反引号/赋值里的**字段名**，不认命令参数
            fields = [name for name in _placeholders(line)]
            if not fields:
                continue
        tag = ""
        money = re.search(r"\$([A-Za-z][A-Za-z0-9]?)", line)
        if money:
            tag = "$" + money.group(1)
        for name in fields:
            low = name.lower()
            if low in CHANNEL_WORDS or low.startswith("s") and low[1:].isdigit():
                continue          # 通道号 / W 的 s1..s4 参数，不是测量值
            type_name = _field_by_name(name)
            if not type_name:
                continue
            out.append({"field": name, "tag": tag, "suggest_type": type_name,
                        "why": "上报帧里的字段「%s」" % name,
                        "source": "protocol.md:%d" % number,
                        "confidence": 0.8, "line": line[:120]})
    best = {}
    for row in out:
        key = row["field"]
        if key not in best or float(row["confidence"]) > float(best[key]["confidence"]):
            best[key] = row
    return list(best.values())


def _guess_field(line):
    """从描述里猜字段名：优先反引号/等号前的标识符，其次英文单词。"""
    tick = re.findall(r"`([A-Za-z_][A-Za-z0-9_]*)`", line)
    if tick:
        return tick[0]
    assign = re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
    if assign:
        return assign[0]
    words = re.findall(r"\b([A-Za-z][A-Za-z0-9_]{1,15})\b", line)
    for word in words:
        if word.lower() not in ("the", "and", "cmd", "command", "data"):
            return word
    return ""


def suggest_for_fields(protocol_text, fields):
    """把建议对到已有字段名上（返回 field 有匹配的那些）。"""
    wanted = {str(item.get("name") or ""): item for item in (fields or [])}
    out = []
    for row in suggest_from_protocol(protocol_text):
        name = row["field"]
        if name in wanted:
            out.append(dict(row, index=wanted[name].get("index")))
    return out


def apply(profile_path, suggestions, decided_by="ai", evidence="", mapping=None):
    """确认后落盘：按 tag + 帧内位置对位，改 type、把 f1 改成 x、记 provenance。

    mapping: 可选 {"x": 1, "y": 2, "th": 3}（字段名/建议名 -> 帧内第几个字段，1 起）
    """
    with io.open(profile_path, encoding="utf-8-sig") as handle:
        profile = json.load(handle) or {}

    by_tag = {}
    for row in suggestions or []:
        by_tag.setdefault(str(row.get("tag") or ""), []).append(row)

    changed = 0
    unmatched = []
    for frame in profile.get("frames") or []:
        match = frame.get("match") or {}
        tag = str(match.get("tag") or "")
        rows = by_tag.get(tag) or []
        fields = frame.get("fields") or []
        names = [str(field.get("name") or "") for field in fields]
        if not rows:
            # 该帧没有任何建议对得上：把帧 tag 与字段名报出来，便于调用方补 mapping
            if by_tag:
                unmatched.append({"tag": tag, "field": "",
                                  "frame_fields": names,
                                  "hint": "没有任何建议的 tag 与本帧一致（本帧 tag=%s）" % tag})
            continue
        for index, field in enumerate(fields):
            row = None
            if mapping:
                wanted = mapping.get(str(field.get("name")))
                if not wanted:
                    for candidate in rows:
                        if str(candidate.get("field")) == str(field.get("name")):
                            row = candidate
                            break
                if wanted:
                    position = int(wanted) - 1
                    if 0 <= position < len(rows):
                        row = rows[position]
            else:
                for candidate in rows:
                    if str(candidate.get("field")) == str(field.get("name")):
                        row = candidate
                        break
                if row is None and index < len(rows) and names[index].startswith("f"):
                    row = rows[index]        # 按帧内位置对位（draft 的 f1/f2/f3）
            if row is None:
                continue
            field["type"] = row["suggest_type"]
            if str(field.get("name") or "").startswith("f"):
                field["name"] = str(row["field"])
            field["provenance"] = {
                "decided_by": str(decided_by),
                "evidence": str(row.get("source") or "") + " " + str(row.get("why") or ""),
                "at": round(time.time(), 3),
                "sample": str(row.get("line") or "")[:120],
            }
            changed += 1
        used = {str(field.get("name")) for field in fields}
        for row in rows:
            if str(row.get("field")) not in used:
                unmatched.append({"tag": tag, "field": row.get("field"),
                                  "frame_fields": names,
                                  "hint": "该帧里没有对应字段，请给 mapping"})

    # D12：建议里有、profile 里没有的 tag -> 新建一条帧（字段按建议顺序编号）
    existing = {"$" + str((frame.get("match") or {}).get("tag") or "").lstrip("$")
                for frame in (profile.get("frames") or [])}
    created = 0
    for tag, rows in by_tag.items():
        if not tag or tag in existing:
            continue
        fields = []
        for index, row in enumerate(rows, start=1):
            fields.append({"index": index, "name": str(row.get("field") or "f%d" % index),
                           "type": str(row.get("suggest_type") or "raw"),
                           "source": "suggest",
                           "provenance": {
                               "decided_by": str(decided_by),
                               "evidence": str(row.get("source") or "") + " "
                                           + str(row.get("why") or ""),
                               "at": round(time.time(), 3),
                               "sample": str(row.get("line") or "")[:120]}})
        if not fields:
            continue
        profile.setdefault("frames", []).append({"match": {"tag": tag},
                                                 "fields": fields,
                                                 "source": "suggest"})
        created += 1
        changed += len(fields)

    if changed:
        with io.open(profile_path, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(profile, handle, ensure_ascii=False, indent=2)
    if not changed and suggestions:
        raise ValueError("建议对不上号：%s" % json.dumps(unmatched[:3], ensure_ascii=False))
    return {"changed": changed, "created_frames": created,
            "unmatched": unmatched, "path": str(profile_path)}


def report(suggestions):
    """人读的清单：一行一条，带出处，错了能看出是哪行描述有问题。"""
    lines = []
    for row in suggestions or []:
        lines.append("%s -> %s（%s，置信 %.1f）%s"
                     % (row.get("field") or "?", row.get("suggest_type"),
                        row.get("source"), float(row.get("confidence") or 0),
                        (row.get("why") or "")))
    return "\n".join(lines)
