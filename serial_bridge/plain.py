# -*- coding: utf-8 -*-
"""D1~D4 呈现层（v2）：真实行优先 + 连续且间隔均匀才去重 + 非帧行原样 + 名字带出处。

规则（对面 05:50 的 7 条）：
  1) 先给真实行（带时间）；连续相同**且间隔均匀**才压成 ×N
  2) 不连续的相同行各自保留
  3) 有 confirmed profile -> 用 profile 的名字；draft -> "第 N 个数"；无场景 -> "行首(猜测)"
  4) 非帧行（OK/ERR/STATE/CH…）原样保留，不进"第 N 个数"
  5) 术语白话：不变 / 一直在涨 / 一直在跌 / 来回变（不出现 恒/单调/抖）
"""
import re
import re
import time

TAG = re.compile(r"^\$([A-Za-z][A-Za-z0-9]{0,7})[,;\t ]")
INTERVAL_TOL = 0.05
TERM_MAP = (("恒", "不变"), ("单调", "一直在变"), ("抖", "来回变"))


def _plain(text):
    out = str(text or "")
    for old, new in TERM_MAP:
        out = out.replace(old, new)
    return out


def _ts(ms):
    if not ms:
        return ""
    return time.strftime("%H:%M:%S", time.localtime(float(ms) / 1000.0)) + (
        ".%d" % int((float(ms) / 1000.0 % 1) * 10))


def _cols(line):
    parts = [part.strip() for part in re.split(r"[,;\s]+", str(line).strip()) if part.strip()]
    return parts[1:] if parts else []


def _trend(values):
    nums = []
    for value in values:
        try:
            nums.append(float(value))
        except (TypeError, ValueError):
            return "来回变"
    if not nums or max(nums) == min(nums):
        return "不变"
    if all(nums[i] <= nums[i + 1] for i in range(len(nums) - 1)):
        return "一直在涨"
    if all(nums[i] >= nums[i + 1] for i in range(len(nums) - 1)):
        return "一直在跌"
    return "来回变"


def _profile_names(profile, tag, typed=None):
    """返回 {index: (name, unit)}；只有 confirmed 才用真名。typed 可选，填 index->是否有 type。"""
    names = {}
    if typed is None:
        typed = {}
    if not (profile or {}).get("confirmed") and (profile or {}).get("status") != "confirmed":
        return names
    for frame in profile.get("frames") or []:
        if "$" + str((frame.get("match") or {}).get("tag") or "").lstrip("$") != tag:
            continue
        for field in frame.get("fields") or []:
            index = int(field.get("index") or 0)
            if not index:
                continue
            unit = ""
            try:
                from . import typerender
                unit = typerender.UNITS.get(str(field.get("type") or ""), ("", 0))[0]
            except Exception:
                unit = ""
            raw_name = str(field.get("name") or "")
            if re.match(r"^f\d+$", raw_name):        # 自动编号不当作名字
                raw_name = "第 %d 个数" % index
            names[index] = (raw_name or "第 %d 个数" % index, unit)
            typed[index] = bool(field.get("type"))
    return names


