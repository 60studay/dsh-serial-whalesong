# -*- coding: utf-8 -*-
"""死手开关（B0）：运动类命令发出后 N 秒没有后续命令，就自动发停止命令。

边界（写进 README）：只在常驻进程（页面 / daemon）里跑。
进程全部退出后没人兜底，只能靠设备自己的失联保护。

状态文件：<runtime_root>/state/motion-arm.json
  {"ts":..., "stop":"X", "max_ms":10000, "device":"COM7", "baud":38400, "scene":"车底盘"}
"""
import json
import os
import threading
import time

NAME = "motion-arm.json"
_SENDER = None   # pages/daemon 可以注册一个"用自家句柄发"的函数
_POLL_S = 0.5


def _root_of(cfg):
    return str((cfg or {}).get("_runtime_root") or "")


def _path(cfg):
    root = _root_of(cfg)
    return os.path.join(root, "state", NAME) if root else ""


def _motion(cfg):
    value = (cfg or {}).get("motion")
    return value if isinstance(value, dict) else {}


def _head(command):
    return str(command or "").strip().split(" ")[0].upper()


def note(cfg, command):
    """每次向设备发命令后调用：运动命令 -> 上弦；其它命令 -> 撤弦。

    内部轮询（补采 / 心跳）不算"人/机的后续命令"：否则补采每 150ms 一条 E
    会立刻把弦撤掉，死手开关永远不会触发。
    """
    if str((cfg or {}).get("_reason") or "") in ("polls", "heartbeat"):
        return
    motion = _motion(cfg)
    commands = [str(c).strip().upper() for c in (motion.get("commands") or []) if str(c).strip()]
    if not commands:
        return
    path = _path(cfg)
    if not path:
        return
    stop = str(motion.get("stop_command") or "").strip()
    head = _head(command)
    try:
        if stop and head == stop.upper():
            os.remove(path)
            return
        if head not in commands:
            os.remove(path)
            return
        payload = {
            "ts": time.time(),
            "stop": stop,
            "max_ms": int(motion.get("max_run_ms") or 10000),
            "device": str((cfg or {}).get("_device") or ""),
            "baud": int((cfg or {}).get("baud") or 0),
            "scene": str((cfg or {}).get("_scene_name") or ""),
        }
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False)
    except OSError:
        pass


def note_scene(paths, scene_cfg, device, command):
    """页面/守护进程用：scene_cfg 是场景配置，paths 给 runtime_root。"""
    cfg = dict(scene_cfg or {})
    cfg["_runtime_root"] = str((paths or {}).get("runtime_root") or "")
    cfg["_device"] = str(device or "")
    note(cfg, command)


def set_sender(fn):
    """常驻进程注册：用已握着的串口句柄发停止命令（比 io.transact 再开一次可靠）。"""
    global _SENDER
    _SENDER = fn


class Guard(object):
    def __init__(self, paths, scene_name):
        self.paths = paths
        self.scene = scene_name
        self.stop_event = threading.Event()
        self.thread = None
        self.fired = 0

    def _state(self):
        return os.path.join(str(self.paths.get("runtime_root") or ""), "state", NAME)

    def _fire(self, payload):
        """发停止命令；用 watchdog 身份。先走页面 sender，失败退回 io.transact。"""
        from . import io as serial_io
        cfg = {
            "_runtime_root": str(self.paths.get("runtime_root") or ""),
            "_reason": "watchdog",
            "_via": "watchdog",
            "_scene_name": self.scene,
            "_device": payload.get("device") or "",
            "baud": int(payload.get("baud") or 115200),
            "wait_first_byte_ms": 500,
            "timeout_read_ms": 300,
        }
        command = str(payload.get("stop") or "")
        device = str(payload.get("device") or "")
        if not command or not device:
            return
        error = ""
        sent = False
        by_sender = False
        if _SENDER is not None:
            try:
                _SENDER(command)
                sent = True
                by_sender = True
            except Exception as exc:
                error = "sender:%s" % type(exc).__name__
        if not sent:
            try:
                serial_io.transact(cfg, device, command)
                sent = True
            except Exception as exc:
                error = (error + " transact:%s" % type(exc).__name__).strip()
        waited = max(0.0, time.time() - float(payload.get("ts") or time.time()))
        text = "已自动停车（%d 秒未收到后续命令）" % int(waited)
        if error:
            text += "（发送失败：%s）" % error
        try:
            from . import events as events_mod
            events_mod.append(str(self.paths.get("runtime_root") or ""), "motion-stop",
                              text, payload.get("ts") or time.time(), time.time(),
                              channel=device, extra={"stop": command, "error": error})
        except Exception:
            pass
        try:
            self.paths["_last_motion_stop"] = text
        except Exception:
            pass
        self.fired += 1

    def _loop(self):
        while not self.stop_event.is_set():
            try:
                path = self._state()
                if os.path.isfile(path):
                    claim = path + ".firing"
                    try:
                        os.replace(path, claim)     # 一次性闩：只有一个线程能改名成功
                    except OSError:
                        continue
                    fired = False
                    try:
                        with open(claim, encoding="utf-8-sig") as handle:
                            payload = json.load(handle)
                        if time.time() - float(payload.get("ts") or 0) > \
                                float(payload.get("max_ms") or 10000) / 1000.0:
                            self._fire(payload)
                            fired = True
                    finally:
                        try:
                            if fired:
                                os.remove(claim)
                            else:
                                os.replace(claim, path)   # 还没到期：放回去，下一拍再看
                        except OSError:
                            pass
            except Exception:
                pass
            self.stop_event.wait(_POLL_S)

    def start(self):
        if self.thread:
            return self
        self.thread = threading.Thread(target=self._loop, name="motion-guard", daemon=True)
        self.thread.start()
        return self

    def stop(self):
        self.stop_event.set()
        self.thread = None


def start(paths, scene_name):
    guard = Guard(paths, scene_name).start()
    try:
        paths["_motion_guard"] = guard
    except Exception:
        pass
    return guard
