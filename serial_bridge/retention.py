# -*- coding: utf-8 -*-
"""存储保留策略（对面 20:20 + 用户 20:35 定的）。

铁律
  · capture/ 是原始真相，**只按硬上限、按天整组删**，当天不许删，删了要留痕
  · 其余三类（window/trend/notes+alerts+review）是**可再生/摘要**，可以自动清
  · 任何删除都要能说清"删了什么、多少字节、为什么"，写进日志

为什么单独一个模块：这套东西要被启动、每日检查、CLI、页面按钮四处调用，
塞进任何现有文件都会顶穿 700 行守卫。
"""
import io
from .swallow import swallow
import json
import os
import time

DEFAULTS = {
    "capture_max_mb": 100,     # 原始数据硬上限（用户：100，可调 50）
    "window_days": 7,          # 压缩视图（可再生）
    "window_max": 500,
    "trend_days": 30,          # 趋势快照
    "history_days": 180,       # notes/alerts/review
    "history_max_mb": 20,
}

MB = 1024.0 * 1024.0
DAY = 86400.0


def settings(paths):
    """从 UI 偏好里取（缺省用 DEFAULTS）。改设置立刻生效——这里每次现读。"""
    out = dict(DEFAULTS)
    try:
        from . import uiprefs
        prefs = uiprefs.read_prefs(paths) or {}
        for key in list(DEFAULTS):
            value = prefs.get("retention_" + key)
            if value in (None, ""):
                continue
            try:
                out[key] = int(value)
            except (TypeError, ValueError):
                continue
    except Exception as exc:  swallow("retention.py:44", exc)
    return out


PROTECTED = ("theme", "protocols", "config.json", "ui-prefs.json",
             "ui-theme.json", "ai-knobs.json")


def is_protected(path):
    """受保护路径：只统计用量，永不删除。"""
    text = str(path or "").replace("\\", "/")
    return any(("/" + name + "/") in ("/" + text + "/") or text.endswith("/" + name)
               for name in PROTECTED)


def usage(runtime_root):
    """各目录的 files/bytes（页面"当前占用"用）。"""
    result = {}
    for name in ("capture", "window", "trend", "notes", "alerts", "review", "theme"):
        total = 0
        count = 0
        base = os.path.join(str(runtime_root), name)
        for dirpath, _dirnames, filenames in os.walk(base):
            for filename in filenames:
                try:
                    total += os.path.getsize(os.path.join(dirpath, filename))
                    count += 1
                except OSError:
                    pass
        result[name] = {"files": count, "bytes": total, "mb": round(total / MB, 1)}
    return result


def _log_pruned(runtime_root, records):
    if not records:
        return
    path = os.path.join(str(runtime_root), "capture", "_pruned.jsonl")
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with io.open(path, "a", encoding="utf-8", newline="\n") as handle:
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _capture_days(runtime_root):
    """按"天"把 capture 下的文件分组：{date: [(path, bytes)]}。

    capture 的布局是 capture/<channel>/<date>.raw/.idx/owner.json ——
    同一天的 raw+idx+owner 必须一起删，否则留下半套等于坏数据。
    """
    import re
    groups = {}
    base = os.path.join(str(runtime_root), "capture")
    pattern = re.compile(r"(\d{4}-\d{2}-\d{2})")
    for dirpath, _dirnames, filenames in os.walk(base):
        for filename in filenames:
            match = pattern.search(filename)
            if not match:
                continue
            full = os.path.join(dirpath, filename)
            try:
                size = os.path.getsize(full)
            except OSError:
                continue
            groups.setdefault(match.group(1), []).append((full, size))
    return groups


def prune_capture(runtime_root, limit_mb, today=None, now=None):
    """超限时从**最旧的一天**整组删，删到 90% 以下就停；当天不删。"""
    now = now or time.time()
    today = today or time.strftime("%Y-%m-%d", time.localtime(now))
    limit = max(1, int(limit_mb)) * MB
    groups = _capture_days(runtime_root)
    total = sum(size for items in groups.values() for _p, size in items)
    if total <= limit:
        return {"freed": 0, "removed": [], "total_before": int(total), "total_after": int(total)}
    target = limit * 0.9
    freed = 0
    removed = []
    for day in sorted(groups):
        if total - freed <= target:
            break
        if day == today:
            continue                      # 正在写，绝不动
        items = groups[day]
        day_bytes = sum(size for _p, size in items)
        for path, size in items:
            try:
                os.remove(path)
            except OSError:
                continue
            freed += size
        removed.append({"date": day, "bytes": int(day_bytes), "files": len(items)})
    _log_pruned(runtime_root, [dict(item, reason="limit", at=round(now, 3))
                               for item in removed])
    return {"freed": int(freed), "removed": removed,
            "total_before": int(total), "total_after": int(total - freed)}


