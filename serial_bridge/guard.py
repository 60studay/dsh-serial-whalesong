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
from .swallow import swallow
import os
import time

from .guard_surface import (  # noqa: F401  （re-export：调用方仍然只认 guard）
    DEGRADED_S,
    REFUSAL_FILE,
    RETRY_WINDOW_S,
    SURFACE_GRACE_S,
    SURFACE_MISS_KEY,
    ensure_page,
    start_guarded,
    surface_alive,
    surface_step as _surface_step,
)

DEFAULT_MINUTES = 5
QUIET_SELFRUN_SECONDS = 120      # S2：自开值守短于 2 分钟且没人说话 -> 不叫醒
NOTE_NAG_S = 60.0          # 超过这么久没读 notes，就催 AI 去看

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
    except Exception as exc:  swallow("guard.py:103", exc)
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
        surface_ok = bool(surface_alive(runtime_root, str(data.get("scene") or "")))
    except Exception:
        surface_ok = True

    try:
        if _surface_step(runtime_root, data, surface_ok) is False:
            return False
    except Exception as exc:  swallow("guard.py:129", exc)

    # 2026-11-15 23:5x（用户定的规矩）：值守只该有三种结束方式 ——
    #   ① 倒计时到点  ② 用户点结束  ③ 页面根本起不来（启动时就说明过的降级)
    # "5 分钟没人说话就结束"（IDLE_END_S）删掉了：它和"到点"重复，而且设 30 分钟值守时
    # 会在第 5 分钟就把值守偷偷杀掉 —— 用户明确说这属于"不该出现的退出机制"。
    if left <= 0:
        data["active"] = False
        data["ended_at"] = time.time()
        data["ended_by"] = "expired"
        _mark_finish(data, "expired", runtime_root)
        try:
            _write_file(state_path(runtime_root), data)
        except OSError:
            pass
        return False
    return True




def _mark_finish(data, reason, runtime_root=""):
    """值守结束时留一个"该收尾了"的标记：谁也别在状态查询里叫醒，交给 tick()。

    为什么不在 active() 里直接叫醒：/status 每秒都被页面轮询，在这里叫会疯狂注入。
    E2（14:30）：顺便写一份复盘清单（logs/review/），事后不用翻三处日志。
    """
    if not isinstance(data, dict):
        return
    started = float(data.get("started_at") or 0)
    owner = str(data.get("started_by") or "")
    duration = (time.time() - started) if started else 0
    # S2（对面 01:20 修订）：判据从"到点结束"改成"谁开的 + 多长 + 有没有人说话"——
    #   AI 自己开的、短于 2 分钟、这段没人说过话 -> 不叫醒（reason 是 stop 也一样）
    #   人自己开的 -> 无论多短都叫醒；超过 2 分钟的自开值守 -> 也叫醒（值得汇报）
    from .quiet import had_human_talk
    quiet_selfrun = (owner != "human" and duration < QUIET_SELFRUN_SECONDS
                     and not had_human_talk(runtime_root or "", data.get("scene") or "",
                                            started))
    if not quiet_selfrun:
        data["pending_wake"] = {"reason": str(reason or "end"), "at": time.time()}
    else:
        data.pop("pending_wake", None)
    try:
        started = float(data.get("started_at") or 0)
        minutes = round((time.time() - started) / 60.0, 1) if started else 0
        from . import review as review_mod
        try:   # 14:10：值守结束扫本次区间的事件
            from . import events as _events
            _events.window(runtime_root or "", started, data.get("ended_at") or time.time())
        except Exception as exc:  swallow("guard.py:180", exc)
        review_mod.write_review(runtime_root or data.get("_runtime_root") or "",
                                data.get("scene") or "",
                                reason=reason,
                                extra={"值守时长": "%s 分钟" % minutes,
                                       "开始于": time.strftime(
                                           "%Y-%m-%d %H:%M:%S",
                                           time.localtime(started)) if started else "?",
                                       "结束方式": "%s" % (reason or "?")})
    except Exception as exc:  swallow("guard.py:190", exc)


def start(runtime_root, minutes=None, by="human", scene="", degraded=False):
    minutes = int(minutes or DEFAULT_MINUTES)
    who = (by or "human")
    data = {"active": True, "until": time.time() + minutes * 60.0,
            "scene": str(scene or ""),
            "minutes": minutes, "started_by": who, "started_via": who,
            "started_at": time.time()}
    if degraded:
        data["degraded"] = True
        data["degraded_until"] = time.time() + DEGRADED_S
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
    _mark_finish(data, "stop", runtime_root)
    _write_file(state_path(runtime_root), data)
    # 结束了就不再算"正在再试一次"（放到 guard_surface 里，这里延迟取）
    try:
        from . import guard_surface as _surface
        _surface._clear_refusal(runtime_root)
    except Exception as exc:  swallow("guard.py:235", exc)
    return view(runtime_root)


