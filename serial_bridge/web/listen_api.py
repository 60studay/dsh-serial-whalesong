from ..swallow import swallow
# -*- coding: utf-8 -*-
"""P1：常驻监听的页面接口（status / start / stop）。"""


class ListenMixin(object):
    def listen(self, body):
        from .. import listener, uiprefs

        action = str((body or {}).get("action") or "status")
        root = self.paths["runtime_root"]
        if action == "stop":
            return {"ok": True, "listen": listener.stop(self.paths)}
        if action in ("start", "on", "off"):
            if action in ("on", "off"):
                uiprefs.write_prefs(self.paths, {"listen_enabled": action == "on"})
                if action == "off":
                    return {"ok": True, "listen": listener.stop(self.paths)}
            try:
                scene = self.scene
                cfg = dict(scene.cfg) if scene else {}
                device = (self.current_device() or {}).get("device") or ""
                if not device:
                    return {"ok": False, "error": {"message": "还没有可用的串口"}}
                return {"ok": True, "listen": listener.start(self.paths, cfg, device,
                                                             scene=self.scene.name)}
            except Exception as exc:
                return {"ok": False, "error": {"message": str(exc)}}
        state = listener.status(root)
        # 15:10：旧进程死了且开关是开的 -> 当前进程接管（不等用户点）
        if (state.get("stale") or not state.get("active")) and state.get("enabled"):
            try:
                scene = self.scene
                device = (self.current_device() or {}).get("device") or ""
                if device:
                    state = listener.start(self.paths, dict(scene.cfg) if scene else {},
                                           device, scene=self.scene.name, force=True)
                    state["healed"] = True
            except Exception as exc:  swallow("listen_api.py:38", exc)
        return {"ok": True, "listen": state}
