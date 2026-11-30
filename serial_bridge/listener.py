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
from .swallow import swallow
import json
import os
import threading
import time

STATE = "listen.json"
GAPS = "listen-gaps.jsonl"
PAUSE = "listen.pause"
STALE_PAUSE_S = 10.0     # 让口标记超过这么久没人清 -> 自愈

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
    # 对面 15:10：状态里记的 pid 已经死了 -> 这份状态是尸检报告，不能当真
    pid = int(data.get("pid") or 0)
    stale = bool(pid) and not _pid_alive(pid)
    if stale:
        data["stale"] = True
        data["active"] = False
        data["line"] = "上次监听已随旧页面进程退出（pid %d 不在了）" % pid
        _write_state(runtime_root, dict(data, active=False, pid=0, paused=False,
                                        enabled=bool(data.get("enabled"))))
        try:
            release_pause(runtime_root)
        except Exception as exc:  swallow("listener.py:87", exc)
        return dict(data, paused=False)
    paused = os.path.isfile(_pause_path(runtime_root))
    data["paused"] = paused
    data["enabled"] = data.get("enabled", False)
    if data.get("active") and not paused:
        if int(data.get("frames") or 0) == 0:
            data["line"] = "监听中（无数据）"        # 16:25 ④：静默设备要把这句话说清楚
        else:
            data["line"] = "监听中（%.1f 秒前开始）" % (
                time.time() - float(data.get("since") or time.time()))
    else:
        data["line"] = "已暂停（有人在用口）" if paused else "未监听"
    return data


# ── 让口协议（跨进程）────────────────────────────────────────────
def request_pause(runtime_root, timeout=2.0):
    """写让口标记，并等监听真的把口放开（最多 timeout 秒）。"""
    # B49：明确没有监听时不阻塞等待 —— 但**标记仍要写**（状态文案/别的读者靠它）
    listener_alive = True
    try:
        state = _read_state(runtime_root)
        if not state.get("active"):
            listener_alive = False
        else:
            pid = state.get("pid")
            if pid and not _pid_alive(int(pid)):
                listener_alive = False
    except Exception as exc:
        swallow("listener.py:b49-fast", exc)
    path = _pause_path(runtime_root)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        io.open(path, "w", encoding="utf-8").write(str(time.time()))
    except OSError:
        return False
    if not listener_alive:
        return True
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
    from .platform_probe import is_pid_alive
    value = is_pid_alive(pid)
    return bool(value) if value is not None else True   # E：None=未知，保守当作活着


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


def last_known_baud(paths, device):
    """这个口"最近一次成功通信"用的速率（从 capture 的 meta 里读）。"""
    try:
        from . import capture
        stamps = []
        base = capture.channel_dir(paths, device)
        for name in sorted(os.listdir(base)):
            if not name.endswith(".meta.jsonl"):
                continue
            for line in io.open(os.path.join(base, name), encoding="utf-8"):
                if line.strip():
                    row = json.loads(line)
                    stamps.append((float(row.get("ts") or 0), int(row.get("baud") or 0)))
        if not stamps:
            return 0
        stamps.sort()
        return stamps[-1][1]
    except Exception:
        return 0


def start(paths, cfg, device, scene="", idle_gap_s=0.5, force=False):
    """开监听线程（幂等：已在跑就直接返回状态）。

    【4】对面 20:30：页面绑的是 示例板(115200)、口上其实是示例设备(38400) 时，
    监听照样按 115200 读，读成乱码还一直"已暂停"。所以启动前先比一次速率。
    """
    runtime_root = paths.get("runtime_root")
    want = int((cfg or {}).get("baud") or 0)
    last = last_known_baud(paths, device)
    if not force and want and last and int(last) != want:
        return {"active": False, "paused": False, "enabled": False,
                "refused": "baud_mismatch", "device": device,
                "scene_baud": want, "last_baud": last,
                "line": "拒绝监听：这个口上次成功是 %d，场景写的是 %d，可能绑错设备"
                        % (last, want)}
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
                except Exception as exc:  swallow("listener.py:238", exc)
                ser = None

        while not event.is_set():
            if os.path.isfile(_pause_path(runtime_root)):
                if gap_start is None:
                    gap_start = time.time()
                # 【2】对面 20:30：实测卡在"已暂停"21 小时不自愈。
                # 让口标记超过 STALE_PAUSE_S 且没有人在发命令 -> 自己恢复。
                if time.time() - gap_start >= STALE_PAUSE_S:
                    release_pause(runtime_root)
                    try:
                        from . import events as _events
                        _events.append(runtime_root, "listen_resumed",
                                       "监听自愈：让口标记超过 %d 秒，已自动恢复"
                                       % int(STALE_PAUSE_S),
                                       time.time(), time.time(), channel=device,
                                       extra={"from": "listener"})
                    except Exception as exc:  swallow("listener.py:257", exc)
                    gap_start = None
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
                except Exception as exc:  swallow("listener.py:272", exc)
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
                except Exception as exc:  swallow("listener.py:307", exc)
                continue
            state["bytes"] += len(chunk)
            state["frames"] += 1
            last_data = time.time()
            _write_state(runtime_root, dict(state, enabled=True))
            try:
                capture.record(paths, device, chunk, passive=True)
            except Exception as exc:  swallow("listener.py:316", exc)
            try:
                from . import push as push_mod
                text_out = serial_io._decode_rx(cfg, chunk)
                if text_out:
                    push_mod.push_frame(paths, scene, "", text_out,
                                        source="passive", port=device)
            except Exception as exc:  swallow("listener.py:324", exc)

        close_port()
        state["active"] = False
        _write_state(runtime_root, dict(state, enabled=True))

    thread = threading.Thread(target=run, name="listen", daemon=True)
    _loop["thread"] = thread
    thread.start()
    time.sleep(0.3)
    return status(runtime_root)
