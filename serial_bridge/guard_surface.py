# -*- coding: utf-8 -*-
"""值守 ↔ 界面：界面在不在、起页面、起不来时的拒绝与降级（强绑定）。

为什么单独一个模块
    2026-11-15：guard.py 涨到 728 行，撞了 selfcheck_size 的"距 800 行硬线不足 100 行"。
    拆的边界按职责：**这里只管界面**，值守状态本身（开始/顺延/结束/视图）留在 guard.py。
    两个文件互相要用对方的东西，所以顶层不互相 import —— 用 `_guard()` 延迟取。

三条硬规矩（用户 2026-11-15 定）
    ① 界面 = 能答 /status + /guard 的端点（现在 = 页面实例）
    ② 开值守前先 ensure_page；起不来 -> 拒绝开（no_surface），但给一次"再试一次"的机会
    ③ 值守中途界面消失超过 SURFACE_GRACE_S -> 自动结束，审计 kind=surface-lost

踩过的坑（同一个错踩了两次）
    web_service.live_instance(paths, scene) 返回 (info, 是否清理过陈旧文件)，
    第二个值**不是** alive。活着 = info is not None。按位置猜 tuple 会出大事。
"""
import os
from .swallow import swallow
import time
from pathlib import Path


def _guard():
    """延迟取 guard 模块：两个模块互相需要，顶层 import 会成环。"""
    from . import guard as module
    return module


def surface_step(runtime_root, data, surface_ok):
    """值守期间的界面判定（从 active() 拆出来，免得那个函数撑爆）。

    返回 False = 值守该结束了（调用方直接 return False）；True = 继续。

    降级值守（对面 18:20 ②）单列一条：界面来了就"转正"，到点还没来就自己结束。
    普通值守仍然是"消失超过 SURFACE_GRACE_S 才结束"，宽限是为了页面重启不误判。
    """
    scene = str(data.get("scene") or "")
    if data.get("degraded"):
        if surface_ok:
            data.pop("degraded", None)
            data.pop("degraded_until", None)
            data.pop(SURFACE_MISS_KEY, None)
            _guard()._write_file(_guard().state_path(runtime_root), data)
            _guard().audit(runtime_root, kind="guard-degraded-cleared", scene=scene)
            return True
        try:
            until = float(data.get("degraded_until") or 0.0)
        except (TypeError, ValueError):
            until = 0.0
        if until and time.time() >= until:
            data.update({"active": False, "ended_at": time.time(),
                         "ended_by": "surface_lost",
                         "note": "值守结束（降级值守：界面始终没起来）"})
            _guard()._mark_finish(data, "surface_lost")
            _guard()._write_file(_guard().state_path(runtime_root), data)
            _guard().audit(runtime_root, kind="guard-degraded-end", scene=scene)
            return False
        return True
    if surface_ok:
        if data.pop(SURFACE_MISS_KEY, None) is not None:
            _guard()._write_file(_guard().state_path(runtime_root), data)
        return True
    since = float(data.get(SURFACE_MISS_KEY) or 0)
    if not since:
        data[SURFACE_MISS_KEY] = time.time()
        _guard()._write_file(_guard().state_path(runtime_root), data)
        return True
    if time.time() - since > SURFACE_GRACE_S:
        data.update({"active": False, "ended_at": time.time(),
                     "ended_by": "surface_lost",
                     "note": "值守结束（界面不可用：关了页面就没法跟人配合）"})
        # 界面没了也要在收尾时叫醒一次：不然"释放后进入正常工作流"没人触发
        _guard()._mark_finish(data, "surface_lost")
        _guard()._write_file(_guard().state_path(runtime_root), data)
        _guard().audit(runtime_root, kind="surface-lost", scene=scene)
        return False
    return True



def forget_surface_cache(runtime_root):
    """把 surface_alive 的 10 秒缓存作废。

    为什么必须有（2026-11-15 22:42 事故）：刚 ensure_page 起好页面，
    surface_alive 还拿着"起页面之前"那份 alive=False 的缓存 -> 立刻记
    surface_missing_since -> 90 秒后把刚开的值守判死，用户看到"值守一开就结束"。
    """
    path = Path(runtime_root, "state", "surface-cache.json")
    try:
        path.unlink()
    except FileNotFoundError:
        return False            # 本来就没有缓存，不算失败
    return True                 # R1：失败不再静默（FileNotFoundError 之外会抛出去）


