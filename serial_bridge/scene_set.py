# -*- coding: utf-8 -*-
"""B65 场景设置共享 API（页面和 AI 同一套后端）。

要点（对面 11:10）：
  · 点路径白名单 + 类型/范围校验，非法键/值明确拒绝
  · rev 乐观锁：rev 不符立刻返回 conflict，**不等待、不阻塞**
  · 临时文件 + 原子替换；写入 rev+1、rev_at
  · 追加一条 events：{"ts","who","changes":{k:{old,new}}}
"""
import json
import os
import time

NUM_LIMITS = {"quiet_ms": (1, 5000), "timeout_read_ms": (1, 5000),
              "wait_first_byte_ms": (1, 5000), "every_ms": (10, 5000)}
INT_KEYS = {"baud": (300, 2000000)}
STR_KEYS = {"com": 64, "newline": 4, "ack_pattern": 200}
BOOL_KEYS = {"retry_on_no_ack"}
LIST_KEYS = {"auto_cmds", "watch_rules"}


def _runtime_root(paths):
    return str((paths or {}).get("runtime_root") or "")


def _protocol_roots(paths):
    raw = str((paths or {}).get("protocol_root") or "")
    return [part for part in raw.split(os.pathsep) if part]


def scene_dir(paths, scene):
    """在 protocol_root（可能是多个路径拼接）里找场景目录。"""
    for root in _protocol_roots(paths):
        candidate = os.path.join(root, scene)
        if os.path.isfile(os.path.join(candidate, "config.json")):
            return candidate
    return ""


def _read(cfg_path):
    with open(cfg_path, encoding="utf-8-sig") as handle:
        return json.load(handle)


def _coerce(key, value):
    """校验并转换一个键；返回 (ok, new_value, note)。"""
    if key in NUM_LIMITS or key in INT_KEYS:
        low, high = NUM_LIMITS.get(key) or INT_KEYS[key]
        try:
            number = int(value)
        except (TypeError, ValueError):
            return False, None, "需要整数"
        if not (low <= number <= high):
            return False, None, "超出范围 %d~%d" % (low, high)
        return True, number, ""
    if key in STR_KEYS:
        text = str(value if value is not None else "")
        if len(text) > STR_KEYS[key]:
            return False, None, "太长（上限 %d）" % STR_KEYS[key]
        return True, text, ""
    if key in BOOL_KEYS:
        if isinstance(value, bool):
            return True, value, ""
        text = str(value).strip().lower()
        if text in ("1", "true", "yes", "on"):
            return True, True, ""
        if text in ("0", "false", "no", "off"):
            return True, False, ""
        return False, None, "需要 true/false"
    if key in LIST_KEYS:
        if key == "watch_rules":
            if not isinstance(value, list):
                return False, None, "规则必须是数组"
            for item in value:
                if not isinstance(item, dict):
                    return False, None, "规则数组里每项要是对象"
            return True, value, ""
        if isinstance(value, list):
            return True, [str(x) for x in value], ""
        return True, [part.strip() for part in str(value).split(",") if part.strip()], ""
    if key.startswith("command_acks."):
        pattern = str(value if value is not None else "")
        if not pattern:
            return False, None, "regex 不能为空"
        return True, pattern, ""
    return False, None, "不在白名单"


def _put(cfg, key, value):
    """把值放进配置（every_ms / command_acks.* 走点路径）。"""
    if key.startswith("command_acks."):
        cmd = key.split(".", 1)[1]
        acks = cfg.setdefault("command_acks", {})
        acks[cmd] = value
        return acks.get(cmd)
    if key == "every_ms":
        polls = cfg.setdefault("extra_polls", [{}])
        if not polls:
            polls.append({})
        polls[0]["every_ms"] = value
        return polls[0].get("every_ms")
    if key == "auto_cmds":
        watch = cfg.setdefault("watch", {})
        watch["allowed_auto_commands"] = value
        return watch.get("allowed_auto_commands")
    if key == "watch_rules":
        watch = cfg.setdefault("watch", {})
        watch["rules"] = value
        return watch.get("rules")
    cfg[key] = value
    return value


def _get(cfg, key):
    if key.startswith("command_acks."):
        return (cfg.get("command_acks") or {}).get(key.split(".", 1)[1])
    if key == "every_ms":
        polls = cfg.get("extra_polls") or [{}]
        return (polls[0] or {}).get("every_ms")
    if key == "auto_cmds":
        return (cfg.get("watch") or {}).get("allowed_auto_commands")
    if key == "watch_rules":
        return (cfg.get("watch") or {}).get("rules")
    return cfg.get(key)


def _events(paths, scene, who, changes):
    root = _runtime_root(paths)
    if not root:
        return
    path = os.path.join(root, "state", "events.jsonl")
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        row = {"ts": round(time.time(), 3), "kind": "scene-set", "who": who,
               "scene": scene, "changes": changes,
               "time": time.strftime("%Y-%m-%d %H:%M:%S")}
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        pass


def apply(paths, scene, changes, rev=None, who="ai"):
    """改场景配置；冲突立刻返回，不等待。"""
    folder = scene_dir(paths, scene)
    if not folder:
        return {"ok": False, "error": {"kind": "scene_not_found",
                                       "message": "找不到场景「%s」的 config.json" % scene}}
    cfg_path = os.path.join(folder, "config.json")
    try:
        cfg = _read(cfg_path)
    except (OSError, ValueError) as exc:
        return {"ok": False, "error": {"kind": "config", "message": "读配置失败：%r" % (exc,)}}
    current_rev = int(cfg.get("rev") or 0)
    if rev is not None and int(rev) != current_rev:
        return {"ok": False, "conflict": True, "rev": current_rev,
                "note": "配置刚被别人改过，请重读后再写（未写入）"}
    if not isinstance(changes, dict) or not changes:
        return {"ok": False, "error": {"kind": "config", "message": "没有要改的项"}}

    applied = {}
    for key, value in changes.items():
        ok, new_value, note = _coerce(str(key), value)
        if not ok:
            return {"ok": False, "error": {"kind": "config",
                                           "message": "不允许改 %s：%s" % (key, note)},
                    "rev": current_rev}
        old = _get(cfg, str(key))
        if old == new_value:
            continue                     # 无变化就不算改动（不 bump rev、不记 events）
        _put(cfg, str(key), new_value)
        applied[str(key)] = {"old": old, "new": new_value}

    if not applied:
        return {"ok": True, "noop": True, "rev": current_rev, "applied": {},
                "scene": scene, "note": "值没变化，未写盘"}

    cfg["rev"] = current_rev + 1
    cfg["rev_at"] = round(time.time(), 3)
    tmp = cfg_path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(cfg, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp, cfg_path)
    except OSError as exc:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return {"ok": False, "error": {"kind": "config", "message": "写配置失败：%r" % (exc,)},
                "rev": current_rev}
    _events(paths, scene, who, applied)
    return {"ok": True, "rev": cfg["rev"], "applied": applied, "scene": scene}