def prune_by_age(runtime_root, name, days, max_files=0, now=None):
    """按 mtime 删老文件；max_files>0 时再按"只留最新 N 个"兜底。"""
    now = now or time.time()
    cutoff = now - max(1, int(days)) * DAY
    base = os.path.join(str(runtime_root), name)
    if not os.path.isdir(base):
        return {"removed": 0, "freed": 0}
    files = []
    for dirpath, _dirnames, filenames in os.walk(base):
        for filename in filenames:
            full = os.path.join(dirpath, filename)
            try:
                files.append((full, os.path.getmtime(full), os.path.getsize(full)))
            except OSError:
                pass
    removed = 0
    freed = 0
    keep = []
    for full, mtime, size in files:
        if mtime < cutoff:
            try:
                os.remove(full)
                removed += 1
                freed += size
            except OSError:
                pass
        else:
            keep.append((full, mtime, size))
    if max_files:
        keep.sort(key=lambda item: item[1])
        for full, _mtime, size in keep[:-int(max_files)]:
            try:
                os.remove(full)
                removed += 1
                freed += size
            except OSError:
                pass
    return {"removed": removed, "freed": int(freed)}


def prune_history(runtime_root, days, max_mb, now=None):
    """notes/alerts/review：先按天数，再按总量封顶（超了删最旧）。"""
    result = {"removed": 0, "freed": 0}
    for name in ("notes", "alerts", "review"):
        one = prune_by_age(runtime_root, name, days, now=now)
        result["removed"] += one["removed"]
        result["freed"] += one["freed"]
    limit = max(1, int(max_mb)) * MB
    total = sum(usage(runtime_root)[name]["bytes"] for name in ("notes", "alerts", "review"))
    if total <= limit:
        return result
    files = []
    for name in ("notes", "alerts", "review"):
        base = os.path.join(str(runtime_root), name)
        for dirpath, _dirnames, filenames in os.walk(base):
            for filename in filenames:
                full = os.path.join(dirpath, filename)
                try:
                    files.append((full, os.path.getmtime(full), os.path.getsize(full)))
                except OSError:
                    pass
    files.sort(key=lambda item: item[1])
    for full, _mtime, size in files:
        if total <= limit * 0.9:
            break
        try:
            os.remove(full)
            result["removed"] += 1
            result["freed"] += size
            total -= size
        except OSError:
            pass
    return result


def run(runtime_root, now=None):
    """跑一遍所有策略，返回"谁删了多少"（启动/每日/按钮都走这里）。"""
    cfg = settings({"runtime_root": runtime_root})
    result = {"capture": prune_capture(runtime_root, cfg["capture_max_mb"], now=now),
              "window": prune_by_age(runtime_root, "window", cfg["window_days"],
                                     max_files=cfg["window_max"], now=now),
              "trend": prune_by_age(runtime_root, "trend", cfg["trend_days"], now=now),
              "history": prune_history(runtime_root, cfg["history_days"],
                                       cfg["history_max_mb"], now=now)}
    # 事件流：保留 90 天
    try:
        from . import events as events_mod
        result["events"] = events_mod.prune(runtime_root)
    except Exception:
        result["events"] = {"removed": 0}
    # 目录缓存（顺手清理：90 天前的不再需要）
    try:
        from . import directory
        result["index"] = directory.prune_cache({"runtime_root": runtime_root})
    except Exception:
        result["index"] = {"removed": 0}
    result["settings"] = cfg
    return result


def warn_line(usage_map, cfg):
    """到 80% 时页面那行提示（不弹窗）。"""
    used = usage_map.get("capture", {}).get("mb", 0)
    limit = max(1, int(cfg.get("capture_max_mb") or 100))
    if used >= limit * 0.8:
        return "原始数据已用 %.1fMB / %dMB" % (used, limit)
    return ""


def _retention_line(result):
    """一行说清"删了多少"（日志用）。"""
    parts = []
    capture = result.get("capture") or {}
    if capture.get("removed"):
        days = "、".join(item["date"] for item in capture["removed"])
        parts.append("capture 删 %s（%.1fMB）" % (days, capture.get("freed", 0) / MB))
    for name in ("window", "trend", "history"):
        one = result.get(name) or {}
        if one.get("removed"):
            parts.append("%s 删 %d 个（%.2fMB）" % (name, one["removed"], one.get("freed", 0) / MB))
    return "；".join(parts) if parts else "无需清理"


def tick(paths, logger=None, tick_n=0, every=720):
    """启动（tick_n==0）跑一次，之后每 `every` 次心跳跑一次。返回结果或 None。"""
    try:
        tick_n = int(tick_n)
    except (TypeError, ValueError):
        return None
    if tick_n and tick_n % max(1, int(every)) != 0:
        return None
    result = run(paths.get("runtime_root") or "")
    if logger is not None:
        try:
            logger.append("SYS", "清理：%s" % _retention_line(result))
        except Exception as exc:  swallow("retention.py:282", exc)
    return result