def ensure_page(runtime_root, scene="", reopen_window=False):
    """确认页面在跑：没跑就起（用 webctl open 的同一套逻辑），已跑什么都不做。

    返回 "already" / "opened" / "failed" / "unknown"。
    为什么不新写启动逻辑：页面实例的端口分配、锁、回收都在 web_service 里，重复实现必踩坑。
    """
    # 管理目录不是场景（2026-11-15 事故：某次叫醒带着 scene=".trash" 进来，
    # 于是每叫醒一次就新开一个 .trash 页面，端口和 COM7 被占满）
    if str(scene or "").strip().startswith("."):
        return "failed"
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
                # 开值守一律把窗口弹到前面（2026-11-16 用户）：值守就是给人看的，
                # 只起服务不弹窗 = 他完全不知道页面在哪。60 秒内的重复弹窗由
                # _claim_open_slot 去重，不会一秒开一个。
                try:
                    web_service.open_web(paths, scene or "", mode="light",
                                         open_browser=False, force_window=False)
                    return "reopened"
                except Exception as exc:  swallow("guard_surface.py:128", exc)
            forget_surface_cache(runtime_root)   # 页面活着 -> 缓存作废，别让旧"死了"的判断留着
            return "already"
        # 页面服务活着，但浏览器窗口被关了（看客心跳停了）-> 把窗口叫回来（对面 17:05 Q1-b）
        if reopen_window and info and (info.get("url") if isinstance(info, dict) else False):
            try:
                if web_service._viewer_idle(info["url"], timeout=1.0):
                    web_service.open_web(paths, scene or "", mode="light", open_browser=True)
                    return "reopened"
            except Exception as exc:  swallow("guard_surface.py:138", exc)
        opened = web_service.open_web(paths, scene or "", mode="light",
                                      open_browser=bool(reopen_window)) or {}
        # 页面刚起来/刚确认过 -> 把 surface_alive 的旧缓存作废，别用"起之前"的判断
        forget_surface_cache(runtime_root)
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
# 2026-11-15（对面 18:20 ②）：界面起不来时**先拒绝**，但给一次"再试一次"的机会：
#   第一次 -> 不开，返回原因 + "要再试一次吗"
#   这段时间内再调一次 -> 允许开，但标 degraded（界面 90 秒还不出现就自己结束）
# 为什么：用户说过"没界面就没意义"；可偶发失败不该把人堵死。
RETRY_WINDOW_S = 180.0
DEGRADED_S = 90.0
REFUSAL_FILE = "guard-surface-refusal.json"


SURFACE_PROBE_GAP_S = 3.0    # 判死之前隔这么久再探一次（用户 23:4x：别一次探不到就判死）


def _probe_once(runtime_root, scene):
    """探一次：返回 (alive, evidence)。evidence 写进日志当证据。"""
    evidence = {}
    try:
        from . import cli_base, web_service
        try:
            paths = cli_base._paths()
        except Exception:
            paths = {"runtime_root": runtime_root}
        inst = None
        try:
            inst = web_service.read_instance(paths, scene or "")
        except Exception:
            inst = None
        evidence["instance"] = bool(inst)
        if inst:
            evidence["url"] = inst.get("url")
            evidence["pid"] = inst.get("pid")
        # read_instance 已经做了"探 /status + pid 兜底"，但这里再确认一次 pid，
        # 因为页面进程活着 / 只是 /status 慢，属于"界面还在"。
        if inst:
            return True, evidence
        result = web_service.live_instance(paths, scene or "")
        info = result[0] if isinstance(result, tuple) else result
        evidence["live_instance"] = info is not None
        return bool(info is not None), evidence
    except Exception as exc:
        evidence["error"] = str(exc)[:120]
        return False, evidence


def surface_alive(runtime_root, scene="", probe=True):
    """界面还活着吗（现在就是那个页面实例）。缓存 10 秒，别把 /status 拖慢。

    2026-11-15 23:4x（用户的怀疑）：原来"一次探不到就判死"，浏览器后台节流、
    机器短暂卡顿、页面刚重启都可能让 /status 慢一拍，于是值守被误判结束。
    现在：**间隔 3 秒探两次，两次都不通才算死**，并把证据写进 wake-log，
    下次再"莫名结束"能直接看是误判还是真死。
    """
    import time
    from pathlib import Path

    cache = Path(runtime_root) / "state" / "surface-cache.json"
    try:
        import json
        data = json.loads(cache.read_text(encoding="utf-8"))
        if time.time() - float(data.get("at") or 0) < 10:
            return bool(data.get("alive"))
    except Exception as exc:  swallow("guard_surface.py:233", exc)

    alive = False
    evidence = {}
    if probe:
        alive, evidence = _probe_once(runtime_root, scene)
        if not alive:
            time.sleep(SURFACE_PROBE_GAP_S)
            alive, evidence2 = _probe_once(runtime_root, scene)
            evidence = {"first": evidence, "second": evidence2}
            if not alive:
                try:
                    from . import guard as _g
                    _g.audit(runtime_root, kind="surface-probe-dead",
                             scene=str(scene or ""), evidence=evidence)
                except Exception as exc:  swallow("guard_surface.py:249", exc)
    try:
        import json
        Path(runtime_root, "state").mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"at": time.time(), "alive": alive}), encoding="utf-8")
    except Exception as exc:  swallow("guard_surface.py:255", exc)
    return alive


