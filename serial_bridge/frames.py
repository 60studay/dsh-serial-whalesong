# -*- coding: utf-8 -*-
"""W1/W2：帧规格（match.tag_re + ch_group + type 封闭词表 + 校验）。

要点：
  · 同一份代码要能吃 4 路（`$D,0,0,...`）与 6 路（`V1=…V6=…`）两种形态
    —— 差别只在配置里的 `tag_re` / `ch_group`，代码里不写死任何一家的格式
  · `type` 是**封闭词表**，写词表外的值必须报错并列出可选值
"""
import re

# 行形态（shape）
SHAPE_WORDS = ("numbers", "keyvalue", "mixed", "text")

# 语义类型（type）—— 22 个，封闭词表
TYPE_WORDS = ("speed", "speed_rpm", "distance", "position", "angle", "angular_rate",
              "temperature", "voltage", "current", "power", "pressure", "humidity",
              "count", "percent", "state", "flags", "error_code", "timestamp",
              "duration", "freq", "duty", "raw")
DEFAULT_TAG_RE = r"^\$([A-Za-z][A-Za-z0-9]{0,7})\b"


def allowed_types():
    return list(TYPE_WORDS)


def allowed_shapes():
    return list(SHAPE_WORDS)


def _error(message, hint=None):
    from .errors import BridgeError
    return BridgeError("profile_spec", message, hint=hint or [])


def _as_modes(value, key):
    """mode_after/mode_before：字符串 -> 单元素列表；列表 -> 原样；其它 -> 报错。"""
    if value in (None, ""):
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        out = []
        for item in value:
            if not isinstance(item, str):
                raise _error("%s 里出现非字符串：%r" % (key, item))
            out.append(item)
        return out
    raise _error("%s 只能是字符串或字符串列表（收到 %r）" % (key, value))


def _literal_tag(tag_re_text):
    """tag_re 里"第一个捕获组之前的字面部分"，用来当默认 tag。"""
    plain = []
    escaped = False
    for ch in str(tag_re_text or ""):
        if escaped:
            plain.append(ch)
            escaped = False
            continue
        if ch == "\\":
            escaped = True
            continue
        if ch in "([{":
            break
        if ch in "^$.*+?|)":
            continue
        plain.append(ch)
    return "".join(plain).strip().rstrip(",;= \t")


def validate(spec):
    """校验一份帧规格，非法就抛 BridgeError（并列出可选值）。

    spec: {"match": {"tag_re": "...", "ch_group": 2, "tag": "$P"},
           "shape": "numbers", "type": "speed",
           "fields": [{"index": 1, "name": "x", "type": "position", "unit": "mm", "scale": 0.001}]}
    """
    if not isinstance(spec, dict):
        raise _error("帧规格要是对象", ["例：{\"match\":{\"tag_re\":\"^\\$([A-Za-z])(\\\\d+),\"}}"])

    shape = str(spec.get("shape") or "numbers")
    if shape not in SHAPE_WORDS:
        raise _error("shape「%s」不在词表里（可选：%s）"
                     % (shape, " / ".join(SHAPE_WORDS)))

    kind = str(spec.get("type") or "raw")
    if kind not in TYPE_WORDS:
        raise _error("type「%s」不在词表里（可选：%s）"
                     % (kind, " / ".join(TYPE_WORDS[:8]) + " …"))

    fields = []
    for item in spec.get("fields") or []:
        field = dict(item) if isinstance(item, dict) else {}
        field_type = str(field.get("type") or kind)
        if field_type not in TYPE_WORDS:
            raise _error("字段「%s」的 type「%s」不在词表里（可选：%s）"
                         % (field.get("name") or "?", field_type,
                            " / ".join(TYPE_WORDS[:8]) + " …"))
        fields.append(dict(field, type=field_type))

    match = spec.get("match") or {}
    tag_re = str(match.get("tag_re") or DEFAULT_TAG_RE)
    try:
        compiled = re.compile(tag_re)
    except re.error as exc:
        raise _error("tag_re 不是合法正则：%s" % exc, [tag_re])
    ch_group = int(match.get("ch_group") or 0)
    if ch_group and ch_group > compiled.groups:
        raise _error("ch_group=%d 超出正则分组数 %d" % (ch_group, compiled.groups),
                     ["正则里要有对应的括号组"])
    explicit_tag = str(match.get("tag") or "").strip()
    # 有 2 个以上分组且 ch_group 不是第一组 -> 第一组就是标签（如 $D1, / $P,3）
    tag_from_group = bool(compiled.groups >= 2 and ch_group not in (0, 1))
    return {"shape": shape, "type": kind, "tag_re": compiled, "ch_group": ch_group,
            "tag": explicit_tag or ("" if tag_from_group else _literal_tag(tag_re)),
            "tag_from_group": tag_from_group,
            "fields": fields,
            "mode_after": _as_modes(spec.get("mode_after"), "mode_after"),
            "mode_before": _as_modes(spec.get("mode_before"), "mode_before")}


def parse_line(line, spec):
    """按规格解析一行，返回 {"tag", "ch", "values"}；不匹配返回 None。"""
    rule = spec if isinstance(spec, dict) and "tag_re" in spec and hasattr(spec["tag_re"], "search") \
        else validate(spec)
    text = line.decode("utf-8", "replace") if isinstance(line, (bytes, bytearray)) else str(line)
    text = text.strip()
    match = rule["tag_re"].search(text)
    if not match:
        return None
    groups = list(match.groups() or ())
    tag = rule.get("tag") or (groups[0] if (rule.get("tag_from_group") and groups) else "")
    if not tag:
        tag = text[:4]
    ch = match.group(rule["ch_group"]) if rule["ch_group"] else ""
    rest = text[match.end():].lstrip(",;= \t")
    values = [part.strip() for part in re.split(r"[,;\s=]+", rest) if part.strip()]
    if not values:      # 整行都被正则吃掉时，用非通道组的捕获兜底
        values = [value for index, value in enumerate(groups, start=1)
                  if value is not None and index != rule.get("ch_group")]
    return {"tag": tag, "ch": ch, "values": values}


def parse_stream(lines, spec):
    """多行 -> {标签: [解析结果]}（4 路/6 路都用同一个函数）。"""
    out = {}
    for line in lines:
        got = parse_line(line, spec)
        if not got:
            continue
        out.setdefault(got["tag"], []).append(got)
    return out
