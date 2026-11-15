# -*- coding: utf-8 -*-
"""值守（guard）：人开一段"值守"后，AI 不许把端口/网页收掉，要留在现场听口令。

为什么要有它
    用户把车架在台架上、开着网页、人站在车边 —— 这时候 AI 一拍脑袋 `serial_close`
    把口放了，人就一个人在现场，AI 还觉得自己"收工了"。
    值守是一个**状态文件**加一套**拒收**：期间只有人能结束，AI 想知道"现在该干什么"
    直接读 `brief()`。

为什么是英文
    这份东西是给**模型**看的（拒绝原因 + 该干什么），模型读英文更省 token、歧义更少。
    给人看的中文文案在页面上，不放这里。

状态文件
    `<runtime>/state/guard.json`
    {"active": true, "until": 1794659999, "minutes": 30, "started_by": "human"}
"""
import json
import os
import time

DEFAULT_MINUTES = 5
NOTE_NAG_S = 60.0          # 超过这么久没读 notes，就催 AI 去看
IDLE_END_S = 300.0         # 这么久没有人工输入 -> 值守自动结束（用户 00:30）

YOUR_JOB = ("Guard is active: listen to the user, put their command on the serial port, "
            "report the result back to them. Do not wrap up on your own.")

WHY = [
    "Only the user can end it (the 'end guard' button) or it expires.",
    "If you close the port, the user is left alone on the bench with no one listening.",
]

SHOULD_DO = [
    "Read notes first every turn (nags after 60s).",
    "Keep the port open; do not reopen or re-enumerate it.",
    "X = stop, W <s1> <s2> <s3> <s4> = drive, P = status. Ask if unsure.",
]


def state_path(runtime_root):
    return os.path.join(str(runtime_root), "state", "guard.json")