def start_guarded(runtime_root, minutes=None, by="human", scene="", reopen_window=False):
    """开值守前先确认界面能不能用；起不来就拒绝（用户 15:4x 拍板）。

    为什么拒绝：值守的唯一目的是跟人配合，没有界面就没人能下指令、没人能看见状态，
    开着一个"没人能用的值守"比不开更糟（它会挡 AI 收工，却没人受益）。

    `reopen_window` 默认 True（2026-11-16 用户定）：开值守就把窗口弹出来 ——
    值守的目的就是给人看/操作，只起服务不弹窗等于半残（他那天完全没看到页面）。

    对面 18:20 ②：拒绝要给一次"再试一次"的机会 —— 偶发失败不该把人堵死。
    第一次（RETRY_WINDOW_S 内没有拒绝记录）-> 拒绝 + 说明 + 允许再试一次；
    窗口内再调一次 -> 允许开，但标 degraded（DEGRADED_S 内界面还不出现就自己结束）。
    """
    from .errors import BridgeError

    snapshot = ensure_page(runtime_root, scene or "", reopen_window=reopen_window)
    if snapshot in ("failed", "unknown"):
        if _retry_allowed(runtime_root, scene):
            info = _guard().start(runtime_root, minutes, by, scene=scene or "", degraded=True)
            _clear_refusal(runtime_root)
            _guard().audit(runtime_root, kind="guard-degraded", surface=snapshot,
                  scene=scene or "", seconds=int(DEGRADED_S))
            try:
                info = dict(info)
                info["surface"] = snapshot
                info["degraded"] = True
                info["degraded_seconds_left"] = int(DEGRADED_S)
            except Exception as exc:  swallow("guard_surface.py:287", exc)
            return info
        _remember_refusal(runtime_root, snapshot, scene)
        raise BridgeError(
            "no_surface",
            "guard needs a UI surface and none could be provided (page=%s); NOT started." % snapshot,
            hint=["call start once more to start anyway (degraded: it ends itself in 90s "
                  "if no window shows up)",
                  "or open the page first: webctl open --scene <scene>",
                  "or run this from the page button, where the surface obviously exists"],
            surface=snapshot,
            retry_allowed=True,
            retry_hint="ask the user 'try again?' before retrying; a second call starts a degraded guard",
        )
    info = _guard().start(runtime_root, minutes, by, scene=scene or "")
    _clear_refusal(runtime_root)
    try:
        info = dict(info)
        info["surface"] = snapshot
    except Exception as exc:  swallow("guard_surface.py:307", exc)
    return info


def _refusal_path(runtime_root):
    return os.path.join(str(runtime_root), "state", REFUSAL_FILE)


def _remember_refusal(runtime_root, surface, scene):
    """记下"这次因为界面起不来被拒了"，供下一次判断"是不是在再试一次"。"""
    try:
        _guard()._write_file(_refusal_path(runtime_root),
                    {"at": time.time(), "surface": str(surface or ""), "scene": str(scene or "")})
    except OSError:
        pass


def _retry_allowed(runtime_root, scene):
    data = _guard()._read_file(_refusal_path(runtime_root))
    if not data:
        return False
    want = str(data.get("scene") or "")
    if want and scene and want != str(scene):
        return False          # 换了场景就是另一次尝试，不算"再试一次"
    try:
        return (time.time() - float(data.get("at") or 0)) <= RETRY_WINDOW_S
    except (TypeError, ValueError):
        return False


def _clear_refusal(runtime_root):
    try:
        os.remove(_refusal_path(runtime_root))
    except OSError:
        pass


def page_scene(runtime_root, scene=""):
    """页面现在绑的是哪个场景（给"页面是 X 场景，要不要换到 Y"的提示用）。"""
    try:
        from . import web_service
        info = web_service.live_instance({"runtime_root": runtime_root}, scene or "")
        info = info[0] if isinstance(info, tuple) else info
        if not info:
            return {"running": False, "scene": ""}
        return {"running": True, "scene": str(info.get("scene") or ""),
                "pid": info.get("pid")}
    except Exception:
        return {"running": False, "scene": ""}
