"""网页状态查询（status / poll / alerts）

网页每 700ms 轮询一次，所有只读展示都走这里。

这里用的是 mixin：方法体拿的还是 self，所以 self.state / self.loop /
self.ports 和拆之前完全一样，行为零变化。
"""

import os
import time

from ..channel import run_evidence
from ..config import load_scene
from ..swallow import swallow
from ..errors import BridgeError
from ..ports import BAUD_CHOICES, guess_port, resolve_port, scan_ports
from ..rules import CHECK_SOURCES, RULE_TYPES, merge_watch, normalize_check_source
from ..transport import describe_transport as transport_describe
from .. import io as serial_io
from .status_cache import StatusCacheMixin


_OBS = {"value": None, "at": 0.0, "key": None, "busy": False}
_OBS_TTL_S = 5.0


def _observe_revalidate(paths, scene, channel, key):
    """后台线程里重算 observe（单飞由调用方保证）。"""
    try:
        value = _observe(paths, scene, channel)
        _OBS.update(value=value, at=time.time(), key=key)
    except Exception as exc:  swallow("status.py:_obs-bg", exc)
    finally:
        _OBS["busy"] = False


def observe_for_status(paths, scene, channel):
    """stale-while-revalidate：宁可给旧值，也不让 HTTP 等 5 秒。"""
    key = (scene, channel)
    now = time.time()
    fresh = (_OBS["value"] is not None and _OBS["key"] == key
             and (now - _OBS["at"]) < _OBS_TTL_S)
    if fresh:
        return _OBS["value"], False
    if not _OBS["busy"]:
        _OBS["busy"] = True
        try:
            import threading
            threading.Thread(target=_observe_revalidate,
                             args=(paths, scene, channel, key),
                             name="observe-refresh", daemon=True).start()
        except Exception as exc:
            swallow("status.py:_obs-start", exc)
            _OBS["busy"] = False
    value = _OBS["value"] if _OBS["key"] == key else None
    return value, True


def _observe(paths, scene, channel):
    """观测面板的数据（第 3 件）：一行说清"压缩生效没/省了多少/哪里出过错"。"""
    try:
        from .. import observe, pipeline
        info = pipeline.source_of(paths, scene)
        data = observe.panel(paths, scene, channel, info)
        data["line"] = observe.render_line(data)
        return data
    except Exception:
        return {}




_CAP_CACHE = {"key": None, "at": 0.0, "value": None}


def capture_status_cached(paths, channel):
    """capture 状态 2 秒内复用（它每次要读文件尾部，实测 70~160ms）。"""
    key = (str(paths.get("runtime_root") or ""), str(channel or ""))
    now = time.time()
    if _CAP_CACHE["key"] == key and (now - _CAP_CACHE["at"]) < 2.0:
        return _CAP_CACHE["value"]
    value = _capture_status(paths, channel)
    _CAP_CACHE.update(key=key, at=now, value=value)
    return value


def _capture_status(paths, channel):
    """capture 一行状态：开没开、谁在写、今天写了多少（给 /status 和页面用）。"""
    try:
        from .. import capture as capture_mod
        stats = capture_mod.stats(paths, channel)
        return {"enabled": bool(stats.get("enabled")), "channel": str(channel),
                "writer_pid": capture_mod.writer_pid(paths, channel),
                "bytes_today": int(stats.get("raw_bytes") or 0),
                "chunks": int(stats.get("chunks") or 0),
                # 13:15 第 4 条：把根目录绝对路径打出来，一眼对账（工具/CLI 可能不是同一个根）
                "root": capture_mod.root_path(paths)}
    except Exception:
        return {"enabled": False, "channel": str(channel), "writer_pid": 0, "bytes_today": 0}


def _notes_last_read_at(paths):
    try:
        from .. import notes
        return float(notes.last_read_at(paths["runtime_root"]) or 0)
    except Exception:
        return 0.0


def _user_wait(paths):
    try:
        from .. import user_wait
        return user_wait.current(paths["runtime_root"])
    except Exception:
        return None


def _pending_question(paths):
    try:
        from .. import pending_question
        return pending_question.current(paths["runtime_root"])
    except Exception:
        return None


