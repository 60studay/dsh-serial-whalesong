"""发命令与控制权（send / control / set_watch）

控制权门禁和无回显判定都在这里，是整个插件最敏感的一段。

这里用的是 mixin：方法体拿的还是 self，所以 self.state / self.loop /
self.ports 和拆之前完全一样，行为零变化。
"""

import os
import time
import io
import json

from ..channel import run_evidence
from ..config import load_scene
from ..dangers import explain as danger_explain, matching as danger_match, severity as danger_severity
from ..swallow import swallow
from ..errors import BridgeError
from ..ports import guess_port, resolve_port, scan_ports
from ..rules import CHECK_SOURCES, RULE_TYPES, merge_watch, normalize_check_source
from ..state import STATE_AI, STATE_HUMAN, STATE_PAUSED
from .. import io as serial_io
from .util import parse_hex as _parse_hex

def _decorate_for_page(payload, server, raw_text):
    """页面响应的展示层（G2 第二步）：processed 下把 rx_text 换成压缩视图。

    对面 2026-11-17 09:40：CLI 通了、页面没通 —— 因为页面只在 web/serial.py 里组装响应，
    那条路完全没经过 pipeline。**两条路必须给同一份**：response 和 rx_text 都放视图。
    """
    try:
        from .. import pipeline
        out = pipeline.decorate_safe(payload, server.paths, server.scene.name)
        if isinstance(out, dict) and out.get("view"):
            if raw_text and not out.get("rx_text_raw"):
                out["rx_text_raw"] = raw_text
            out["response"] = out.get("response") or out["rx_text"]
            out["rx_text"] = out.get("response")
            if out.get("response_hex") == "":
                out["rx_hex"] = ""
        return out
    except Exception:
        return payload
def _brief_error(exc):
    """BridgeError -> one short phrase (<=20 chars). Spec 6: body keeps the user's words."""
    kind = str(getattr(exc, "kind", "") or "")
    table = {
        "port_busy": "端口被占用",
        "no_device": "端口不存在",
        "location_changed": "端口位置变了",
        "no_response": "设备没响应",
        "ambiguous_device": "分不清用哪个口",
        "need_port_choice": "等你选一个口",
        "control_blocked": "控制权不在 AI",
        "guard_active": "值守中不能收尾",
        "deadline_exceeded": "超时",
    }
    text = table.get(kind)
    if text:
        return text
    msg = str(getattr(exc, "message", "") or "未知原因").split("。")[0]
    return msg[:20]
def _timing(line):
    """把一条打点追加到 runtime/state/send-timing.jsonl（页面各条路径都能用）。"""
    try:
        import json
        import os
        import time
        root = os.environ.get("SERIAL_BRIDGE_LOG_DIR") or ""
        if not root:
            return
        path = os.path.join(root, ".runtime", "state", "send-timing.jsonl"); os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({"t": round(time.time(), 3), "line": line},
                                    ensure_ascii=False) + "\n")
    except Exception:
        pass
