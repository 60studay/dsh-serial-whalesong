# -*- coding: utf-8 -*-
"""P1：一直听串口（常驻监听），有人要用口就**让开**。

对面 01:20 的要求（判据 1-6）：
  ① 开监听、不发命令 -> 设备自己吐的数据能进 capture，并标 passive
  ② 监听中从 CLI 发 V -> 命令成功、监听自动恢复，日志里能看到"暂停/恢复"
  ③ 让口区间在数据里标出来（listen_gap），复盘不会误判"设备没数据"
  ④ 串口助手抢占 -> 监听自动让开、不报错；它释放后自动恢复
  ⑤ 关掉开关 -> 回到现在的轻模式（不多占口、不联机）
  ⑥ 页面状态能看出"在听 / 让开了"

设计（尽量少动现有收发路径）
  · 监听线程只做一件事：`io.drain(cfg, dev, duration_ms≈500)` 拿被动数据，
    然后 `capture.record(..., passive=True)` + 推一帧给页面（source="passive"）
  · **让口靠 request_pause/release_pause 两个文件标记**，跨进程也有效：
    发命令的一方在 transact 前 request_pause()，等监听把口关掉（状态文件里 active=false），
    跑完 release_pause()，监听自己重新打开
  · 让口区间写 state/listen-gaps.jsonl，页面与复盘都能看到
  · 默认关：prefs 里 listen_enabled 默认 False
"""
import io
import json
import os
import threading
import time

STATE = "listen.json"
GAPS = "listen-gaps.jsonl"
PAUSE = "listen.pause"

_loop = {"thread": None, "stop": None}


def _state_path(runtime_root):
    return os.path.join(str(runtime_root), "state", STATE)


def _pause_path(runtime_root):
    return os.path.join(str(runtime_root), "state", PAUSE)


def _gaps_path(runtime_root):
    return os.path.join(str(runtime_root), "state", GAPS)


def _read_state(runtime_root):
    try:
        return json.load(io.open(_state_path(runtime_root), encoding="utf-8")) or {}
    except Exception:
        return {}


def _write_state(runtime_root, data):
    path = _state_path(runtime_root)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with io.open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        pass


def enabled(paths):
    try:
        from . import uiprefs
        return bool((uiprefs.read_prefs(paths) or {}).get("listen_enabled"))
    except Exception:
        return False


def status(runtime_root):
    data = _read_state(runtime_root)
    paused = os.path.isfile(_pause_path(runtime_root))
    data["paused"] = paused
    data["enabled"] = data.get("enabled", False)
    data["line"] = ("监听中（%.1f 秒前开始）" % (time.time() - float(data.get("since") or time.time()))
                    if data.get("active") and not paused else
                    ("已暂停（有人在用口）" if paused else "未监听"))
    return data


# ── 让口协议（跨进程）────────────────────────────────────────────
def request_pause(runtime_root, timeout=2.0):
    """写让口标记，并等监听真的把口放开（最多 timeout 秒）。"""
    path = _pause_path(runtime_root)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        io.open(path, "w", encoding="utf-8").write(str(time.time()))
    except OSError:
        return False
    deadline = time.time() + max(0.2, float(timeout))
    while time.time() < deadline:
        if not _read_state(runtime_root).get("active"):
            return True
        time.sleep(0.05)
    # 超时：可能是"状态文件说在听、其实进程早没了"的残留 -> 自己清掉，别挡住发送
    state = _read_state(runtime_root)
    pid = state.get("pid")
    if not pid or not _pid_alive(int(pid)):
        state["active"] = False
        _write_state(runtime_root, state)
        return True
    return False


def _pid_alive(pid):
    try:
        import os as _os
        if _os.name == "nt":
            import ctypes
            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
            if not handle:
                return False
            ctypes.windll.kernel32.CloseHandle(handle)
            return True
        _os.kill(int(pid), 0)
        return True
    except Exception:
        return False


def release_pause(runtime_root):
    try:
        os.remove(_pause_path(runtime_root))
    except OSError:
        pass