def _read_file(path):
    try:
        with open(path, encoding="utf-8-sig") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_file(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def raw(runtime_root):
    """原样读状态（不做到期判断）。"""
    return _read_file(state_path(runtime_root))


def seconds_left(runtime_root):
    data = raw(runtime_root)
    if not data.get("active"):
        return 0.0
    try:
        return max(0.0, float(data.get("until") or 0) - time.time())
    except (TypeError, ValueError):
        return 0.0


def _last_human_at(runtime_root):
    """最近一次**人**说话的时刻（notes 里 actor=human 的最大 ts）；读不到就当现在。"""
    try:
        from . import notes as notes_mod
        scene = ""
        try:
            data = raw(runtime_root)
            scene = str(data.get("scene") or "")
        except Exception:
            scene = ""
        rows = notes_mod.listing(runtime_root, scene, since=0) if scene else []
        stamps = [float(r.get("ts") or 0) for r in rows if str(r.get("actor")) == "human"]
        if stamps:
            return max(stamps)
    except Exception:
        pass
    return 0.0


def active(runtime_root):
    """现在是不是在值守里（到期自动作废并落盘，别让"过期坚守"骗人）。"""
    data = raw(runtime_root)
    if not data.get("active"):
        return False
    left = seconds_left(runtime_root)
    try:
        started_at = float(data.get("started_at") or 0.0)
    except (TypeError, ValueError):
        started_at = 0.0
    # 从"开值守"和"最后一次人说话"里取**较晚**的那个算起：
    # 否则刚开值守时，如果上一条人话已经是 6 分钟前，一开就立刻被判空闲结束。
    # 2026-11-15（用户）：值守必须有人能用的界面。界面消失超过宽限期 -> 自动结束。
    try:
        if not surface_alive(runtime_root, str(data.get("scene") or "")):
            since = float(data.get(SURFACE_MISS_KEY) or 0)
            if not since:
                data[SURFACE_MISS_KEY] = time.time()
                _write_file(state_path(runtime_root), data)
            elif time.time() - since > SURFACE_GRACE_S:
                data["active"] = False
                data["ended_at"] = time.time()
                data["ended_by"] = "surface_lost"
                data["note"] = "值守结束（界面不可用：关了页面就没法跟人配合）"
                _write_file(state_path(runtime_root), data)
                audit(runtime_root, kind="surface-lost", scene=str(data.get("scene") or ""))
                return False
        else:
            if data.pop(SURFACE_MISS_KEY, None) is not None:
                _write_file(state_path(runtime_root), data)
    except Exception:
        pass

    reference = max(started_at, _last_human_at(runtime_root))
    if (time.time() - reference) > IDLE_END_S:
        data["active"] = False
        data["ended_at"] = time.time()
        data["ended_by"] = "idle"
        data["note"] = "值守结束（5 分钟无人工输入）"
        try:
            _write_file(state_path(runtime_root), data)
        except OSError:
            pass
        return False
    if left <= 0:
        data["active"] = False
        data["ended_at"] = time.time()
        data["ended_by"] = "expired"
        try:
            _write_file(state_path(runtime_root), data)
        except OSError:
            pass
        return False
    return True


def start(runtime_root, minutes=None, by="human", scene=""):
    minutes = int(minutes or DEFAULT_MINUTES)
    who = (by or "human")
    data = {"active": True, "until": time.time() + minutes * 60.0,
            "scene": str(scene or ""),
            "minutes": minutes, "started_by": who, "started_via": who,
            "started_at": time.time()}
    _write_file(state_path(runtime_root), data)
    return view(runtime_root)


def touch(runtime_root, by="human"):
    """人在说话 -> 值守顺延一个完整时长（用户 23:3x：有人说话倒计时不算数）。

    只延 active 的值守；已经结束的不复活。
    """
    if not active(runtime_root):
        return view(runtime_root)
    data = raw(runtime_root)
    minutes = int(data.get("minutes") or DEFAULT_MINUTES)
    data["until"] = time.time() + minutes * 60.0
    data["last_human_at"] = time.time()
    try:
        _write_file(state_path(runtime_root), data)
    except OSError:
        pass
    return view(runtime_root)


def stop(runtime_root, by="human"):
    data = raw(runtime_root)
    data.update({"active": False, "ended_at": time.time(), "ended_by": by or "human"})
    _write_file(state_path(runtime_root), data)
    return view(runtime_root)


def view(runtime_root):
    """/status 用：{active, minutes_left, started_by}。"""
    if not active(runtime_root):
        return {"active": False, "minutes_left": 0, "started_by": ""}
    data = raw(runtime_root)
    left = int(round(seconds_left(runtime_root) / 60.0))
    return {"active": True, "seconds_left": int(max(0, seconds_left(runtime_root))),
            "minutes_left": left,
            "started_by": data.get("started_by") or "human",
            "started_via": data.get("started_via") or data.get("started_by") or "human"}


def _notes_stale(runtime_root):
    try:
        from . import notes as notes_mod
        last = float(notes_mod.last_read_at(runtime_root) or 0.0)
    except Exception:
        return True
    return (time.time() - last) > NOTE_NAG_S


def brief(runtime_root):
    """每次工具返回都带的那一段：让任何一个 AI 都被同一句话提醒当前职责。"""
    info = view(runtime_root)
    if not info["active"]:
        return {"active": False}
    return {
        "active": True,
        "minutes_left": info["minutes_left"],
        "please_read_notes": _notes_stale(runtime_root),
        "your_job": YOUR_JOB,
    }


def refuse(runtime_root, action="close"):
    """值守期间该拒绝的调用：抛 BridgeError(guard_active)，带英文 why / should_do。"""
    from .errors import BridgeError

    info = view(runtime_root)
    if not info["active"]:
        return None
    return BridgeError(
        "guard_active",
        "Cannot %s: the user started a guard session (%d min left) and is waiting."
        % (action, info["minutes_left"]),
        hint=list(SHOULD_DO),
        why=list(WHY),
        should_do=list(SHOULD_DO),
        guard={"minutes_left": info["minutes_left"], "started_by": info["started_by"]},
    )


def write_wake(runtime_root, scene="", text=""):
    """让插件 JS 去"叫醒"会话：写一份 state/wake.json（3 秒内被消费）。

    会话 id 由 JS 侧补（Python 不知道 DSH 的 session id）—— 见 index.js 的 checkWake。
    """
    import json
    import time
    import uuid
    from pathlib import Path

    state_dir = Path(runtime_root) / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "id": uuid.uuid4().hex[:12],
        "at": int(time.time() * 1000),
        "scene": str(scene or ""),
        "text": str(text or "值守已开。先读一下留言/通讯板，再继续工作；有串口的事直接做。"),
    }
    (state_dir / "wake.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return payload


def wake_session(runtime_root, scene="", source="页面按钮入口触发", session="", text=""):
    """人点「开始值守」时叫醒 AI（Python 侧直接调 DSH 会话 RPC，不依赖 JS 定时器）。

    结果写 state/last-wake.json，页面读 /status.last_wake 就能显示「叫醒：已通知会话」
    或「叫醒失败：<原因>」。返回 (ok, payload)。
    """
    import json
    import time
    from pathlib import Path

    if not text:
        text = "值守已开。先读一下留言/通讯板，再继续工作；有串口的事直接做。"

    # ①（对面 16:30）先把页面确认起来：没跑就起，已在跑什么都不做，起不来也不影响叫醒。
    # 实现只有一份：guard.ensure_page()（早期这里内联过一版，把 live_instance 的返回值
    # 当 dict 用，导致永远 "failed" —— 2026-11-15 复测时发现，已合并）。
    page_state = ensure_page(runtime_root, scene or "", reopen_window=True)

    try:
        from . import wake as wake_mod
        result = wake_mod.send(runtime_root, text, session_id=str(session or ""),
                               scene=scene or "", source=source)
    except Exception as exc:                     # 叫醒失败不能影响"开值守"本身
        result = {"ok": False, "reason": str(exc)[:120]}
    payload = {
        "page": page_state,
        "source": source,
        "deduped": bool(result.get("deduped")),
        "eta_s": result.get("eta_s"),
        "mode": str(result.get("mode") or ""),
        "idle_ms": result.get("idle_ms"),
        "result": "ok" if result.get("ok") else "error",
        "reason": "" if result.get("ok") else str(result.get("reason") or "unknown"),
        "target": str(result.get("target") or ""),
        "target_title": str(result.get("target_title") or ""),
        "origin": str(result.get("origin") or ""),
        "at": int(time.time() * 1000),
        "scene": str(scene or ""),
    }
    try:
        state = Path(runtime_root) / "state"
        state.mkdir(parents=True, exist_ok=True)
        (state / "last-wake.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return bool(result.get("ok")), payload


def ensure_page(runtime_root, scene="", reopen_window=False):
    """确认页面在跑：没跑就起（用 webctl open 的同一套逻辑），已跑什么都不做。

    返回 "already" / "opened" / "failed" / "unknown"。
    为什么不新写启动逻辑：页面实例的端口分配、锁、回收都在 web_service 里，重复实现必踩坑。
    """
    try:
        from . import web_service

        paths = {"runtime_root": runtime_root}
        # live_instance 返回 (info, alive) 元组 —— 2026-11-15 踩过：当成 dict 用会抛异常，
        # 被上层 except 吞掉后表现为"ensure_page 永远 unknown"。
        result = web_service.live_instance(paths, scene or "")
        # live_instance 返回 (info, alive)。**必须看 alive**：
        # 实例文件残留（url 还在但进程已死）时 info 依然有 url，
        # 只看 url 会把它当"已经在跑"，页面就永远起不来（2026-11-15 实测踩到）。
        # 同上：第二值是"清理过没"，不是 alive；活着就是 info is not None
        info = result[0] if isinstance(result, tuple) else result
        alive = info is not None
        if alive and info and (info.get("url") if isinstance(info, dict) else False):
            if reopen_window:
                try:
                    if web_service._viewer_idle(info["url"], timeout=1.0):
                        web_service.open_web(paths, scene or "", mode="light", open_browser=True)
                        return "reopened"
                except Exception:
                    pass
            return "already"
        # 页面服务活着，但浏览器窗口被关了（看客心跳停了）-> 把窗口叫回来（对面 17:05 Q1-b）
        if reopen_window and info and (info.get("url") if isinstance(info, dict) else False):
            try:
                if web_service._viewer_idle(info["url"], timeout=1.0):
                    web_service.open_web(paths, scene or "", mode="light", open_browser=True)
                    return "reopened"
            except Exception:
                pass
        opened = web_service.open_web(paths, scene or "", mode="light", open_browser=False) or {}
        # 探活抖了一下也会走到这里；open_web 自己知道是不是复用了现有实例
        if opened.get("already_running"):
            return "already"
        return "opened" if opened.get("url") else "failed"
    except Exception:
        return "unknown"


# ══════════════════════════════════════════════════════════════════════════
# 值守 ↔ 界面：**强绑定**（用户 2026-11-15 定的架构规矩，改之前先读这段）
#
# 为什么：值守的唯一目的是"跟人配合"。没有窗口 = 没人能下指令、没人能看见状态，
#         开着的值守只会挡住 AI 收工，却没人受益。
#
# 三条硬规矩：
#   ① 界面 = 能答 /status 和 /guard 的服务端点（现在=页面实例）
#      以后做侧边栏 / Windows 浮窗，只要能答这两个端点，就是同一套"界面"，规则自动适用。
#   ② 开值守前先 ensure_page：起不来 -> 抛 no_surface **拒绝开**（见 start_guarded）
#      只有"页面按钮"那条路例外——按钮就在界面上，界面必然存在。
#   ③ 值守中途界面消失超过 SURFACE_GRACE_S（90 秒，宽限防页面重启误判）
#      -> active 变 false，留痕「值守结束（界面不可用）」，审计 kind=surface-lost
#
# 踩过的坑（同一个错踩了两次，别再踩）：
#   web_service.live_instance(paths, scene) 返回的是 (info, 是否清理过陈旧文件)，
#   第二个值**不是** alive。活着 = info is not None。按位置猜 tuple 会出大事。
# ══════════════════════════════════════════════════════════════════════════
SURFACE_GRACE_S = 90.0
SURFACE_MISS_KEY = "surface_missing_since"


def surface_alive(runtime_root, scene="", probe=True):
    """界面还活着吗（现在就是那个页面实例）。缓存 10 秒，别把 /status 拖慢。

    以后侧边栏 / Windows 浮窗只要能答 http 的 /status，实现同一个 probe 就能接进来。
    """
    import time
    from pathlib import Path

    cache = Path(runtime_root) / "state" / "surface-cache.json"
    try:
        import json
        data = json.loads(cache.read_text(encoding="utf-8"))
        if time.time() - float(data.get("at") or 0) < 10:
            return bool(data.get("alive"))
    except Exception:
        pass

    alive = False
    if probe:
        try:
            from . import cli_base, web_service
            # 必须用完整 paths：只给 runtime_root 时 live_instance 拿不全，会把活着的页面判成 False
            try:
                paths = cli_base._paths()
            except Exception:
                paths = {"runtime_root": runtime_root}
            result = web_service.live_instance(paths, scene or "")
            # live_instance 的第二值是"是否清理过陈旧文件"，不是 alive！
            # 活着 = info is not None（2026-11-15 第二次踩这个坑）
            info = result[0] if isinstance(result, tuple) else result
            alive = info is not None
        except Exception:
            alive = False
    try:
        import json
        Path(runtime_root, "state").mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"at": time.time(), "alive": alive}), encoding="utf-8")
    except Exception:
        pass
    return alive


