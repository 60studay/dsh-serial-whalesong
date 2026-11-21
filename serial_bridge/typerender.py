# -*- coding: utf-8 -*-
"""W2b：type 决定的两件事 —— 允许的算子 + 显示格式（同一个渲染入口）。

① 算子：state 只能 eq/changed；flags 能取第 n 位；数值型才有 rate/delta 之类
② 显示：angle "12.3°"、voltage "3.3V"、count "120"、flags "0b0101（bit2、bit0 置位）"
③ 两者都走这里，不许散落到各视图
"""
import re

# 语义类型 -> 允许的算子
NUMERIC_OPS = ("last", "min", "max", "mean", "delta", "rate")
OPERATORS = {
    "state": ("last", "eq", "changed"),
    "flags": ("last", "bits", "bit", "changed"),
    "error_code": ("last", "eq", "changed"),
}
DEFAULT_OPS = NUMERIC_OPS

# 显示：单位 + 小数位
UNITS = {
    "angle": ("°", 1), "angular_rate": ("°/s", 1),
    "speed": ("mm/s", 0), "speed_rpm": ("rpm", 0),
    "distance": ("mm", 0), "position": ("", 0),
    "temperature": ("℃", 1), "voltage": ("V", 1), "current": ("A", 2),
    "power": ("W", 1), "pressure": ("kPa", 2), "humidity": ("%RH", 0),
    "percent": ("%", 1), "freq": ("Hz", 1), "duty": ("%", 1),
    "duration": ("ms", 0), "timestamp": ("", 0), "raw": ("", 0),
    "count": ("", 0), "state": ("", 0), "flags": ("", 0), "error_code": ("", 0),
}


def _error(message, hint=None):
    from .errors import BridgeError
    return BridgeError("type_op", message, hint=hint or [])


def operators(type_name):
    return list(OPERATORS.get(str(type_name or "raw"), DEFAULT_OPS))


def apply_op(type_name, op, values):
    """按类型跑一个算子；类型不支持就报错并列出可用算子。"""
    name = str(type_name or "raw")
    allowed = operators(name)
    if op not in allowed:
        raise _error("type=%s 不支持 %s()（可用：%s）"
                     % (name, op, " / ".join(allowed)))
    nums = [float(v) for v in values if v not in (None, "")]
    if not nums:
        return None
    if op in ("last", "eq", "changed", "bits", "bit"):
        if op == "last":
            return values[-1]
        if op == "eq":
            return len(set(str(v) for v in values)) == 1
        if op == "changed":
            return len(set(str(v) for v in values)) > 1
        if op == "bit":
            bits = int(nums[-1])
            return [index for index in range(max(1, bits.bit_length()))
                    if bits >> index & 1]
        if op == "bits":
            return int(nums[-1])
    if op == "rate":
        return (nums[-1] - nums[0]) / max(1.0, len(nums) - 1)
    if op == "delta":
        return nums[-1] - nums[0]
    if op == "min":
        return min(nums)
    if op == "max":
        return max(nums)
    if op == "mean":
        return sum(nums) / len(nums)
    return nums[-1]


def render_state(value, labels=None):
    """state 专用：配了 labels 就显示标签，没配显示 "值（未配标签）"。"""
    key = str(value).strip()
    if labels and key in labels:
        return str(labels[key])
    return "%s（未配标签）" % key


def render(type_name, value, unit="", labels=None):
    """显示格式（唯一的渲染入口）。"""
    name = str(type_name or "raw")
    if name == "state":
        return render_state(value, labels)
    if name == "flags":
        try:
            bits = int(value)
        except (TypeError, ValueError):
            return str(value)
        width = max(4, bits.bit_length())
        on = [str(index) for index in range(width) if bits >> index & 1]
        text = "0b" + format(bits, "0%db" % width)
        return "%s（%s）" % (text, "、".join("bit" + index for index in on) + " 置位"
                            if on else "无位")
    default_unit, digits = UNITS.get(name, (unit or "", 0))
    shown_unit = unit or default_unit
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if digits and number != int(number):
        body = ("%." + str(digits) + "f") % number
    elif digits:
        body = "%.0f" % number
    else:
        body = "%d" % int(round(number))
    return "%s%s" % (body, shown_unit)


def describe():
    """给文档/README 用：类型 -> 算子 + 单位。"""
    return {name: {"operators": operators(name), "unit": UNITS.get(name, ("", 0))[0]}
            for name in UNITS}