def record_gap(runtime_root, started, ended=None):
    ended = ended or time.time()
    try:
        with io.open(_gaps_path(runtime_root), "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps({"from": round(started, 3), "to": round(ended, 3),
                                     "ms": int((ended - started) * 1000),
                                     "reason": "command"}, ensure_ascii=False) + "\n")
    except OSError:
        pass


# ── 监听线程 ────────────────────────────────────────────────────
def stop(paths):
    thread = _loop.get("thread")
    event = _loop.get("stop")
    if event is not None:
        event.set()
    if thread is not None and thread.is_alive():
        thread.join(timeout=3)
    _loop["thread"] = None
    _loop["stop"] = None
    runtime_root = paths.get("runtime_root")
    data = _read_state(runtime_root)
    data.update({"active": False, "since": 0})
    _write_state(runtime_root, data)
    release_pause(runtime_root)
    return status(runtime_root)


def start(paths, cfg, device, scene="", idle_gap_s=0.5):
    """开监听线程（幂等：已在跑就直接返回状态）。"""
    runtime_root = paths.get("runtime_root")
    if _loop.get("thread") is not None and _loop["thread"].is_alive():
        return status(runtime_root)
    event = threading.Event()
    _loop["stop"] = event

    def run():
        from . import capture, io as serial_io

        state = {"active": True, "since": time.time(), "scene": scene,
                 "device": device, "frames": 0, "bytes": 0,
                 "pid": os.getpid()}
        _write_state(runtime_root, dict(state, enabled=True))
        ser = None
        gap_start = None
        last_data = time.time()
        last_bucket = time.time()

        def close_port():
            nonlocal ser
            if ser is not None:
                try:
                    ser.close()
                except Exception:
                    pass
                ser = None

        while not event.is_set():
            if os.path.isfile(_pause_path(runtime_root)):
                if gap_start is None:
                    gap_start = time.time()
                close_port()
                state["active"] = False
                _write_state(runtime_root, dict(state, enabled=True))
                time.sleep(0.02)
                continue
            if gap_start is not None:
                ended = time.time()
                record_gap(runtime_root, gap_start, ended)
                try:
                    from . import silence
                    if ended - gap_start >= 1.0:
                        silence.append(runtime_root, gap_start, ended, "listen_gap", device)
                except Exception:
                    pass
                last_data = ended
                gap_start = None
            state["active"] = True
            if ser is None:
                try:
                    ser = serial_io.open_port(cfg, device)
                    ser.timeout = 0.2
                except Exception as exc:
                    state["active"] = False
                    state["last_error"] = str(exc)[:160]
                    _write_state(runtime_root, dict(state, enabled=True))
                    time.sleep(0.5)
                    continue
            _write_state(runtime_root, dict(state, enabled=True))
            try:
                waiting = getattr(ser, "in_waiting", 0) or 0
                chunk = ser.read(waiting if waiting > 0 else 1)
            except Exception as exc:
                state["last_error"] = str(exc)[:160]
                close_port()
                state["active"] = False
                _write_state(runtime_root, dict(state, enabled=True))
                time.sleep(0.3)
                continue
            if not chunk:
                # 新需求【3】：在听、但这一桶没数据 -> 记一条 silence（不碰 capture）
                try:
                    now = time.time()
                    if now - last_bucket >= 10.0:
                        if now - last_data >= 10.0:
                            from . import silence
                            silence.append(runtime_root, last_bucket, now, "silence", device)
                        last_bucket = now
                except Exception:
                    pass
                continue
            state["bytes"] += len(chunk)
            state["frames"] += 1
            last_data = time.time()
            _write_state(runtime_root, dict(state, enabled=True))
            try:
                capture.record(paths, device, chunk, passive=True)
            except Exception:
                pass
            try:
                from . import push as push_mod
                text_out = serial_io._decode_rx(cfg, chunk)
                if text_out:
                    push_mod.push_frame(paths, scene, "", text_out,
                                        source="passive", port=device)
            except Exception:
                pass

        close_port()
        state["active"] = False
        _write_state(runtime_root, dict(state, enabled=True))

    thread = threading.Thread(target=run, name="listen", daemon=True)
    _loop["thread"] = thread
    thread.start()
    time.sleep(0.3)
    return status(runtime_root)
