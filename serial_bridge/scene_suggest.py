# -*- coding: utf-8 -*-
"""S3：对话沉淀的"问不问"与"别建要记住"。

state/scene-suggest.json:
  {"declined": {"设备名": {"at": 时间戳, "count": 1}}, "asked": {...}}

函数：
  suggest(paths, name) -> {"action": "create"|"ask"|"skip", "note": str}
     · 同名场景已存在 -> create（等于"已记过"，直接说"已有场景"）
     · 用户说过"别建"且 7 天内 -> skip（不再追问）
     · 否则 ask（问一句要不要记）
  decline(paths, name) -> 记一次"别建"
"""
import io
from .swallow import swallow
import json
import os
import time

DECLINE_DAYS = 7.0


def _path(paths):
    return os.path.join(str((paths or {}).get("runtime_root") or "."), "state",
                        "scene-suggest.json")


def _load(paths):
    try:
        with io.open(_path(paths), encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(paths, data):
    try:
        path = _path(paths)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False)
    except OSError:
        pass


def suggest(paths, name):
    name = str(name or "").strip()
    if not name:
        return {"action": "skip", "note": "没给设备名，不建也不问"}
    try:
        from .config import load_scene
        load_scene(paths["common_config"], paths["protocol_root"], name)
        return {"action": "exists", "note": "已经有同名场景「%s」，不用再建" % name}
    except Exception as exc:  swallow("scene_suggest.py:54", exc)
    data = _load(paths)
    row = (data.get("declined") or {}).get(name) or {}
    at = float(row.get("at") or 0)
    if at and (time.time() - at) < DECLINE_DAYS * 86400:
        elapsed = time.time() - at
        when = "刚刚" if elapsed < 86400 else "%d 天前" % int(elapsed / 86400)
        return {"action": "skip",
                "note": "你%s说过别建「%s」，这次不再问" % (when, name)}
    return {"action": "ask",
            "note": "要不要把这个设备记成场景「%s」？（下次就不用再讲一遍）" % name}


def decline(paths, name):
    name = str(name or "").strip()
    if not name:
        return {"ok": False, "note": "没给设备名"}
    data = _load(paths)
    declined = data.get("declined") or {}
    row = declined.get(name) or {}
    row["at"] = round(time.time(), 3)
    row["count"] = int(row.get("count") or 0) + 1
    declined[name] = row
    data["declined"] = declined
    _save(paths, data)
    return {"ok": True, "note": "记住了：%d 天内不再问「%s」" % (int(DECLINE_DAYS), name)}


def main(paths, args):
    """CLI 门面（cli.py 只调它，避免主文件涨行）。"""
    import json
    if getattr(args, "decline", False):
        result = decline(paths, args.name)
    else:
        result = suggest(paths, args.name)
    print(json.dumps({"ok": True, "data": result}, ensure_ascii=False))
    return 0