def _ports_detected(paths):
    """接了哪些设备：口号 + 位置 + 别名 + 最近归哪个场景（16:45 B2）。"""
    try:
        from .. import port_history, port_names
        from ..ports import scan_ports
        out = []
        for item in scan_ports():
            if not str(item.get("vid_pid") or "").strip():
                continue          # 只列真 USB 口，蓝牙虚拟口不算"接了的设备"
            device = str(item.get("device") or "")
            location = str(item.get("location") or "")
            out.append({
                "device": device,
                "location": location,
                # 只给"哪个口/在哪"，不贴场景标签（用户：别替功能下定义）
                "alias": port_names.name_of(paths["runtime_root"], location) if location else "",
            })
        return out
    except Exception:
        return []


def _shared_pages(server, port):
    try:
        from .. import page_registry
        if not port:
            # N17：用"自己登记过的端口"，不再现场解析（解析会重试、拖慢 /status，
            # 而且抢不到口时解析必然失败 —— 最需要提示的那一方反而看不到）
            try:
                row = page_registry.own_row(server.paths) or {}
                port = str(row.get("port") or "").upper()
            except Exception:
                port = ""
        if not port:
            try:
                port = str((server.scene.cfg or {}).get("com") or "").upper()
            except Exception:
                port = ""
        try:
            page_registry.register_self(server)      # 顺手刷新自己的登记（端口可能刚解析出来）
        except Exception as exc:
            swallow("status.py:112", exc)
        rows = page_registry.shared_with(server.paths, port)
        return [{"pid": row.get("pid"), "scene": row.get("scene")} for row in rows]
    except Exception:
        return []


def _ai_activity(paths):
    """B64：AI 最近一次工具动作（页面显示"正在做：X"）。失败就返回 None。"""
    try:
        import json
        import os
        import time
        root = str((paths or {}).get("runtime_root") or ".")
        path = os.path.join(root, "state", "ai-activity.json")
        if not os.path.isfile(path):
            return None
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle) or {}
        at = float(data.get("at") or 0)
        if not at:
            return None
        return {"tool": str(data.get("tool") or ""), "detail": str(data.get("detail") or ""),
                "done": bool(data.get("done")), "at": at,
                "age_ms": int(max(0.0, time.time() - at) * 1000)}
    except Exception:
        return None


