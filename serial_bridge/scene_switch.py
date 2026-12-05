# -*- coding: utf-8 -*-
"""N16：页面内切换场景（不换窗口、不换端口）。

放在单独模块：supervisor.py 已经 743 行（体检线是离 800 行不足 100 行）。
"""
from .config import load_scene
from .swallow import swallow
from .errors import BridgeError


def _holders(server, scene):
    """这个场景会用的口，还有哪个页面在占。"""
    from . import page_registry
    from .ports import resolve_port
    device = ""
    try:
        device = str(resolve_port(dict(scene.cfg or {})).get("device") or "")
    except Exception:
        device = str((scene.cfg or {}).get("com") or "")
    if not device:
        return [], ""
    rows = page_registry.shared_with(server.paths, device)
    return [{"scene": row.get("scene"), "pid": row.get("pid")} for row in rows], device


def switch(server, name, mode="", actor="page"):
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

    # N24：目标口被别的页面占着时，不静默切；先问人（三选一）
    holders, target_device = _holders(server, new_scene)
    wanted = str(mode or "").strip().lower()
    if holders and wanted not in ("force", "readonly"):
        return {"ok": False, "needs_choice": True, "scene": new_scene.name,
                "device": target_device, "holders": holders,
                "options": ["readonly", "force", "cancel"]}
    readonly = wanted == "readonly"
    if wanted == "check":
        return {"ok": True, "needs_choice": False, "scene": new_scene.name,
                "device": target_device, "holders": holders, "readonly": readonly}

    try:
        if getattr(server, "loop", None) is not None:
            server.loop.watch_mode = False
            server.loop.stop()
    except Exception as exc:  swallow("scene_switch.py:59", exc)

    identity_note = ""

    server.scene = new_scene
    server.scene_name = new_scene.name
    # B22：state 必须跟着换绑到新场景，否则 scene_prev 写进旧场景文件
    try:
        from .state import SharedState
        server.state = SharedState(server.paths["runtime_root"], new_scene.name)
    except Exception as exc:
        swallow("scene_switch.py:rebind-state", exc)
    # N25：留下"从哪来、谁切的"，供状态轨和"切回"
    try:
        import time as _time
        server.state.update(scene_prev=old_name, scene_prev_at=round(_time.time(), 3),
                            scene_switch_by=str(actor or "page"))
    except Exception as exc:  swallow("scene_switch.py:67", exc)
    # B10/B11：切完立刻把"最终口/波特率"写进 state（不等下一拍 /status）
    try:
        from .ports import resolve_port
        _final = resolve_port(dict(new_scene.cfg or {}))
        _final_device = str(_final.get("device") or "")
    except Exception as exc:
        swallow("scene_switch.py:final-device", exc)
        _final_device = str((new_scene.cfg or {}).get("com") or "")
    _final_baud = int((new_scene.cfg or {}).get("baud") or 0)
    try:
        server.state.update(port=_final_device, baud=_final_baud)
    except Exception as exc:
        swallow("scene_switch.py:final-state", exc)
    server.override_com = ""
    server.override_baud = 0
    server.override_baud_forced = False
    server._device_cache = None
    try:
        # 旧场景残留的"手动选口/波特率"不能带进新场景（否则 /status 会指到别的口）
        server.state.update(port="", baud=0, override_com="", override_baud=0)
    except Exception as exc:  swallow("scene_switch.py:76", exc)

    # 切场景：旧场景的利率样本与计数清掉（否则 rate_1h 混着两个设备）
    try:
        import os as _os
        hits = _os.path.join(server.paths["runtime_root"], "state", "polls-hits.jsonl")
        if _os.path.isfile(hits):
            _os.remove(hits)
        polls_mod.write_state(server.paths, ok_count=0, fail_count=0,
                              rate_1h=None, samples_1h=0, avg_interval_ms=None,
                              samples_n=0, last_err="", no_match=False,
                              stopped_at=None, active=False)
    except Exception as exc:  swallow("scene_switch.py:89", exc)

    started = False
    device = target_device or ""
    try:
        from .ports import resolve_port
        device = str(resolve_port(dict(server.scene.cfg or {})).get("device") or "")
    except Exception:
        device = ""
    if readonly:
        server.readonly = True
        polls_mod.write_state(server.paths, stopped_at=None, active=False,
                              scene=server.scene_name, device=device, readonly=True)
        return {"ok": True, "old_scene": old_name, "scene": server.scene_name,
            "switch_by": str(actor or "page"),
            "transitioning": transitioning,
            "identity_note": identity_note,
                "device": device, "polls_active": False, "readonly": True,
                "holders": holders}
    # B26：切场景要清掉"运行期手动改过的口/波特率"，否则 /status 还是旧值，
    # 侧栏波特率下拉就停在旧场景那档（横幅却按新场景显示，两个数字打架）
    try:
        server.override_com = ""
        server.override_baud = 0
        server.override_baud_forced = False
    except Exception as exc:
        swallow("scene_switch.py:clear-override", exc)

    server.readonly = False
    started = True
    transitioning = True

    def _rebuild_polls():
        """后台：停旧补采 -> 身份解析 -> 起新补采（慢的全在这）。"""
        try:
            polls_mod.stop(server.paths, wait_s=6.0)
        except Exception as exc:  swallow("scene_switch.py:bg-stop", exc)
        try:
            import time as _time
            _time.sleep(0.3)      # B17：等句柄释放再探活
            from . import identity_resolve
            _info = identity_resolve.resolve(server.paths, server.scene)
            if _info.get("device") and _info.get("source") in ("identity", "ident-cache"):
                server.scene.cfg["com"] = _info["device"]
                server.scene.cfg["baud"] = int(_info.get("baud")
                                               or server.scene.cfg.get("baud") or 115200)
                polls_mod._log(server.paths, "切场景后身份解析：%s"
                               % (_info.get("note") or _info.get("device")))
        except Exception as exc:  swallow("scene_switch.py:bg-ident", exc)
        try:
            result = polls_mod.boot(server.paths, server.scene_name,
                                    device=str(server.scene.cfg.get("com") or ""),
                                    cfg=dict(server.scene.cfg or {}))
            polls_mod._log(server.paths, "切场景后补采：%s（active=%s，pid=%d）"
                           % (result.get("line") or "-", bool(result.get("active")),
                              __import__("os").getpid()))
        except Exception as exc:  swallow("scene_switch.py:bg-boot", exc)

    try:
        import threading
        threading.Thread(target=_rebuild_polls, name="scene-switch-polls", daemon=True).start()
    except Exception as exc:
        swallow("scene_switch.py:bg-thread", exc)
    # N22：人类在页面切场景 -> 顺带收回控制权（默认开，设置里可关）
    control_note = ""
    try:
        from . import uiprefs
        prefs = uiprefs.read_prefs(server.paths)
        if prefs.get("scene_switch_take_control", True):
            # control("human") 自己会校验"当前能否收权"（ai/paused 才允许）
            try:
                server.control("human", actor="human")
                control_note = "人接管（切场景）"
            except Exception:
                control_note = ""
    except Exception:
        control_note = ""

    return {"ok": True, "old_scene": old_name, "scene": server.scene_name,
            "switch_by": str(actor or "page"),
            "transitioning": transitioning,
            "identity_note": identity_note,
            "device": device, "polls_active": started,
            "control_note": control_note}