class SerialMixin(object):
    def _wait_echo(self, timeout_s, silence_s, ack_pattern=None):
        """从读线程的缓冲里凑一条回显：先等首字节，再等到静默/收到确认句。
        为什么不用 `transact()`：那个会 open/close 一次，而此刻口正被自家握着。
        这里只读缓冲（`loop.take()`），不动句柄。
        B55：给了 ack_pattern 时"匹配到确认句 + 40ms 尾巴"就返回，
             不再等永远等不到的静默（车持续上报 -> 原来固定吃满 ~1 秒）。
        """
        regex = None
        if ack_pattern:
            try:
                import re as _re_echo
                regex = _re_echo.compile(str(ack_pattern))
            except Exception:
                regex = None
        out = b""
        deadline = time.time() + timeout_s
        while time.time() < deadline and not out:
            out += self.loop.take()
            if not out:
                time.sleep(0.01)
        if not out:
            return b""
        quiet_at = time.time() + silence_s
        hit_at = 0.0
        while time.time() < quiet_at:
            chunk = self.loop.take()
            if chunk:
                out += chunk
                quiet_at = time.time() + silence_s
                if regex is not None:
                    try:
                        _text = out.decode("utf-8", "replace")
                    except Exception:
                        _text = ""
                    if any(regex.match(line.strip())
                           for line in _text.splitlines() if line.strip()):
                        if not hit_at:
                            hit_at = time.time()
                        elif time.time() - hit_at >= 0.04:
                            return out          # 确认句 + 40ms 尾巴
            else:
                time.sleep(0.01)
        return out
    def send(self, text, mode="text", actor="human", source="web", from_page=False,
             com="", baud=0, encoding=""):
        """发一条命令。
        source 表示"谁发的"：web(页面按钮) / ai(插件 serial_send 转发过来)。
        AI 发起的会在 auto_frames 里记一帧，网页回显区就能看到（Bug 8）。
        管家在跑时**交给管家发**：它已经常驻持有连接，网页就不该再去开关口
        ——否则用户在网页上点一下，AI 的速度就从 0ms 掉回 1 秒（第 4 件核心目标）。
        """
        command = str(text or "").strip()
        try:  # B66-b：事件优先（页面发送/CLI 转发都走这里）
            from .. import polls as _polls_wake
            _polls_wake.wake(self.paths, self.scene.name)
        except Exception:
            pass
        if not command:
            raise BridgeError("config", "command cannot be empty")
        _said_note = None   # B1：设备命令不再写 note（对话才写）
        def _mark_failed(reason):
            """把"发送失败"补到那条 note 上（同一条，不重复）。
            2026-11-14 22:40：括号里只放**一句短原因**。以前把整段技术细节塞进去
            （"COM7 正被本进程（pid 1234）占用（已 2.5 秒）"），用户的原话被挤没了。
            现在正文永远是用户原话，括号里最多 20 字。
            """
            if not _said_note:
                return
            try:
                from .. import notes as notes_mod
                raw = str(reason or "")
                table = (
                    ("无响应", "端口无响应"),
                    ("占用", "端口被占用"),
                    ("不存在", "端口不存在"),
                    ("位置变了", "端口位置变了"),
                    ("被拒绝", "控制权不在 AI"),
                )
                brief = next((short for word, short in table if word in raw), "")
                if not brief:
                    brief = raw.split("（")[0].split("(")[0].strip()[:20] or "未知原因"
                notes_mod.annotate(self.paths["runtime_root"], self.scene.name,
                                   _said_note.get("seq"), "（未发出：%s）" % brief)
            except Exception as exc:
                swallow("serial.py:160", exc)
        if getattr(self, "paused", False):
            raise BridgeError("paused", "串口已暂停并释放，恢复后才能发送", hint=["恢复后才能发"])
        danger_warning = ""
        rule = danger_match(self.scene.cfg, command)
        if rule is not None:
            if danger_severity(rule) == "warn":
                danger_warning = danger_explain(rule)
            else:
                # 要走这条路请用 CLI / 工具，显式 --yes / confirm: true。
                raise BridgeError(
                    "dangerous_command", danger_explain(rule),
                    hint=["the page has no \"send anyway\" step; use the CLI: send --command ... --yes",
                          "或工具 serial_send({... confirm: true})"])
        try:
            return self._send_inner(command, mode, actor, source, from_page,
                                    com, baud, encoding, danger_warning, _mark_failed)
        except Exception as exc:
            _mark_failed(getattr(exc, "message", None) or str(exc)[:80] or "未知原因")
            raise
    def _send_inner(self, command, mode, actor, source, from_page,
                    com, baud, encoding, danger_warning, _mark_failed):
        _t_in = time.time()          # B55：打点用的起点（只在这个函数内用）
        if actor == "ai":
            allowed, current = self.state.check_ai_allowed()
            if not allowed:
                # 被拒绝也要**留痕**：以前页面上一片安静，用户盯着屏幕什么都不会出现
                # （"它在动，但被权限挡住了"和"它死了"看起来一模一样）。
                self.state.append_alert({
                    "rule": "控制权拦截",
                    "blame": "AI 尝试发送「%s」被拒（控制权在 %s）"
                             % (command[:40], current.get("state")),
                })
                # 收发区也要留一行：用户盯的是那块，只有状态轨道不够（对面 1.33 判据 3）
                self.loop._push_frame(command, "", "", 0,
                                      source if source != "web" else ("web" if from_page else "external"),
                                      self._frame_port())
                raise BridgeError(
                    "control_blocked",
                    "control is with the human (%s) - AI stopped at this step and will not retry."
                    " Flip the control switch (back to AI) and continue from the next step." % current.get("state"),
                    hint=["click [to AI] (or [resume]) in the page",
                          "也可以让 AI 调 serial_control action=ai",
                          "any command from the human pulls control back to human automatically"],
                )
        else:
            # 安全规则 1：人类命令永远优先，AI 托管立即让位。
            # 1.44：这是"临时接管"（带倒计时），不是永久 —— 时长可在偏好里改。
            # B：状态写盘（含 port_state.patch）在页面上要 ~295ms，放后台线程，
            #    不挡发送；控制权仍在命令发出后立刻让位（只是落盘晚 ~300ms）。
            try:
                import threading as _th
                _th.Thread(target=self.state.note_human_command,
                           kwargs={"hold_s": self._human_hold_seconds()},
                           daemon=True).start()
            except Exception:
                self.state.note_human_command(hold_s=self._human_hold_seconds())
        _timing("before_proxy %.0fms" % ((time.time() - _t_in) * 1000.0))
        proxied = self._proxy_send_to_daemon(command, mode, actor, source)
        _timing("after_proxy %.0fms（proxied=%s）"
                % ((time.time() - _t_in) * 1000.0, proxied is not None))
        if proxied is not None:
            return proxied
        if mode == "hex":
            payload_bytes = _parse_hex(command)
            if payload_bytes is None:
                raise BridgeError("config", "bad hex format, e.g. AA 55 01 00")
        else:
            payload_bytes = command.encode("utf-8")
        # 口被**自家**握着就用它写，别再 open 一次（1.31）。
        # 以前这里只判 `mode == "watch"`，而 1.8 尾巴让"轻模式定时期间也握口"，
        # 于是定时一开，AI 工具来发命令就会走 transact → 打开被自家句柄挡住 →
        # 报"被其他程序占用（串口助手）"，其实占它的是我们自己。
        _timing("branch loop=%s ser=%s" % (bool(self.loop.running), self.loop.ser is not None))
        if self.loop.running and self.loop.ser is not None:
            # 口被**自家**握着就用它写，别再 open 一次（1.31）：1.8 尾巴让"轻模式定时期间也握口"，
            # 而这里原来只判 `mode == "watch"`，于是定时一开，AI 工具来发命令就会去 open →
            # 被自家句柄挡住 → 报"被其他程序占用（串口助手）"，其实占它的是我们自己。
            if mode == "hex":
                payload = payload_bytes          # 原始字节：不补换行
            else:
                payload = payload_bytes + serial_io.decode_newline(
                    self.effective_cfg().get("newline"), "\\r\\n")
            # **写 + 等回显整段持锁**：定时线程也在写同一个口，字节交错就是乱码，
            # 设备收到的不是一条完整命令（实测表现为"只有 TX 没有 RX"）。
            with self.loop.port_lock:
                self.loop.take()                 # 倒掉写之前就在缓冲里的旧字节
                self.loop.ser.write(payload)
                self.logger.append("TX", command, self.current_device().get("device", ""))
                try:
                    from .. import motion_guard as _motion
                    _motion.note_scene(self.paths, self.scene.cfg, self.current_device().get("device", ""), command)
                except Exception:
                    pass
                # 标记"接下来这段回显是手动触发的"，读线程据此把来源标成 manual。
                # **两处都要标**：self 是 WebServer（自己的逻辑用），loop 是读线程真正读的那个。
                self._manual_until = time.time() + 2.0; self.loop._manual_until = self._manual_until
                if source != "web" or not from_page:
                    self.loop._push_frame(command, "", "", 0,
                                          source if source != "web" else ("web" if from_page else "external"),
                                          self._frame_port())
                if self.mode == "watch":
                    return {"ok": True, "accepted": True, "mode": self.mode,
                    **({"warning": danger_warning} if danger_warning else {})}
                # 轻模式（定时占口）也要**同步拿回显**：只回 accepted 会让调用方按
                # no_response 判失败 —— 等于换个姿势失败。
                cfg = self.effective_cfg()
                _acks = (self.scene.cfg or {}).get("command_acks") or {}
                _expect = ""
                try:
                    _STOP_FALLBACK = r"^(OK|ERR|\+)"
                    if isinstance(_acks, dict) and _acks:
                        _head = str(command).split(" ")[0]
                        _expect = str(_acks.get(_head) or _acks.get(command) or "")
                    if not _expect:
                        _expect = _STOP_FALLBACK
                except Exception:
                    _expect = ""
                _timing("before_echo %.0fms" % ((time.time() - _t_in) * 1000.0))
                raw = self._wait_echo(
                    max(0.8, int(cfg.get("wait_first_byte_ms") or 1500) / 1000.0),
                    max(0.02, int(cfg.get("timeout_read_ms") or 200) / 1000.0),
                    ack_pattern=_expect)
                _timing("after_echo %.0fms" % ((time.time() - _t_in) * 1000.0))
            text = raw.decode("utf-8", errors="replace")
            if text:
                self.logger.append("RX", text)
            # ⚠️ 这条 watch 分支在 resolved 赋值**之前**就 return 了（1.94 修复）：
            # 以前这里直接写 resolved["device"] → UnboundLocalError，
            # 页面（哪怕轻模式）一旦走到这条路径就报 internal。
            # 页面这条路也要过同一个展示层（对面 2026-11-17 09:40：页面仍然没压）
            return _decorate_for_page({
                "ok": True, "accepted": True, "mode": self.mode,
                "port": str((self.current_device() or {}).get("device") or ""),
                "port_source": "override" if (com or self.override_com) else "auto",
                "rx_text": text,
                **({"warning": danger_warning} if danger_warning else {}),
                "rx_hex": " ".join("%02X" % b for b in raw),
                "bytes": len(raw), "empty": not raw}, self, text)


        # 1.45：本次调用的 com/baud 覆盖（不落盘）。
        # 转发过来的命令带着调用方的 --com；实例必须用它，而不是拿场景重新解析
        # （双 CH340 时重新解析就歧义了 —— 命令明明有口却被判"分不清"）。
        cfg = dict(self.effective_cfg())
        cfg["_scene"] = self.scene.name
        cfg["_reason"] = "manual" if (from_page or source == "web") else "tool"
        # 丙（20:5x）：轻模式把口保持几秒 —— 连发的几条只开一次口，
        # 少一次开合就少一次 DTR 脉冲/首字节残渣。监视模式不参与（它本来持口）。
        if not (self.loop.running and self.loop.ser is not None):
            cfg["keep_port_s"] = self._keep_port_seconds()
        if com:
            cfg["com"] = str(com)
            cfg["_override_com"] = str(com)
        if baud:
            cfg["baud"] = int(baud)
        try:
            if com or baud:
                from ..ports import resolve_port as _resolve
                resolved = _resolve(cfg)
            else:
                # H9-B：5 秒内复用上次解析结果（scan_ports 每次 ~300ms，连发吃不消）
                _cache = getattr(self, "_send_dev_cache", None)
                if _cache and _cache[1] == self.scene.name and (time.time() - _cache[0]) < 5.0:
                    resolved = _cache[2]
                else:
                    resolved = self.current_device()
                    self._send_dev_cache = (time.time(), self.scene.name, resolved)
        except BridgeError as exc:
            # G1：失败不进对话区 —— 状态轨道一条系统事件 + 告警区一条（AI 从工具返回看）
            self._report_send_failed(command, _brief_error(exc), notify=from_page)
            raise
        # 从这里往下是"真的动了硬件"：失败也必须在页面上留一行（1.33 判据 3）
        # Bug 11：hex 模式必须把解析出来的原始字节传下去，
        # 否则 transact 会把 "AA 55" 当成 5 个 ASCII 字符发出去。
        # 拿不到锁就**说清楚**，不要无限等：一个卡死的发送（比如串口在但对面不说话、
        # 驱动把 open 挂住）会把 port_lock 一直握着，后面每个命令都排队到天荒地老
        # —— 用户看到的是"整页发不动"，我 11-09 现场就撞上了。
        try:   # F3：手动发送前写让口标记，补采下一拍会跳过
            _pending = os.path.join(self.paths["runtime_root"], "state", "send-pending.json")
            os.makedirs(os.path.dirname(_pending), exist_ok=True)
            with io.open(_pending, "w", encoding="utf-8") as handle:
                handle.write(json.dumps({"ts": time.time()}))
        except Exception as exc:  swallow("serial.py:send-pending", exc)
        _light = not (self.loop.running and self.loop.ser is not None)
        if not _light and not self.loop.port_lock.acquire(timeout=15):
            raise BridgeError(
                "port_busy",
                "上一个命令还没结束（超过 15 秒），这条没发出去。",
                hint=["retry in a moment", "if the port was moved/unplugged, click [auto-detect] to find it again",
                      "实在卡住就点[暂停并释放串口]让它放开"],
            )
        # 1.89：页面可以按次指定编码；hex 模式完全绕过编码层（下面 raw_bytes 优先）
        if encoding:
            from ..codec import normalize_mode
            cfg = dict(cfg)
            cfg["encoding"] = normalize_mode(encoding)
        # P1：常驻监听握着口时，发命令前先让它让开，发完（finally）再放回去
        try:
            from .. import listener as _listener
            _root = self.paths["runtime_root"]
            _paused = _listener.request_pause(_root)
        except Exception:
            _listener, _root, _paused = None, "", False
        try:
            try:
                try:
                    _acks = (self.scene.cfg or {}).get("command_acks") or {}
                    _expect = ""
                    if isinstance(_acks, dict) and _acks:
                        _head = str(command).split(" ")[0]
                        _expect = str(_acks.get(_head) or _acks.get(command) or "")
                    cfg = dict(cfg)
                    # 手动命令的打点要落盘：send-tx 依赖 cfg 里的 _runtime_root
                    cfg["_runtime_root"] = str(self.paths.get("runtime_root") or "")
                    # 页面自己发的 = human/page；经 CLI/工具转发来的 = ai/cli|tool
                    if from_page:
                        cfg["_actor"] = "human"
                        cfg["_via"] = "page"
                    else:
                        cfg["_actor"] = "ai"
                        _src = str(source or "cli")
                        cfg["_via"] = "tool" if _src == "agent" else _src
                    # 收口 1：没有 command_acks 时用通用兜底（只做早停，不改〔响应〕）
                    _cfg_ack = str((self.scene.cfg or {}).get("ack_pattern") or "")
                    _has_acks = bool(_acks or (self.scene.cfg or {}).get("commands"))
                    # H9-B：陌生设备（没 ack/命令表）用 ^[^$]（首行即应答），
                    # 否则 "EXT9 v1" 这类回包不匹配 OK|ERR，read 会跑满整个窗口
                    cfg["ack_pattern"] = _expect or _cfg_ack or (
                        r"^(OK|ERR|\+)" if _has_acks else r"^[^$]")
                    cfg["_prefer_ack"] = True
                    _timing("path=fallback ack=%s" % cfg["ack_pattern"][:24])
                except Exception as exc:
                    swallow("serial.py:b55-ack", exc)
                try:
                    self.logger.append("TIMING", "transact 前 %.0fms"
                                       % ((time.time() - _t_in) * 1000.0))
                except Exception:
                    pass
                _t_tx = time.time()
                _timing("before_transact %.0fms" % ((time.time() - _t_in) * 1000.0))
                from .. import port_yield as _yield
                from .. import gate as _gate
                with _yield.guard(self.paths, wait_s=0.15):
                    with _gate.priority(0):
                        result = serial_io.transact(
                            cfg, resolved["device"], command,
                            raw_bytes=payload_bytes if mode == "hex" else None)
                _timing("ack_matched=%s" % bool(cfg.get("_ack_matched")))
                _timing("after_transact %.0fms" % ((time.time() - _t_in) * 1000.0))
                try:
                    self.logger.append("TIMING", "transact %.0fms（进入至今 %.0fms）"
                                       % ((time.time() - _t_tx) * 1000.0,
                                          (time.time() - _t_in) * 1000.0))
                except Exception:
                    pass
            finally:
                try:
                    if _paused and _listener is not None:
                        _listener.release_pause(_root)
                except Exception as exc:
                    swallow("serial.py:344", exc)
        except BridgeError as exc:
            # 失败帧：只在"真的尝试过"之后才推（换行/占用的错误也得让用户看见）
            frame = self.loop._push_frame(
                command, "", "", 0, source if source != "web" else ("web" if from_page else "external"),
                str(resolved.get("device") or ""))
            if isinstance(frame, dict):
                frame["note"] = "发送失败"
            # G1：同上 —— 只进状态轨道/告警，不进对话区
            self._report_send_failed(command, _brief_error(exc), notify=from_page)
            raise
        finally:
            if not _light:
                self.loop.port_lock.release()
        _t_post = _t_in
        _port_now = self.current_device().get("device", "")
        _rx_now = result["rx_text"]
        def _log_async():
            try:
                self.logger.append("TX", command, _port_now)
                if _rx_now:
                    self.logger.append("RX", _rx_now)
            except Exception:
                pass
        try:
            import threading as _th2
            _th2.Thread(target=_log_async, daemon=True).start()
        except Exception:
            _log_async()
        self.state.update(port=resolved["device"], baud=int(cfg.get("baud") or 0))
        _timing("after_log_state %.0fms" % ((time.time() - _t_post) * 1000.0))
        _t_post = time.time()
        # 同步发送却一个字节都没收到 → 这是故障，不是"成功但回显为空"。
        # 理由同 cli._require_reply：空的成功结果最容易被当成"命令执行了"。
        #
        # ⚠️ 但抛出之前必须先让规则知道"这次没回"：
        # `no_response` 判据靠连续计数触发（失联告警是最常用的规则类型）。
        # 如果直接抛，判定根本跑不到，这条规则就等于**完全失效**（用户实测报过）。
        if result["empty"]:
            self.loop.no_response_streak += 1
            self._maybe_check("", "manual")
            raise serial_io.describe_no_response(resolved, cfg)
        self.loop.no_response_streak = 0
        # Bug 7：手动发的回显也要跑判定，否则"设备回了 FAULT 但 alerts 是空的"
        self._maybe_check(result["rx_text"], "manual", result.get("rx_bytes"))
        _timing("after_check %.0fms" % ((time.time() - _t_post) * 1000.0))
        _t_post = time.time()
        # AI 发起的命令记一帧，网页才看得到（Bug 8）
        if source != "web" or not from_page:
            self.loop._push_frame(command, result["rx_text"], result["rx_hex"],
                                  result["bytes"],
                                  source if source != "web" else
                                  ("web" if from_page else "external"),
                                  str(resolved.get("device") or ""))
        _timing("after_push %.0fms" % ((time.time() - _t_post) * 1000.0))
        _t_post = time.time()
        _out = _decorate_for_page({
            "ok": True,
            "accepted": True,
            "mode": self.mode,
            "port": resolved["device"],
            "port_source": "override" if (com or self.override_com) else "auto",
            "rx_text": result["rx_text"],
            **({"warning": danger_warning} if danger_warning else {}),
            "rx_hex": result["rx_hex"],
            "bytes": result["bytes"],
            "elapsed_ms": result["elapsed_ms"],
            "note": resolved["note"],
        }, self, result["rx_text"])
        _timing("after_decorate %.0fms" % ((time.time() - _t_post) * 1000.0))
        return _out


    def _maybe_check(self, text, source, raw_bytes=None):
        """判定入口。**开关判断不在这里**——交给 RuleChecker 统一做。
        以前这里也抄了一份"读状态文件的 check_enabled/check_source"，
        结果和 RuleChecker 的分支不完全一样：config里写 check_source="both" 时，
        这里按状态文件的空值判成 watch_only，手动命令永远不判定。
        两份开关逻辑必然走偏，只留一份。
        """
        try:
            self.loop._run_checks(text, source, raw_bytes)
        except Exception as exc:
            swallow("serial.py:418", exc)


    def push_external_frame(self, tx, rx, source="external", port="",
                            error_kind="", error_message="", kind="serial"):
        """把"页面之外发出的命令"补进帧流（1.52）。
        调用方是会话进程 / CLI 直发：它们自己进程里没有这个 ring，
        但用户开着的页面应该看得见 —— 这是"人和 AI 共用一根线"的最低要求。
        """
        try:
            frame = self.loop._push_frame(str(tx or ""), str(rx or ""), "", 0,
                                          str(source or "external"),
                                          str(port or ""), str(kind or "serial"))
            if isinstance(frame, dict):
                frame["rx_pending"] = False
                if error_kind:
                    # 组 1（23:20）：被拦的帧要有原因，前端才能显示"被拦：xx"而不是"没回话"
                    frame["error"] = {"kind": str(error_kind),
                                      "message": str(error_message or "")}
            return {"ok": True, "pushed": True}
        except Exception as exc:
            return {"ok": False, "error": {"kind": "internal", "message": str(exc)}}
    def _frame_port(self):
        """给帧用的口号（1.88）。
        页面自己发的帧也要带真实口号，否则前端只能回落"当前场景的口"，
        一旦场景解析变了，历史里显示的就是假的。
        解析失败返回空串 —— 宁可空，也不猜。
        """
        try:
            return str(self.current_device().get("device") or "")
        except Exception:
            return ""
    def _human_hold_seconds(self):
        try:
            from ..uiprefs import read_prefs
            return float(read_prefs(self.paths).get("human_hold_seconds") or 3)
        except Exception:
            return 3.0
    def _keep_port_seconds(self):
        """丙（20:5x）：页面轻模式把口保持多久 —— 跟 CLI 的 keep_ms 同一个偏好。
        为什么要这一步：轻模式原来每条命令 open/close 一次，连发 5 条就开关 5 次，
        CH340 每次开都拉 DTR/RTS，板子可能被反复复位。保持 3 秒可以让连发的
        几条只开一次口；到点由 io 里的看门狗放掉（`keep_port_s`）。
        监视模式自己持口，不参与这条。
        """
        try:
            from ..uiprefs import read_prefs
            ms = int(read_prefs(self.paths).get("session_keep_ms") or 0)
            return float(ms) / 1000.0 if ms > 0 else 3.0
        except Exception:
            return 3.0
    def control(self, action, actor="human"):
        # 按"动作 + 源状态"校验：resume 的目标也是 ai，不能只看目标状态
        mapping = {
            "ai": (STATE_AI, "交给AI", {STATE_HUMAN, STATE_PAUSED}),
            "pause": (STATE_PAUSED, "暂停AI", {STATE_AI}),
            "resume": (STATE_AI, "继续AI", {STATE_PAUSED}),
            "human": (STATE_HUMAN, "人类接管", {STATE_AI, STATE_PAUSED}),
            # 1.44：页面上"人还在打字"时续期用；不是状态迁移，只重置倒计时
            "renew": (STATE_HUMAN, "续期", {STATE_HUMAN}),
        }
        if action not in mapping:
            raise BridgeError("config", "unknown control action: %r" % action)
        target, label, sources = mapping[action]
        # AI 不能在人看着网页时自己把控制权抢回去
        # "自授权"= 调用方是 AI 且当前没人在看网页；这一步必须留痕（见 cli.cmd_control）
        actor_id = str(actor or "human").lower()
        self_granted = bool(
            target == STATE_AI and actor_id == "ai" and not self.state.presence_alive()
        )
        if target == STATE_AI:
            self.state.assert_self_grant_allowed(actor)
        # 状态文件里的 changed_by 要记"谁真正点的"，不能一律写 web：
        # 否则 AI 自己接管和人类点按钮在审计里长得一模一样。
        changed_by = "ai" if actor_id == "ai" else "web"
        audit = " ".join([
            "⚠ 你现在是以 AI 身份自授权：当前无人在看网页，控制权由 AI 自己取得，"
            "已记入状态文件 changed_by=ai（可审计）。" if self_granted else ""
        ]).strip()
        current_state = self.state.read().get("state")
        # 1.44-b（用户 20:1x）：倒计时期间点「人类接管」**必须升级成永久**。
        # 以前这里幂等直接返回"已经是人类接管"，于是人想"钉住"却钉不住。
        if action == "human" and not self_granted:
            current = self.state.force_state(
                STATE_HUMAN, "human-explicit",
                "人类点击了[人类接管]（不自动恢复）", permanent=True)
            return {
                "ok": True, "control": STATE_HUMAN, "state": current,
                "port_action": "unchanged", "watch_running": self.loop.running,
                "self_granted": False,
                "note": "已切换为「人类接管」：不会自动恢复",
            }
        # 幂等：已经是目标状态就当作成功，不要报 400。
        # （早期版本把 human->human 当成非法迁移，导致"已经在人类手中"时
        #  再点[人类接管]会报错，同一个按钮有时好有时坏，非常迷惑。）
        if current_state == target:
            return {
                "ok": True,
                "control": current_state,
                "state": self.state.read(),
                "port_action": "unchanged",
                "watch_running": self.loop.running,
                "self_granted": self_granted,
                "note": " ".join(["已经是%s，无需切换" % label, audit]).strip(),
            }
        if current_state not in sources:
            raise BridgeError(
                "control_blocked",
                "当前是 %s，不能执行[%s]。" % (current_state, label),
                hint=["human can only grant [to AI]; ai can only [pause] / [take over];"
                      "paused 可以[交给AI]/[继续AI]/[人类接管]"],
            )
        try:
            if action == "renew":
                current = self.state.renew_human_command(
                    hold_s=self._human_hold_seconds())
            elif action == "human":
                # 点按钮 = **永久**接管（判据 4）；发命令才是 10 秒临时接管
                current = self.state.force_state(
                    STATE_HUMAN, "human-explicit",
                    "人类点击了[人类接管]（不自动恢复）", permanent=True)
            elif action == "ai":
                current = self.state.force_state(STATE_AI, changed_by, label)
            else:
                current = self.state.set_state(target, changed_by, label)
        except ValueError as exc:
            raise BridgeError("control_blocked", "state transition rejected (%s)." % exc)
        # 控制权一变，串口占用跟着变。走统一的收敛点，
        # 和看门狗、CLI、serial_control 工具用的是同一段逻辑。
        forced = self.ports.reconcile("web-control") or {}
        port_action = forced.get("action", "unchanged")
        result = {
            "ok": True,
            "control": current.get("state"),
            "state": current,
            "port_action": port_action,
            "watch_running": self.loop.running,
            "self_granted": self_granted,
        }
        if audit:
            result["note"] = audit
        return result


    def _report_send_failed(self, command, brief, notify=False):
        """G1：发送失败 -> 状态轨道 + 告警；绝不写 notes（对话区只放人/AI 的话）。"""
        msg = "命令未发出：%s（%s）" % (command, brief)
        try:
            self.loop._push_frame(msg, "", "", 0, source="system", kind="system")
        except Exception as exc:  swallow("serial.py:report-frame", exc)
        try:
            self.state.append_alert({"rule": "send-failed", "message": msg,
                                     "reason": msg, "notify": bool(notify)})
        except Exception as exc:  swallow("serial.py:report-alert", exc)
    def set_watch(self, body):
        current = self.state.read()
        merged = dict(current.get("watch") or {})
        was_enabled = bool(merged.get("send_enabled"))
        allowed_keys = {
            "send_enabled", "check_enabled", "check_source", "command",
            "interval_ms", "timeout_ms", "command_mode",
        }
        for key, value in (body or {}).items():
            if key not in allowed_keys:
                continue
            # 没传 / 空值 = "这次不改这一项"。直接写成空串会出事：
            # check_source="" 会被 RuleChecker 回落成 watch_only，
            # 于是判定被静默关掉，界面上还看不出来（真实踩过）。
            if value in (None, "", [], {}):
                continue
            if key == "check_source":
                normalized = normalize_check_source(value)
                if normalized not in CHECK_SOURCES:
                    raise BridgeError(
                        "config", "check_source 只能是 watch_only / manual_only / both",
                        hint=["watch_only=judge timed polls only; manual_only=judge manual commands only; both=judge both",
                              "（历史写法 all 等同于 both）"])
                merged[key] = normalized
                continue
            merged[key] = value
        self.state.update(watch=merged)
        # 关 → 开 = 新一轮：统计从头算。
        # 以前 sent_count 跨启停累计不清零，"已发 37 次"里混着上一轮的次数，
        # 用户根本没法用它判断这一轮到底发了多少（1.8 的尾巴）。
        # 只在"真的从关到开"时清；开着的状态下改间隔/命令不清。
        if merged.get("send_enabled") and not was_enabled:
            stats = self.autosend_stats
            stats["sent"] = 0
            stats["skipped"] = 0
            stats["avg_gap_ms"] = 0
            stats["errors"] = 0
            stats["last_error"] = ""
            stats["last_tx"] = 0.0
        return {"ok": True, "watch": merged}