# ── deferred：值守中"暂停往后步骤"的账本（用户 2026-11-15 20:1x）────────────
# 值守里我不做深想/改代码/写报告，但不能忘：记在这里，值守结束的收尾消息带上它。
DEFERRED_MAX = 8


def list_deferred(runtime_root):
    items = raw(runtime_root).get("deferred")
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def add_deferred(runtime_root, text, scene=""):
    """记一笔"值守结束后要办的活"（空文本 = 只看不写）。"""
    text = str(text or "").strip()
    if not text:
        return list_deferred(runtime_root)
    data = raw(runtime_root)
    items = data.get("deferred")
    if not isinstance(items, list):
        items = []
    items.append({"text": text[:120], "at": round(time.time(), 3),
                  "scene": str(scene or data.get("scene") or "")})
    data["deferred"] = items[-DEFERRED_MAX:]
    try:
        _write_file(state_path(runtime_root), data)
    except OSError:
        pass
    audit(runtime_root, kind="deferred-add", text=text[:60])
    return list_deferred(runtime_root)


def clear_deferred(runtime_root):
    data = raw(runtime_root)
    if data.pop("deferred", None) is not None:
        try:
            _write_file(state_path(runtime_root), data)
        except OSError:
            pass


# ── tick：页面每 ~5 秒调一次（对面 17:35 ①② 的落地）────────────────────────
def _compensate_path(runtime_root):
    return os.path.join(str(runtime_root), "state", "compensate.json")


def _compensate_seq(runtime_root):
    try:
        return int(_read_file(_compensate_path(runtime_root)).get("seq") or 0)
    except (TypeError, ValueError):
        return 0


def _set_compensate_seq(runtime_root, seq):
    try:
        _write_file(_compensate_path(runtime_root), {"seq": int(seq), "at": time.time()})
    except OSError:
        pass


def tick(runtime_root, scene=""):
    """值守的两个"后台该做的事"，都放在这里，由页面心跳线程每 ~5 秒调一次。

    ① 值守刚结束 -> **叫醒 AI 一次**，把 deferred 账本带给它（否则"释放后进入
       正常工作流"这件事没人触发：我一轮结束就放空了）。
    ② 值守中 -> **补投未读**：目标会话不在跑（running=false）却有没读过的
       human->ai 留言 -> 注入一次。没有这一步，"running 就不注入"必漏消息。
    """
    import json
    import threading
    from pathlib import Path

    if not active(runtime_root):
        # active() 自己可能刚把 pending_wake 写进去（界面超时就是它判的），所以重读一次
        data = raw(runtime_root)
        pending = data.get("pending_wake")
        if not isinstance(pending, dict):
            return {"did": "idle"}
        data.pop("pending_wake", None)
        try:
            _write_file(state_path(runtime_root), data)
        except OSError:
            pass
        scene_name = str(scene or data.get("scene") or "")
        items = list_deferred(runtime_root)
        reason = str(pending.get("reason") or "end")
        text = "值守结束了（%s）。现在可以做深度分析 / 改代码 / 写结论了。" % reason
        if items:
            text += " 你这段时间记下欠着的：" + "；".join(str(i.get("text") or "") for i in items[:5])
        audit(runtime_root, kind="finish-wake", reason=reason, deferred=len(items))
        try:
            threading.Thread(target=wake_session,
                             args=(runtime_root, scene_name, "值守结束叫醒", "", text),
                             daemon=True).start()
        except Exception as exc:  swallow("guard.py:332", exc)
        return {"did": "finish-wake", "deferred": len(items)}

    # ── ② 值守中：补偿注入 ──────────────────────────────────────────────
    if not wake_on_notes_enabled(runtime_root):
        return {"did": "switch-off"}
    # 我正在某趟 serial_wait 里等 -> 那句话会从 wait 的返回值进来，别再补投一遍
    # （2026-11-16 13:11 实测：wait 和补投同时拿到同一句，用户看到重复的两条）
    if ai_is_waiting(runtime_root):
        return {"did": "ai-waiting"}
    scene_name = str(scene or data.get("scene") or "")
    target = ""
    running = None
    try:
        from . import wake as wake_mod
        target = wake_mod.pick_target(runtime_root)
        running = wake_mod.session_running(runtime_root, target)
    except Exception:
        running = None
    if running:
        return {"did": "session-running"}
    try:
        from . import notes as notes_mod
        # 起点取"补偿水位"和"我读到哪"里更靠后的那个：否则补偿会把**我已经读过**的
        # 老留言再投一遍（2026-11-15 23:3x 实测：补投把两条端到端测试留言又发了一次）
        floor = max(_compensate_seq(runtime_root), int(notes_mod.last_read_seq(runtime_root) or 0))
        # E1（17:10）：只有人亲手打的（page-user）才算"你说过"。
        # 脚本调 /send（page-script）、CLI、AI 自己写的不进补投。
        unread = [r for r in notes_mod.listing(runtime_root, scene_name, since=floor, target="ai")
                  if str(r.get("actor") or "") == "human"
                  and str(r.get("source") or "page-user") == "page-user"]
    except Exception:
        unread = []
    if not unread:
        return {"did": "no-unread"}
    seq = max(int(r.get("seq") or 0) for r in unread)
    said = "；".join(str(r.get("text") or "")[:40] for r in unread[-3:])
    sources = "/".join(sorted({str(r.get("source") or "page-user") for r in unread}))
    text = "（补投 · 来源 %s）值守中你说过、但我这一轮没读到的话：%s" % (sources, said)
    _set_compensate_seq(runtime_root, seq)
    audit(runtime_root, kind="note-compensate", seq=seq, count=len(unread), target=target)
    try:
        threading.Thread(target=wake_session,
                         args=(runtime_root, scene_name, "页面·补投未读", "", text),
                         daemon=True).start()
    except Exception as exc:  swallow("guard.py:378", exc)
    return {"did": "compensate", "seq": seq, "count": len(unread)}


