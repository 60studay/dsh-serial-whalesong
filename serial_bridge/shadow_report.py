# -*- coding: utf-8 -*-
"""shadow 差异报告（任务 10）：把"压缩后会是什么样"汇总成一份能判断的结论。

为什么需要
    shadow 模式目前只往 logs/.runtime/shadow/<date>.jsonl 写一行行原始记录；
    要看"processed 到底会砍掉什么、砍得对不对"，得有人把它汇总起来，
    否则"影子模式"就等于只多了个日志文件。

报告回答四个问题
    ① 量：今天/某天记录了 N 次，压缩率大概多少（view_len / legacy_len）
    ② 稳：有没有哪次压缩后几乎没变化（说明规则没起作用）
    ③ 险：有多少次 lossy（砍过内容），其中 omitted 里丢得最多的是哪几类
    ④ 例：给 3 条"压缩前后"对照样例，人能一眼看出砍得对不对
"""
import json
import os

SHADOW_DIR = "shadow"


def _path(paths, day):
    root = str(paths.get("runtime_root") or "")
    return os.path.join(root, SHADOW_DIR, "%s.jsonl" % day)


def rows(paths, day=None):
    """读某天的 shadow 记录（默认今天）。坏行跳过，不抛。"""
    import time
    day = day or time.strftime("%Y-%m-%d")
    out = []
    try:
        with open(_path(paths, day), encoding="utf-8-sig") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        return []
    return out


def report(paths, day=None, limit=3):
    """汇总成一份报告。空数据也要给结构（不返回 None）。"""
    data = rows(paths, day)
    total = len(data)
    out = {"day": day, "runs": total, "ratio": None, "lossy": 0,
           "no_change": 0, "omitted": {}, "examples": [],
           "note": ""}
    if not total:
        out["note"] = "这天没有 shadow 记录（shadow 模式没开过，或还没发生收发）"
        return out
    ratios, omitted_total = [], {}
    for row in data:
        legacy = int(row.get("legacy_len") or 0)
        view = int(row.get("view_len") or 0)
        if legacy > 0:
            ratios.append(view / float(legacy))
            if legacy >= 40 and view >= legacy:      # 压缩后没变小
                out["no_change"] += 1
        if row.get("lossy"):
            out["lossy"] += 1
        for key, value in (row.get("omitted") or {}).items():
            omitted_total[key] = omitted_total.get(key, 0) + int(value or 0)
    if ratios:
        out["ratio"] = round(sum(ratios) / len(ratios), 3)
    out["omitted"] = omitted_total
    out["examples"] = [{"legacy_len": r.get("legacy_len"), "view_len": r.get("view_len"),
                        "lossy": bool(r.get("lossy")), "omitted": r.get("omitted") or {},
                        "view": str(r.get("view") or "")[:200]}
                       for r in data[-int(limit or 3):]]
    if out["no_change"]:
        out["note"] = "有 %d 次压缩后没变短 —— 可能规则没起作用，或回包本来就短" % out["no_change"]
    return out


def render(result):
    """人话摘要（CLI/页面都能直接用）。"""
    if not result.get("runs"):
        return result.get("note") or "没有数据"
    parts = ["%s：%d 次" % (result.get("day") or "今天", result["runs"])]
    if result.get("ratio"):
        parts.append("平均压到 %.0f%%" % (result["ratio"] * 100))
    parts.append("被砍过 %d 次" % result.get("lossy", 0))
    if result.get("omitted"):
        parts.append("省略项：" + "、".join("%s×%d" % (k, v)
                                          for k, v in result["omitted"].items()))
    if result.get("note"):
        parts.append(result["note"])
    return "；".join(parts)