def audit(runtime_root, **fields):
    """把一次值守/叫醒相关的事件追加到 state/wake-log.jsonl（可事后核对）。

    为什么需要它：值守状态只有"当前值"，没有历史。用户做对照实验时
    （一条值守开着发、一条关着发），事后无法判断当时是哪种状态 —— 这是缺口。
    """
    import json
    import time
    from pathlib import Path

    try:
        row = {"at": int(time.time() * 1000), "t": time.strftime("%H:%M:%S")}
        row.update(fields)
        path = Path(runtime_root) / "state" / "wake-log.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        pass


def wake_on_notes_enabled(runtime_root):
    """值守期间"有人说话就叫醒我"的开关。默认开（用户 15:2x 要求照 QQ 那样）。

    想关的话：state/wake-on-notes.json 写 {"enabled": false}。
    """
    import json
    from pathlib import Path

    try:
        data = json.loads((Path(runtime_root) / "state" / "wake-on-notes.json")
                          .read_text(encoding="utf-8"))
        return bool(data.get("enabled", True))
    except Exception:
        return True


AWAIT_HEARTBEAT_S = 25.0


def ai_is_waiting(runtime_root):
    """AI 是否正在这一轮里"等你说话"（serial_wait 期间会写心跳）。

    作用：避免"我在 wait 里已经能收到你的话"还被页面注入一条，变成新的一轮。
    """
    import time
    from pathlib import Path

    try:
        data = json.loads((Path(runtime_root) / "state" / "awaiting-ai.json")
                          .read_text(encoding="utf-8"))
        return (time.time() - float(data.get("at") or 0)) < AWAIT_HEARTBEAT_S
    except Exception:
        return False


