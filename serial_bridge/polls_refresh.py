# -*- coding: utf-8 -*-
"""补采换口/改配置后的自愈（B67）。"""
import os
import time


def _scene_cfg(paths, scene_name):
    from . import cli_base
    from .config import load_scene
    base = cli_base._paths()
    return load_scene(base["common_config"], base["protocol_root"], scene_name).cfg


def _config_mtime(paths, scene_name):
    from . import cli_base
    base = cli_base._paths()
    for root in str(base.get("protocol_root") or "").split(os.pathsep):
        if not root:
            continue
        cfg_path = os.path.join(root, scene_name, "config.json")
        if os.path.isfile(cfg_path):
            return os.path.getmtime(cfg_path)
    return 0.0


def refresh(paths, scene_name, device_hint=""):
    """对一次账：device / 配置 mtime / 连续失败。返回做了什么。"""
    try:
        from . import polls as polls_mod
        from .ports import resolve_port
        cfg = _scene_cfg(paths, scene_name)
    except Exception:
        return {"did": "skip"}
    state = polls_mod.read_state(paths) or {}
    running_device = str(state.get("device") or "")
    try:
        want = str(resolve_port(dict(cfg)).get("device") or "") or str(device_hint or "")
    except Exception:
        want = str(device_hint or "")
    mtime = _config_mtime(paths, scene_name)
    old_mtime = float(state.get("config_mtime") or 0)
    changed = (want and running_device and want != running_device) or (mtime > old_mtime + 0.5)

    if changed:
        try:
            polls_mod.boot(paths, scene_name, want or running_device, cfg)
            polls_mod.write_state(paths, config_mtime=round(mtime, 3), device=want or running_device)
        except Exception:
            return {"did": "rebuild-failed"}
        return {"did": "rebuild", "from": running_device, "to": want}

    # 连续失败 -> 告警
    fails = int(state.get("consecutive_fail") or 0)
    if fails >= 30 and not state.get("fail_alert_at"):
        try:
            from .state import SharedState
            SharedState(paths, scene_name).append_alert({
                "rule": "补采无回包",
                "reason": "补采连续失败 %d 次（设备 %s 无回包）—— 可能换口/没上电"
                          % (fails, running_device or want or "?"),
                "blame": "polls",
                "channel": running_device or "",
            })
            polls_mod.write_state(paths, fail_alert_at=round(time.time(), 3))
        except Exception:
            pass
        return {"did": "alert"}
    return {"did": "ok"}