def _uniform(stamps):
    if len(stamps) < 2:
        return False
    gaps = [stamps[i + 1] - stamps[i] for i in range(len(stamps) - 1)]
    gaps = [gap for gap in gaps if gap > 0]
    if len(gaps) < 1:
        return False
    median = sorted(gaps)[len(gaps) // 2]
    return all(abs(gap - median) <= median * INTERVAL_TOL for gap in gaps)


POLL_LINE = re.compile(r"^E(\d+)\s+raw=(-?\d+)\s+total=(-?\d+)\s+spd=(-?\d+)")


def _poll_rows(lines):
    """N2：把补采行抽成 [{ch, raw, total, spd}]（extra_polls.parse 已声明这四个字段）。"""
    rows = []
    for line in lines or []:
        hit = POLL_LINE.match(str(line).strip())
        if hit:
            rows.append({"ch": int(hit.group(1)), "raw": hit.group(2),
                         "total": hit.group(3), "spd": hit.group(4)})
    return rows


def _condense(items, room, profile, has_scene):
    """超长时的压缩版：每组保留首末，中间写成〔省略 N 行（区间）：走势〕。"""
    grouped = {}
    order = []
    for ts, line in items:
        hit = TAG.match(line)
        tag = "$" + hit.group(1) if hit else "（非帧行）"
        if tag not in grouped:
            grouped[tag] = []
            order.append(tag)
        grouped[tag].append((ts, line))

    typed_local = {}          # B1：这里也要有 typed 表（之前引用了不存在的名字）
    out = []
    if not has_scene:
        out.append("（无场景）")
    for tag in order:
        rows = grouped[tag]
        if len(rows) <= 6:
            for ts, line in rows:
                out.append(("【原始】%s  " % _ts(ts) if ts else "【原始】") + line)
            continue
        for ts, line in rows[:2]:
            out.append(("【原始】%s  " % _ts(ts) if ts else "【原始】") + line)
        middle = rows[2:-2]
        cols_list = [_cols(line) for _ts, line in middle]
        width = max((len(cols) for cols in cols_list), default=0)
        names = _profile_names(profile, tag, typed_local)
        trends = []
        for col in range(min(2, width)):
            values = [cols[col] if len(cols) > col else "" for cols in cols_list]
            label = names.get(col + 1, ("第 %d 个数" % (col + 1), ""))[0]
            trends.append("%s %s" % (label, _trend(values)))
        span = "%s~%s" % (_ts(middle[0][0]), _ts(middle[-1][0]))
        if _ts(middle[0][0]) == _ts(middle[-1][0]):      # N3：同一时刻不写区间
            span = "本帧内"
        out.append("〔省略 %d 行（%s）：%s〕"
                   % (len(middle), span, "；".join(trends) or "该段无变化"))
        for ts, line in rows[-2:]:
            out.append(("【原始】%s  " % _ts(ts) if ts else "【原始】") + line)
    return out


def render(rows, profile=None, has_scene=True, max_chars=2000):
    """rows: [(ts_ms, line)] 或 [line]；返回 {text, changed, omitted, overflow}。"""
    items = []
    for row in rows or []:
        if isinstance(row, (list, tuple)) and len(row) == 2:
            items.append((int(row[0] or 0), str(row[1]).strip()))
        else:
            items.append((0, str(row).strip()))
    items = [(ts, line) for ts, line in items if line]
    if not items:
        return {"text": "", "changed": [], "omitted": {}, "overflow": ""}

    out = []
    if not has_scene:
        out.append("（无场景）")

    changed = []
    index = 0
    while index < len(items):
        ts, line = items[index]
        run = 1
        while (index + run < len(items) and items[index + run][1] == line):
            run += 1
        stamps = [items[index + i][0] for i in range(run)]
        tag_match = TAG.match(line)
        if run >= 3 and _uniform(stamps):
            gaps = [stamps[i + 1] - stamps[i] for i in range(len(stamps) - 1)]
            median = sorted([gap for gap in gaps if gap > 0])[0] if gaps else 0
            if tag_match:
                out.append("【重复】%s ×%d（%s~%s，间隔 %dms±%d，已验证全等）"
                           % (line, run, _ts(stamps[0]), _ts(stamps[-1]),
                              int(median), int(median * INTERVAL_TOL)))
            else:
                out.append("【重复】%s ×%d（%s~%s）" % (line, run, _ts(stamps[0]), _ts(stamps[-1])))
        else:
            for i in range(run):
                item_ts, item_line = items[index + i]
                head = "【原始】%s  " % _ts(item_ts) if item_ts else "【原始】"
                out.append(head + item_line)
        index += run

    # 〔总结〕：非帧行 + 每列走势（白话）
    grouped = {}
    for _ts_value, line in items:
        if not TAG.match(line):
            continue
        tag = "$" + TAG.match(line).group(1)
        grouped.setdefault(tag, []).append(_cols(line))
    notes = []
    typed_flags = {}
    need_type = False
    for tag, cols_list in grouped.items():
        width = max((len(cols) for cols in cols_list), default=0)
        names = _profile_names(profile, tag, typed_flags)
        for col in range(width):
            values = [cols[col] if len(cols) > col else "" for cols in cols_list]
            label = names.get(col + 1, ("第 %d 个数" % (col + 1), ""))[0]
            unit = names.get(col + 1, ("", ""))[1]
            has_type = bool(typed_flags.get(col + 1, True))
            if not has_type:
                head = values[0] if values else "?"
                tail_value = values[-1] if values else "?"
                notes.append("%s 的 %s（无类型）从 %s 到 %s（含义未知）"
                             % (tag, label, head, tail_value))
                need_type = True
                continue
            trend = _trend(values)
            notes.append("%s 的 %s %s%s" % (tag, label, trend,
                                            ("（%s）" % unit) if unit else ""))
            if trend != "不变":
                changed.append("%s %s %s" % (tag, label, trend))
    polls = _poll_rows([line for _ts, line in items])
    if polls:
        by_ch = {}
        for row in polls:
            by_ch.setdefault(row["ch"], []).append(row)
        poll_notes = []
        for ch in sorted(by_ch):
            rows = by_ch[ch]
            totals = [row["total"] for row in rows]
            speeds = [row["spd"] for row in rows]
            poll_notes.append("CH%d total %s%s" % (
                ch, totals[-1],
                "" if _trend(totals) == "不变" else "（%s）" % _trend(totals)))
            if speeds:
                poll_notes.append("CH%d spd %s" % (ch, speeds[-1]))
        out.append("〔补采〕" + "；".join(poll_notes[:8]))

    if notes:
        out.append("〔总结〕" + "；".join(notes[:4]))
    if need_type:
        out.append("（这些列还没 type：补 type 后能算速率/抖动，也能显示单位）")
    if not has_scene:
        out.append("要点：%s" % ("；".join(changed[:3]) if changed else "各数都没变"))
        out.append("要看懂含义请建场景（建场景后会用真名与单位）")
        out.append("给我这台设备的指令集（命令表/上报帧格式），我能建场景；"
                   "之后可以算速度/角度、认出哪几路在动、按时间查历史。")

    # 总结行单独算，正文给它留位置（否则 800 一截，总结就没了）
    summary = [line for line in out
               if line.startswith("〔总结〕") or line.startswith("〔补采〕")
               or line.startswith("〔响应〕") or line.startswith("要点：")
               or line.startswith("要看懂含义")]
    body = [line for line in out if line not in summary]
    tail = "\n".join(summary)
    room = max(120, max_chars - len(tail) - 1)
    body_text = "\n".join(body)
    if len(body_text) > room:
        condensed = _condense(items, room, profile, has_scene)
        body_text = "\n".join(condensed)
        if len(body_text) > room:
            cut = body_text[:room].rfind("\n")
            body_text = body_text[:cut] if cut > 0 else body_text[:room]
    text = _plain((body_text + ("\n" if tail else "") + tail))
    if len(text) > max_chars:
        text = text[:max_chars]
    return {"text": text, "changed": changed, "omitted": {}, "overflow": ""}