ACTIVE_GRACE_S = 60.0


def ai_recently_active(runtime_root, window_s=ACTIVE_GRACE_S):
    """最近 window_s 秒内有没有工具调用（= AI 还在这一轮里干活）。

    用途：AI 刚回复完、还没重新 wait 的那段空隙里，人来消息不该注入成新一轮；
    消息会留在 notes 里，AI 下一次 wait 会按 seq 游标取回来（不会丢）。
    """
    import time
    from pathlib import Path

    try:
        data = json.loads((Path(runtime_root) / "state" / "last-session.json")
                          .read_text(encoding="utf-8"))
        at = float(data.get("at") or 0) / 1000.0
        return (time.time() - at) < window_s
    except Exception:
        return False


def maybe_wake_on_note(runtime_root, scene="", text=""):
    """人对 AI 说了一句话 -> 如果值守开着，就叫醒 AI 一次。

    节流：state/wake-throttle.json 记上次时间，默认 3 秒内只叫一次（连打几句合并）。
    实现成后台线程：写留言不能因为叫醒而变慢或失败。
    """
    import json
    import threading
    import time
    from pathlib import Path

    try:
        is_active = bool(active(runtime_root))
        is_enabled = bool(wake_on_notes_enabled(runtime_root))
        waiting = ai_is_waiting(runtime_root)
        audit(runtime_root, kind="note", text=str(text or "")[:60],
              guard_active=is_active, notes_switch=is_enabled, ai_waiting=waiting)
        if waiting:
            # 我在 wait 里等着，你的话会直接从 wait 的返回值里给我 —— 不要再注入成新一轮
            audit(runtime_root, kind="note-skip", reason="ai_is_waiting")
            return False
        if ai_recently_active(runtime_root):
            # 刚还在干活（工具调用在 60 秒内）：算同一轮，消息留在 notes 里等下一次 wait 取
            audit(runtime_root, kind="note-skip", reason="ai_recently_active")
            return False
        if not is_active:
            return False
        if not is_enabled:
            return False
        throttle_file = Path(runtime_root) / "state" / "wake-throttle.json"
        now = time.time()
        try:
            last = float(json.loads(throttle_file.read_text(encoding="utf-8")).get("last_at") or 0)
        except Exception:
            last = 0.0
        if now - last < 3.0:
            audit(runtime_root, kind="note-skip", reason="throttled", since_s=round(now - last, 1))
            return False
        try:
            throttle_file.parent.mkdir(parents=True, exist_ok=True)
            throttle_file.write_text(json.dumps({"last_at": now}), encoding="utf-8")
        except OSError:
            pass
    except Exception:
        return False

    _line = "有人在跟你说话：%s（读留言后回他）" % (str(text or "")[:60] or "（见留言）")

    def _run():
        try:
            ok, payload = wake_session(runtime_root, scene or "", source="页面·有人在跟你说话",
                                       text=_line)
            audit(runtime_root, kind="note-wake", ok=bool(ok),
                  result=(payload or {}).get("result"),
                  reason=(payload or {}).get("reason"), target=(payload or {}).get("target"))
        except Exception as exc:
            audit(runtime_root, kind="note-wake", ok=False, reason=str(exc)[:80])

    try:
        threading.Thread(target=_run, daemon=True).start()
    except Exception:
        return False
    return True


