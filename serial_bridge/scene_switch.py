# -*- coding: utf-8 -*-
"""N16：页面内切换场景（不换窗口、不换端口）。

放在单独模块：supervisor.py 已经 743 行（体检线是离 800 行不足 100 行）。
"""
from .config import load_scene
from .errors import BridgeError


def switch(server, name):
    """停监听/补采 -> 释放口 -> 载入新场景 -> 重置 override -> 重起补采。"""
    from . import polls as polls_mod

    target = str(name or "").strip()
    if not target:
        raise BridgeError("scene_missing", "switch_scene 需要 scene 名字")
    old_name = getattr(server, "scene_name", "")
    try:
        new_scene = load_scene(server.paths["common_config"], server.paths["protocol_root"],
                               target)
    except Exception as exc:
        raise BridgeError("scene_missing", "切不过去：%r" % (exc,))

    try:
        polls_mod.stop(server.paths)
    except Exception:
        pass
    try:
        if getattr(server, "loop", None) is not None:
            server.loop.watch_mode = False
            server.loop.stop()
    except Exception:
        pass

    server.scene = new_scene
    server.scene_name = new_scene.name
    server.override_com = ""
    server.override_baud = 0
    server.override_baud_forced = False
    try:
        server.state.update(port="", baud=0)
    except Exception:
        pass

    started = False
    try:
        started = bool(polls_mod.boot(server.paths, server.scene_name).get("active"))
    except Exception:
        started = False
    return {"ok": True, "old_scene": old_name, "scene": server.scene_name,
            "polls_active": started}