def view(runtime_root):
    """/status 用：{active, minutes_left, started_by}。"""
    if not active(runtime_root):
        return {"active": False, "minutes_left": 0, "started_by": ""}
    data = raw(runtime_root)
    left = int(round(seconds_left(runtime_root) / 60.0))
    info = {"active": True, "seconds_left": int(max(0, seconds_left(runtime_root))),
            "minutes_left": left,
            "started_by": data.get("started_by") or "human",
            "started_via": data.get("started_via") or data.get("started_by") or "human"}
    if data.get("degraded"):
        # 界面还没起来的降级值守：告诉人"它 90 秒内会自己结束"，别让人以为一切正常
        info["degraded"] = True
        try:
            info["degraded_seconds_left"] = max(
                0, int(round(float(data.get("degraded_until") or 0) - time.time())))
        except (TypeError, ValueError):
            info["degraded_seconds_left"] = 0
    return info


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


def wake_session(runtime_root, scene="", source="页面按钮入口触发", session="", text="", mode=""):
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
    # 【3】对面 20:30：值守不许重开/刷新用户正在用的页面 —— 只确认服务在跑，不弹窗
    page_state = ensure_page(runtime_root, scene or "", reopen_window=False)

    try:
        from . import wake as wake_mod
        result = wake_mod.send(runtime_root, text, session_id=str(session or ""),
                               scene=scene or "", source=source, mode=str(mode or ""))
        # 记成"这个页面归它"：下次页面有人说话就优先叫它，不再回退到"最近调工具的会话"
        # （对面 18:5x：CLI 开的页面没有 opener session，原来每次都叫错会话）
        if result.get("ok") and result.get("target"):
            wake_mod.remember_owner(runtime_root, str(result.get("target")), scene or "")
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
    except Exception as exc:  swallow("guard.py:537", exc)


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

    mode = ""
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
        # 2026-11-15 23:5x 实测纠正：目标会话**在跑**不是"跳过"，而是"用 steer 送进去"。
        #   mode="steer" -> inbox 的 next-step：在这**一轮**的下一步就交给我（像工具返回）
        #   mode="queue" -> inbox 的 next-turn：等这一轮结束再开新的一轮（用户最烦的形态）
        target = ""
        running = None
        try:
            from . import wake as wake_mod
            target = wake_mod.pick_target(runtime_root)
            running = wake_mod.session_running(runtime_root, target)
        except Exception:
            running = None
        mode = "steer" if running else ""
        if running is None and ai_recently_active(runtime_root):
            # 查不到 running 时才用旧的 60 秒经验：刚动过工具 -> 也按"同一轮"送
            mode = "steer"
            audit(runtime_root, kind="note-mode", reason="ai_recently_active->steer")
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
                                       text=_line, mode=mode)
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
    except Exception as exc:  swallow("guard.py:698", exc)
    return {"ok": True, "guard": info}