class StatusMixin(StatusCacheMixin):

    # ── 状态 ────────────────────────────────────────────────────────────────
    def set_prefs(self, body):
        """页面改偏好（08:25）：只认白名单里的键，写进 uiprefs（单写者规矩照旧）。

        以前页面 post('/prefs') 一直 404 —— 字符集那个开关其实没保存成功过。
        """
        from .. import uiprefs
        patch = {}
        if isinstance(body, dict):
            for key in ("cmdpalette_enabled", "text_encoding",
                    "retention_capture_max_mb", "retention_window_days",
                    "retention_window_max", "retention_trend_days",
                    "retention_history_days", "retention_history_max_mb"):
                if key in body:
                    patch[key] = body[key]
        if not patch:
            return {"ok": False, "error": {"kind": "config", "message": "没有可改的偏好项"}}
        try:
            saved = uiprefs.write_prefs(self.paths, patch)
        except Exception as exc:
            return {"ok": False, "error": {"kind": "config", "message": str(exc)}}
        return {"ok": True,
                "prefs": {"cmdpalette_enabled": bool((saved or {}).get("cmdpalette_enabled", True)),
                          "text_encoding": (saved or {}).get("text_encoding") or "auto"}}

    def effective_watch(self):
        """网页看到、判定用的 watch config：**config打底、状态覆盖，空值不覆盖**。

        以前 status() 只读状态文件，而状态文件里根本不存 rules
        （rules 在场景 config.json）→ 三方打架：
            config.json 5 条 / GET /rules 5 条 / GET /status 0 条
        用户点完"添加规则"看到列表还是空的，就会以为没保存、反复添加同一条。
        """
        try:
            self.scene.reload_if_changed()
        except Exception as exc:
            swallow("status.py:154", exc)
        return merge_watch(self.scene.watch_cfg(), self.state.read().get("watch") or {})


    def _status_snapshot(self, write_timing=True):
        import time as _time
        _marks = {}
        _t_all = _time.time()
        def _timed(lap, name, func, *args, **kwargs):
            started = _time.time()
            try:
                return func(*args, **kwargs)
            finally:
                lap(name, started)

        def _lap(name, since):
            _marks[name] = round((_time.time() - since) * 1000.0, 1)
            return _time.time()

        # 1.44：有倒计时就顺手结算（不然页面看到的是"已经过期但还没翻转"的旧状态）
        try:
            self.state.expire_human_command()
        except Exception as exc:
            swallow("status.py:170", exc)
        _t_state = _time.time()
        current = self.state.read()
        _lap("state_read", _t_state)
        _t_watch = _time.time()
        watch_cfg = self.effective_watch()
        _lap("watch_cfg", _t_watch)
        autosend_alive = self._autosend_thread is not None and self._autosend_thread.is_alive()
        data = {
            "ok": True,
            "pid": os.getpid(),
            "scene": self.scene.name,
            "mode": self.mode,
            "control": current.get("state"),
            # 11:50 第 8 件：AI 上次读留言的时间（工作区级，不按场景分）
            "notes_last_read_at": _timed(_lap, "notes", _notes_last_read_at, self.paths),
            "ai_activity": _ai_activity(self.paths),
            # 任务 1（对面 23:50 ③）：capture 状态要能一眼看见 —— 谁在写、今天写了多少
            "capture": _capture_status(self.paths, self.scene.name),   # 下面会用 device 覆盖
            "control_since": current.get("since"),
            "watch": watch_cfg,
            "bauds": BAUD_CHOICES,
            # watch_running 表示"后台自动循环是否在跑"：
            # 监视模式占口、或定时发送已开启，都算在跑（UI 用它显示状态）。
            "watch_running": self.loop.running or (autosend_alive and bool(watch_cfg.get("send_enabled"))),
            "port_held": self.loop.running,
            "sent_count": self.autosend_stats.get("sent", 0),
            # 定时发送的"准不准"要能被用户自己看见，而不是靠感觉：
            # skipped = 因为上一轮被收发拖住而跳过的次数（不补发），
            # avg_gap_ms = 最近 20 次的实际平均间隔（滚动）。
            "sent_skipped": self.autosend_stats.get("skipped", 0),
            "avg_gap_ms": self.autosend_stats.get("avg_gap_ms", 0),
            "autosend_error": self.autosend_stats.get("last_error", ""),
            "watch_error": self.loop.last_error,
            # 1.44：人接管的倒计时（epoch 秒；None=永久）。前端按它本地算"还剩几秒"，
            # 不额外轮询。返回前先结算一次到期，保证字段和 state 一致。
            "control_until": current.get("control_until"),
            # 14:15 ④：字段只留一个名字，control_by 是 changed_by 的旧别名，已删
        "control_changed_by": current.get("changed_by") or "",
            # 18:55：带 streak 的版本（前端"连续 20 次命中"提示要用）
            "alerts": _timed(_lap, "alerts", self.state.read_alerts_with_streak, 5),
            "port": current.get("port") or "",
        # 16:45 B2：接了的端口（含别名与"最近归哪个场景"），页面一行 chip 用它
        "ports_detected": _timed(_lap, "ports_detected", _ports_detected, self.paths),
        # 16:45 B1：有没有在等人回答"用哪个口"（页面据此显示倒计时/❓）
        "pending_question": _timed(_lap, "pending_question", _pending_question, self.paths),
        # 16:55：用户按下的「等待」——AI 什么都不做，等到期或来新指令
        "user_wait": _timed(_lap, "user_wait", _user_wait, self.paths),
            # 15:20 ⑥：波特率以**实际用的那个**为准（transport.baud），否则页面会显示
            # "COM10 @ 115200" 而实际按 38400 在发，用户以为波特率错了
            "baud": int((self.effective_cfg() or {}).get("baud")
                        or current.get("baud") or 0),
            # 1.18：页面上手动选的串口存这儿，重启后仍然生效；空串 = 走 config 的匹配规则
            # N17：同一个物理口还有别的页面在跑（多页面抢口会导致乱码）
            "shared_with": _shared_pages(self, current.get("port") or ""),
            # H9-3：实际补采间隔（配置值 + 实际值都给出）
            "polls": (lambda: (lambda st: {
                "active": bool(st.get("active")),
                "configured_ms": st.get("configured_ms"),
                "actual_interval_ms": st.get("actual_interval_ms"),
                "avg_interval_ms": st.get("avg_interval_ms"),
                "wait_owner_ms": st.get("wait_owner_ms"),
            })(__import__("serial_bridge.polls", fromlist=["polls"]).read_state(self.paths)))(),
            "readonly": bool(getattr(self, "readonly", False)),
            "override_com": self.override_com,
            "override_baud": self.override_baud,
            "hold_released_reason": self.ports.hold_released_reason,
            "state_path": self.state.path,
            # 失效标签自救时探测哪些端口（1.27：原来写死在前端，属于"这台机器的环境知识"）
            "probe_ports": self.probe_ports(),
            # 解析不出串口时，把"现在插着哪些"和"需要人选一个"直接告诉前端 ——
            # 让页面**问人**，而不是悄悄锁在一个打不开的口上（用户 22:5x）。
            # 1.61：静态文件指纹（页面拿它和自己加载时间比，判断"我是不是旧的"）
            "static_stamp": self.static_stamp(),
            "port_choices": self.port_choices(),
            "needs_port_choice": None,          # 等解析结果出来再填（见下）
        }
        try:
            _t_dev = _time.time()
            now_ts = time.time()
            cache = getattr(self, "_device_cache", None)
            if cache and (now_ts - cache[0]) < 30.0:
                resolved = cache[1]
            else:
                resolved = self.current_device()
                self._device_cache = (now_ts, resolved)
            _lap("current_device", _t_dev)
            data["resolved"] = resolved
            data["port"] = resolved["device"]
            # capture 按**通道=串口**记（不是场景名）：这里已有解析后的 device，覆盖前面那份
            _t_cap = _time.time()
            data["capture"] = capture_status_cached(self.paths, resolved["device"])
            _lap("capture_status", _t_cap)
            # 第 3 件（观测面板）：模式/带宽/解析率/省略项/最近告警 一行
            _t_obs = _time.time()
            # observe 是最慢的一段（实测 0.8~1.3s）：5 秒内复用上次结果
            data["observe"], data["observe_stale"] = observe_for_status(
                self.paths, self.scene.name, resolved["device"])
            _lap("observe", _t_obs)
            # 这个口是"我选的"还是"config匹配出来的"——页面上要能看出来（1.18）
            data["port_source"] = "override" if self.override_com else "auto"
            # 场景配置"本应"用的口（不经过 override），页面据此提示"本次用 X（场景是 Y）"
            try:
                from ..ports import resolve_port as _resolve_scene
                _scene_cfg = dict(self.scene.cfg or {})
                _scene_cfg.pop("_override_com", None)
                _scene_resolved = _resolve_scene(_scene_cfg)
                data["scene_port"] = str(_scene_resolved.get("device") or "")
                data["scene_baud"] = int(_scene_cfg.get("baud") or 0)
            except Exception:
                data["scene_port"] = ""
                data["scene_baud"] = 0
            data["port_unresolved"] = False
            # 传输方式描述：网页侧边栏据此显示"串口 COM10 @115200"
            data["transport"] = transport_describe(
                self.effective_cfg(), resolved["device"], resolved.get("baud"))
        except BridgeError as exc:
            data["resolved"] = None
            data["resolve_error"] = exc.to_dict()
            # 1.79：解析不出来时**不许再报一个"假的口"**。
            # 以前 `port` 保留着状态文件里上一次用过的口号（例如 COM7），
            # 但 `resolved=null`、probe 又说"没连"—— 三个地方三种说法，用户没法信任何一个。
            data["port"] = ""
            data["port_unresolved"] = True
            data["port_source"] = ""
            # 候选口优先用"这个场景匹配到的"（两块同型号 CH340 时就是那两块），
            # 拿不到再退回"机器上所有串口" —— 否则页面会把 6 个蓝牙虚拟口也列出来。
            try:
                from ..ports import match_candidates
                matched = match_candidates({
                    "com": self.scene.cfg.get("com"),
                    "match": self.scene.cfg.get("match"),
                    "match_vid_pid": self.scene.cfg.get("match_vid_pid"),
                })
            except Exception:
                matched = []
            data["resolve_candidates"] = matched or [str(i) for i in (data.get("port_choices") or [])]
            data["transport"] = transport_describe(self.effective_cfg())
            # 手动选的口不见了（拔了/换了 USB 口）：页面要明说"你锁的那个不在了"，
            # 而不是笼统报"找不到设备"——否则用户会以为整个config坏了。
            if self.override_com and exc.kind in ("no_device", "ambiguous_device"):
                data["override_stale"] = True
            # 解析不出来 + 插着不止一个 → 该问人（用**一次**扫描的结果，别重复扫）
            data["needs_port_choice"] = len(data["port_choices"]) > 1
        # 1.68：**周期性探测**（3 秒最多一次）。用户问的是"别的程序占着口时页面能不能看出来"，
        # 不探测就永远"状态未知"，等于没回答。探测自带"3 秒内避让最近收发"保护（1.47）。
        owner = self._owner_for_status()
        # L1：带上"谁在写、为什么、从什么时候"（registry 记的；没有就是 None）
        try:
            from ..registry import for_cfg
            reg = for_cfg(dict(self.effective_cfg(), runtime_root=self.paths["runtime_root"]))
            device = str((owner or {}).get("device") or self.current_device().get("device") or "")
            live = reg.owner(device) if device else None
            if live:
                owner = dict(owner or {})
                owner.update({"scene": live.get("scene") or "",
                              "reason": live.get("reason") or "",
                              "since": live.get("since")})
            else:
                # 没有活写者时，把"上一次是谁写的"附在 last_writer 里（只读展示用）
                last = reg.snapshot().get(device)
                if last:
                    owner = dict(owner or {})
                    owner["last_writer"] = {"scene": last.get("scene") or "",
                                            "reason": last.get("reason") or "",
                                            "since": last.get("since")}
        except Exception as exc:
            swallow("status.py:317", exc)
        data["port_owner"] = owner
        # 前端要用的偏好（B2 开关等）：只读暴露，页面切换时不必额外请求
        try:
            from .. import uiprefs
            prefs = uiprefs.read_prefs(self.paths) or {}
            data["prefs"] = {"cmdpalette_enabled": bool(prefs.get("cmdpalette_enabled", True)),
                             "text_encoding": prefs.get("text_encoding") or "auto"}
        except Exception:
            data["prefs"] = {"cmdpalette_enabled": True}
        try:
            if not write_timing:
                return data
            import json as _json
            _marks["total_ms"] = round((_time.time() - _t_all) * 1000.0, 1)
            _path = os.path.join(str(self.paths.get("runtime_root") or "."),
                                 "state", "status-timing.json")
            _rows = []
            if os.path.isfile(_path):
                try:
                    with open(_path, encoding="utf-8") as _h:
                        _rows = _json.load(_h) or []
                except (OSError, ValueError):
                    _rows = []
            _rows.append(_marks)
            _rows = _rows[-20:]
            os.makedirs(os.path.dirname(_path), exist_ok=True)
            with open(_path, "w", encoding="utf-8", newline="\n") as _h:
                _json.dump(_rows, _h, ensure_ascii=False)
        except Exception as exc:
            swallow("status.py:345", exc)
        return data



    def _owner_for_status(self):
        """1.68：给页面用的占用状态（含从何时起、多久了、是不是有人绕过插件）。

        探测节流：3 秒内复用上次结果；`owner(probe=True)` 自身还有"避让最近收发"的保护（1.47）。
        """
        # **我们自己正握着口时不要去探测**：探测会 open 一次，和定时发送/监视模式抢口，
        # 日志里就会出现"定时期间没能保持端口：COM7 被其他程序占用"（2026-11-10 实测）。
        loop = getattr(self, "loop", None)
        if loop is not None and (getattr(loop, "running", False)
                                 or getattr(loop, "ser", None) is not None):
            return {"owner": "ours", "device": getattr(loop, "device", "") or "",
                    "detail": "本网页正持有这个口（监视模式 / 定时发送）"}
        # 注意：**不要看 _autosend_thread 是否存活** —— 那个线程一旦起来就一直活着
        # （关掉开关只是空转等待），拿它判断"正在占用"会让页面永远显示"本网页占用"。
        # 定时发送**已开启**时也绝不能探 —— 它每一拍都要开合/保持这个口，
        # 我们每 3 秒插一次 open，会让"保持端口"失败并每拍记一条错误。
        try:
            if bool((self.effective_watch() or {}).get("send_enabled")):
                return {"owner": "ours", "device": "",
                        "detail": "定时发送已开启（本网页在用这个口）"}
        except Exception as exc:
            swallow("status.py:371", exc)

        now = time.time()
        cached = getattr(self, "_owner_status_cache", None)
        if cached and now - cached[0] < 3.0:
            return cached[1]
        try:
            value = self.ports.owner(probe=False, fresh=False)
        except Exception:
            value = {"owner": "unknown", "device": "", "detail": "探测失败"}
        self._owner_status_cache = (now, value)
        return value

    def poll(self, force=False, since=None):
        """把后端攒下的数据交给网页。

        自动发送（定时发送 / 规则自动处置）的每一帧都会进 `auto_frames`，
        这里**不分 mode** 都取走——否则 light 模式下定时发送在页面上看不到回显
        （Bug 4：用户说"没看到"，不是"没发送"）。

        **1.17：带 `since` 时改为按游标读、不消费**（环形缓冲 200 条）。
        以前 `take_frames()` 是取走即清空，于是"页面在轮询"和"我在测试脚本里轮询"
        会互相抢帧——用户看不到 AI 发的命令、我这边拿到 0 帧，都是这个。
        不带 `since` 时仍走老行为（取走），保证外部脚本不受影响。

        管家在跑时改从管家取（游标式增量），网页就完全不用碰串口了。
        """
        url = self._daemon_url()
        if url:
            from . import daemon as daemon_mod
            # 第一次接上管家时用 -1：只收从现在起的新数据，不倒历史
            cursor = getattr(self, "_daemon_cursor", -1)
            cursor = -1 if cursor is None else int(cursor)
            proxied = daemon_mod.request(url, "/poll?cursor=%d" % cursor, timeout=2.0)
            if proxied and proxied.get("ok"):
                self._daemon_cursor = int(proxied.get("cursor") or cursor)
                if proxied.get("bytes"):
                    return {
                        "ok": True,
                        "frames": [],
                        "rx_text": proxied.get("rx_text") or "",
                        "rx_hex": proxied.get("rx_hex") or "",
                        "bytes": int(proxied.get("bytes") or 0),
                        "via": "daemon",
                    }
                return {"ok": True, "frames": [], "rx_text": "", "rx_hex": "",
                        "bytes": 0, "via": "daemon"}
            self._daemon_cache = (0, None)      # 管家掉线：回退到本地逻辑

        if since is not None:
            # 1.57：`since=-1` = **只从现在开始**。页面首屏用它，避免把整圈历史
            # （别的会话留下的旧帧）当成"刚发生"的东西画出来。
            if float(since) < 0:
                now_cursor = max([float(f.get("ts") or 0)
                                  for f in self.loop.read_frames(0)] or [0.0])
                return self._finish_poll({
                    "ok": True, "frames": [], "cursor": now_cursor,
                    "rx_text": "", "rx_hex": "", "bytes": 0,
                }, force)
            # 游标模式：不消费，谁轮询都不影响别人
            frames = self.loop.read_frames(since)
            # 「读一次」也走游标模式（页面统一带 since），所以这里要额外保护：
            # 手动读一帧**不能**顺手把监视模式 buffer 里的字节取走，
            # 否则另一个标签下一次 /poll 就少了这几个字节（比抢帧更难查）。
            data = b"" if force else self.loop.take()
            cursor = max([float(f.get("ts") or 0) for f in frames] or [float(since or 0)])
            result = {
                "ok": True,
                "frames": frames,
                "cursor": cursor,
                "rx_text": data.decode("utf-8", errors="replace"),
                "rx_hex": " ".join("%02X" % b for b in data),
                "bytes": len(data),
            }
            return self._finish_poll(result, force)

        frames = self.loop.take_frames()
        data = self.loop.take()
        if frames or data:
            return {
                "ok": True,
                "frames": frames,
                "rx_text": data.decode("utf-8", errors="replace"),
                "rx_hex": " ".join("%02X" % b for b in data),
                "bytes": len(data),
            }
        # 轻模式**默认完全不碰串口**。
        # 早先这里每 700ms 临时开口读一次（每次最多等 1500ms 首字节），
        # 结果网页开着的时候串口几乎一直被占着——外部程序和 AI 都打不开（Bug 5）。
        # 现在只有用户手动点「读一次」(force) 才真正开口。
        result = {"ok": True, "rx_text": "", "rx_hex": "", "bytes": 0}
        if not force:
            result["skipped"] = "轻模式不主动读串口（点「读一次」可临时读一帧）"
        return self._finish_poll(result, force)


    def _decorate_frames(self, result):
        """给每帧挂一份"处理后"文本（页面切换按钮用），不动 rx 原文。

        用户 21:50：回显区要能一键在"处理后（字段摘要）↔ 原始回包"之间切。
        所以 frames 必须同时带两份：rx = 原文，view = 处理后（processed 才有）。
        """
        try:
            from .. import pipeline
            frames = (result or {}).get("frames") or []
            for frame in frames:
                if not isinstance(frame, dict) or not frame.get("rx"):
                    continue
                body = pipeline.preview(str(frame.get("rx") or ""), self.paths,
                                        self.scene.name)
                if body:
                    frame["view"] = body
        except Exception as exc:
            swallow("status.py:484", exc)
        return result

    def _finish_poll(self, result, force):
        """手动「读一次」的收尾：真开口 drain 一帧，**只往结果里加，不取走别人的帧**。

        1.17 的尾巴：以前 force 分支排在 `take_frames()` 之后，点一下「读一次」
        就顺手把 auto_frames 取走了，另一个标签/测试脚本再也看不到那几帧。
        现在帧永远按游标读，force 只负责"额外读一次串口"。
        """
        result = self._decorate_frames(result)
        if not force:
            return result
        if getattr(self.loop, "running", False):
            # 定时/监视正握着口：再开一次只会报"被占用"（还是自己占的），说清楚更省事
            result["manual_read"] = False
            result["note"] = "端口正被定时发送/监视模式占着，读不到；先关掉定时再读。"
            return result
        try:
            resolved = self.current_device()
            with self.loop.port_lock:
                out = serial_io.drain(self.effective_cfg(), resolved["device"])
        except BridgeError as exc:
            return {"ok": False, "error": exc.to_dict()}
        if out["rx_text"]:
            self.logger.append("RX", out["rx_text"])
        result.update({
            "rx_text": out["rx_text"],
            "rx_hex": out["rx_hex"],
            "bytes": out["bytes"],
            "manual_read": True,
        })
        return result


    def alerts(self, limit):
        return self.state.read_alerts(limit)


    def clear_alerts(self):
        return {"ok": True, "cleared": self.state.clear_alerts()}


    # 默认探测表：8899 **跳过** —— 那是 DSH 自己的 Web GUI 端口。
    # 探活用的是 no-cors，只判断"有没有回应"，探到 DSH 也算通；跳过去比留着死页更糟。
    DEFAULT_PROBE_PORTS = [8898, 8900, 8901, 8902, 8903, 8904, 8905, 8906, 8907]

    def probe_ports(self):
        """失效标签自救时探测的端口表：场景/公共config里有就用它，否则用默认。"""
        raw = (self.scene.cfg.get("probe_ports")
               or (self.state.read().get("probe_ports")))
        ports = []
        for item in (raw or []):
            try:
                value = int(item)
            except (TypeError, ValueError):
                continue
            if 1 <= value <= 65535:
                ports.append(value)
        return ports or list(self.DEFAULT_PROBE_PORTS)


    def port_choices(self):
        """现在插着的串口（给"请选一个"的提示用）。

        **带 3 秒缓存**：页面每 700ms 拉一次 /status，而扫口在 Windows 上要 100~300ms
        （枚举 + 逐个查描述）。不加缓存时 /status 从 ~10ms 涨到 ~300ms，
        页面会明显发顿（用户 23:5x 报的"出来 bug 了"就是这个体感）。
        """
        now = time.time()
        cached_at, cached = getattr(self, "_choices_cache", (0.0, []))
        if now - cached_at < 3.0:
            return cached
        try:
            choices = sorted(item["device"] for item in scan_ports())
        except Exception:
            choices = []
        self._choices_cache = (now, choices)
        return choices

    def needs_port_choice(self):
        """当前没有可用串口、但机器上插着不止一个 → 该问人，而不是替用户猜。

        注意：/status 里**不调这个**（它会再解析一次，等于又扫一遍口），
        直接用那次解析的结果算，见 status() 里的 needs_port_choice 字段。
        """
        try:
            self.current_device()
            return False
        except BridgeError:
            return len(self.port_choices()) > 1
