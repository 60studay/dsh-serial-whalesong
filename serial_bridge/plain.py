# -*- coding: utf-8 -*-
"""D1~D4：呈现层白话化 + 名字标出处 + 无场景备案。

一个入口 render(lines, profile, has_scene)：
  · 有确认 profile -> 真名 + 单位
  · 有 draft 但未确认 -> "第 N 个数"
  · 无场景 -> 第一行"（无场景）"，用"行首(猜测)=$P ｜ 第 N 个数"，并列"哪几位在变、变几次"，
    末尾提示"要看懂含义请建场景"
术语一律白话：不变 / 一直在涨 / 一直在跌 / 来回变（不用 恒 / 单调 / 抖）
"""
import re

TERM = (("恒", "不变"), ("单调", "一直在变"), ("抖", "来回变"))
TAG = re.compile(r"^\$([A-Za-z][A-Za-z0-9]{0,7})[,;\t ]")


def plain_terms(text):
    out = str(text or "")
    for old, fresh in TERM:
        out = out.replace(old, fresh)
    return out


def _cols(line):
    parts = [part.strip() for part in re.split(r"[,;\s]+", line.strip()) if part.strip()]
    return parts[1:] if parts else []


def _trend(values):
    nums = []
    for value in values:
        try:
            nums.append(float(value))
        except (TypeError, ValueError):
            return "来回变"
    if not nums:
        return "不变"
    if max(nums) == min(nums):
        return "不变"
    up = all(nums[i] <= nums[i + 1] for i in range(len(nums) - 1))
    down = all(nums[i] >= nums[i + 1] for i in range(len(nums) - 1))
    if up:
        return "一直在涨"
    if down:
        return "一直在跌"
    return "来回变"


def _name_for(index, profile, tag):
    """返回 (名字, 单位)。profile 已确认才用真名。"""
    if not profile:
        return "第 %d 个数" % index, ""
    for frame in profile.get("frames") or []:
        if "$" + str((frame.get("match") or {}).get("tag") or "").lstrip("$") != tag:
            continue
        for field in frame.get("fields") or []:
            if int(field.get("index") or 0) == index:
                name = str(field.get("name") or "第 %d 个数" % index)
                if name.startswith("f") and name[1:].isdigit():
                    return "第 %d 个数" % index, ""
                unit = ""
                try:
                    from . import typerender
                    unit = typerender.UNITS.get(str(field.get("type") or ""), ("", 0))[0]
                except Exception:
                    unit = ""
                return name, unit
    return "第 %d 个数" % index, ""


def render(lines, profile=None, has_scene=True, max_chars=800):
    """把若干行为渲染成一段给人/AI 看的文本（<=800，末行完整）。"""
    rows = [str(line).strip() for line in lines or [] if str(line).strip()]
    if not rows:
        return {"text": "", "changed": [], "omitted": {}, "overflow": ""}

    grouped = {}
    for line in rows:
        hit = TAG.match(line)
        tag = "$" + hit.group(1) if hit else "（非帧行）"
        grouped.setdefault(tag, []).append(line)

    out = []
    if not has_scene:
        out.append("（无场景）")
    changed = []
    for tag, group in grouped.items():
        cols_list = [_cols(line) for line in group]
        width = max((len(cols) for cols in cols_list), default=0)
        parts = []
        for index in range(1, width + 1):
            values = [cols[index - 1] if len(cols) >= index else "" for cols in cols_list]
            name, unit = _name_for(index, profile, tag)
            trend = _trend(values)
            if trend != "不变" or (values and values[0]):
                parts.append("%s %s%s" % (name, values[0] if values else "", unit))
                if trend != "不变":
                    changed.append("%s 的 %s %s（变 %d 次）"
                                   % (tag, name, trend, sum(
                                       1 for i in range(1, len(values))
                                       if values[i] != values[i - 1])))
        if not has_scene:
            out.append("行首(猜测)=%s ×%d ｜ %s" % (tag, len(group), " ｜ ".join(parts)))
        else:
            out.append("%s ×%d ｜ %s" % (tag, len(group), " ｜ ".join(parts)))

    if not has_scene:
        out.append("要点：%s" % ("；".join(changed[:3]) if changed else "各数都没变"))
        out.append("要看懂含义请建场景（建场景后会用真名与单位）")

    text = plain_terms("\n".join(out))
    if len(text) > max_chars:
        text = text[:max_chars]
        cut = text.rfind("\n")
        text = text[:cut] if cut > 0 else text
    return {"text": text, "changed": changed, "omitted": {}, "overflow": ""}