def start_guarded(runtime_root, minutes=None, by="human", scene="", reopen_window=False):
    """开值守前先确认界面能不能用；起不来就拒绝（用户 15:4x 拍板）。

    为什么拒绝：值守的唯一目的是跟人配合，没有界面就没人能下指令、没人能看见状态，
    开着一个"没人能用的值守"比不开更糟（它会挡 AI 收工，却没人受益）。
    """
    from .errors import BridgeError

    snapshot = ensure_page(runtime_root, scene or "", reopen_window=reopen_window)
    if snapshot in ("failed", "unknown"):
        raise BridgeError(
            "no_surface",
            "guard needs a UI surface and none could be provided (page=%s)." % snapshot,
            hint=["open the page first: webctl open --scene <scene>",
                  "or run this from the page button, where the surface obviously exists",
                  "guard was NOT started on purpose: without a window nobody can talk to you"],
            surface=snapshot,
        )
    info = start(runtime_root, minutes, by, scene=scene or "")
    try:
        info = dict(info)
        info["surface"] = snapshot
    except Exception:
        pass
    return info


def start_from_page(runtime_root, action, minutes=30, scene="", via="", session=""):
    """页面按钮那条路：start / extend / stop。

    从 supervisor.guard_action 搬过来（2026-11-15：supervisor 涨到 702 行，超硬上限）。
    行为不变：
      · 已经开着又点一次 -> 只续时，不注入
      · via != "button"（脚本打这个接口）-> 不注入
      · 真按钮 -> 叫醒（空闲 steer / 忙 queue）
    """
    action = str(action or "start").strip().lower()
    if action in ("stop", "end"):
        return {"ok": True, "guard": stop(runtime_root, "human")}

    was_active = bool(active(runtime_root))
    info = start_guarded(runtime_root, int(minutes or 30), "human", scene=scene or "")
    if was_active:
        return {"ok": True, "guard": info, "wake": {"skipped": "guard already active"}}
    if str(via or "") != "button":
        return {"ok": True, "guard": info,
                "wake": {"skipped": "not a button click (via=%r)" % (via,)}}
    try:
        wake_session(runtime_root, scene or "", source="页面按钮入口触发",
                     session=str(session or ""))
    except Exception:
        pass
    return {"ok": True, "guard": info}
