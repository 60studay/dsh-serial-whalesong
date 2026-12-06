"""端口与运行模式（reconnect / autodetect / probe / mode / pause）

轻模式不碰串口是硬约束，所以探测必须显式（probe_port）。

这里用的是 mixin：方法体拿的还是 self，所以 self.state / self.loop /
self.ports 和拆之前完全一样，行为零变化。
"""

import os
import threading
import time

from ..channel import run_evidence
from ..config import load_scene
from ..swallow import swallow
from ..errors import BridgeError
from ..ports import guess_port, resolve_port, scan_ports
from ..rules import CHECK_SOURCES, RULE_TYPES, merge_watch, normalize_check_source

def scene_gate_seen_cfg(paths, name):
    """按场景名取config（resolved 端口用）。取不到就返回空 dict。"""
    try:
        from ..config import load_scene
        return load_scene(paths["common_config"], paths["protocol_root"], name).cfg
    except Exception:
        return {}

class PortMixin(object):

    def _apply_override(self, com, baud):
        """把手动选的串口写进内存 **和状态文件**（1.18）。

        只写 `state/<场景>.json`，**绝不写 config.json**：
        用户的原话是"这只是我这次选的，凭什么给我写进config"。
        config.json 放匹配规则（vid_pid / match_serial / match），state 放"这一次选谁"。
        """
        self.override_com = str(com or "")
        self._device_cache = None
        try:
            self.override_baud = int(baud or 0)
        except (TypeError, ValueError):
            self.override_baud = 0
        if baud:
            self.override_baud_forced = True
        self.state.update(override_com=self.override_com,
                          override_baud=self.override_baud)

    def extend_question(self, seconds=30):
        """「再等等」：把待回答问题的截止时间往后推（16:45 B1）。"""
        from .. import pending_question
        payload = pending_question.extend(self.paths["runtime_root"], seconds)
        return {"ok": bool(payload), "question": payload}

    def start_wait(self, seconds=60, note=""):
        """用户按「等待」：AI 停手（16:55）。"""
        from .. import user_wait
        return {"ok": True, "user_wait": user_wait.start(self.paths["runtime_root"],
                                                         seconds, note)}

    def stop_wait(self):
        from .. import user_wait
        return {"ok": user_wait.cancel(self.paths["runtime_root"])}

    def add_note(self, text, target="human", actor="human", need="info", options=None,
                 source="page-user"):
        """记一条传话。只落盘；页面自己轮询显示（状态轨道）。"""
        from .. import notes as notes_mod
        try:
            record = notes_mod.append(self.paths["runtime_root"], self.scene_name,
                                      text, actor=actor, target=target, need=need,
                                      options=options, source=source)
        except ValueError as exc:
            return {"ok": False, "error": {"kind": "config", "message": str(exc)}}
        # 这样 AI 每次 poll/read 都能顺手看到，不用另调一个工具；
        # notes 仍然保留（未读游标语义不变）。
        try:
            self.push_external_frame("", text, source="human", kind="note")
        except Exception as exc:  swallow("ports.py:82", exc)
        return {"ok": True, "note": record}

    def list_notes(self, since=0, target=""):
        from .. import notes as notes_mod
        rows = notes_mod.listing(self.paths["runtime_root"], self.scene_name,
                                 since=since, target=target)
        last = rows[-1]["seq"] if rows else int(since or 0)
        return {"ok": True, "notes": rows, "count": len(rows), "last_seq": last}

    # ── 场景开关（19:50：页面多选）─────────────────────────────
    def scene_gate_state(self):
        from .. import scene_gate
        from ..config import list_scenes
        scenes = list_scenes(self.paths["common_config"], self.paths["protocol_root"])
        enabled = set(scene_gate.enabled(self.paths["runtime_root"]))
        rows = [{"name": item["name"], "baud": item.get("baud") or 0,
                 "origin": item.get("origin") or "sample",
                 "enabled": item["name"] in enabled} for item in scenes]
        # 组 3（第 8 件）：两个场景指向同一个口 → 提示"通常选一个就够"
        # D3（17:10）：只统计**会参与自动匹配**的场景（示例场景 auto_match=false 不算），
        # 否则插一块板就会显示"7 个场景指向 COM7"。
        # N25：上一个场景（供"切回"）
        try:
            _st = self.state.read()
            prev_scene = str(_st.get("scene_prev") or "")
        except Exception:
            prev_scene = ""
        same_port_hint = ""
        try:
            from ..config import load_scene as _load_scene
            from ..ports import resolve_port
            seen = {}
            for item in rows:
                try:
                    scene_cfg = _load_scene(self.paths["common_config"],
                                            self.paths["protocol_root"], item["name"])
                    raw = dict(getattr(scene_cfg, "cfg", {}) or {})
                except Exception:
                    raw = {}
                if raw.get("auto_match") is False:
                    continue
                # 21:10（对面：默认仍参与、文字游戏也被算进来）——
                # 只统计**明确指向某个口**的场景：写了 match / match_location / com 之一。
                # 什么都没写的场景（如"文字游戏"）只是"没有限制"，不算抢口。
                explicit = bool(str(raw.get("match") or "").strip()
                                or str(raw.get("match_location") or "").strip()
                                or str(raw.get("com") or "").strip()
                                or str(raw.get("match_vid_pid") or "").strip())
                if not explicit:
                    continue
                try:
                    resolved = resolve_port(dict(scene_gate_seen_cfg(self.paths, item["name"])))
                    device = str(resolved.get("device") or "")
                except Exception:
                    device = ""
                if not device:
                    continue
                seen.setdefault(device, []).append((item["name"], raw))
            dup = {dev: items for dev, items in seen.items() if len(items) > 1}
            if dup:
                dev, items = sorted(dup.items())[0]
                names = [name for name, _ in items]
                by_location = all(str((cfg or {}).get("match_location") or "").strip()
                                  for _, cfg in items)
                if by_location:
                    # 都按 USB 位置匹配：插哪块用哪个场景，不是配置写错
                    same_port_hint = "%s 被「%s」按 USB 位置指向 —— 插哪块就用哪个场景。" % (
                        dev, "、".join(names))
                else:
                    same_port_hint = "%s 被配置里的「%s」同时指向（只是配置，不代表都在）" % (
                        dev, "、".join(names))
        except Exception:
            same_port_hint = ""

        return {"ok": True, "enabled": sorted(enabled),
                "order": scene_gate.order(self.paths["runtime_root"]),
                "same_port_hint": same_port_hint,
                "prev_scene": prev_scene,          # N25：上一个场景（供"切回"）
                "scenes": scene_gate.sort_scenes(self.paths["runtime_root"], rows)}

    def set_scene_gate(self, names, order=None):
        from .. import scene_gate
        kept = scene_gate.set_enabled(self.paths["runtime_root"], names or [])
        if order is not None:
            scene_gate.set_order(self.paths["runtime_root"], order)
        return {"ok": True, "enabled": kept,
                "order": scene_gate.order(self.paths["runtime_root"])}

    def read_scene_commands(self, body):
        """读一个场景的命令表（页面表格用）。"""
        from .. import commands_table
        from ..config import load_scene

        scene = load_scene(self.paths["common_config"], self.paths["protocol_root"],
                           str(body.get("scene") or ""))
        import io as _io
        import os as _os
        path = _os.path.join(scene.dir, "protocol.md")
        with _io.open(path, encoding="utf-8") as handle:
            text = handle.read()
        return {"ok": True, "scene": scene.name,
                "commands": commands_table.commands_of(text),
                "protocol": text}

    def update_scene(self, body):
        """改场景（组 2 第 7）：整表替换命令表 / 追加说明。"""
        from .. import commands_table
        from ..config import load_scene
        scene = load_scene(self.paths["common_config"], self.paths["protocol_root"],
                           str(body.get("scene") or ""))
        rows = body.get("commands")
        action = ""
        if isinstance(rows, list):
            _current, action = commands_table.update_commands(scene.dir, set_rows=rows)
        note = str(body.get("protocol_append") or "").strip()
        if note:
            import io as _io
            import os as _os
            path = _os.path.join(scene.dir, "protocol.md")
            with _io.open(path, "a", encoding="utf-8", newline="\n") as handle:
                handle.write("\n" + note + "\n")
            action = (action + "；" if action else "") + "protocol_append：追加一段说明"
        import io as _io2
        with _io2.open(os.path.join(scene.dir, "protocol.md"), encoding="utf-8") as handle:
            commands = commands_table.commands_of(handle.read())
        return {"ok": True, "scene": scene.name, "action": action, "commands": commands}
    def delete_scene(self, body):
        """删场景（组 2 第 5）。"""
        from .. import cli_misc
        class _Args(object):
            pass
        args = _Args()
        args.scene = str(body.get("scene") or "")
        args.force = bool(body.get("force"))
        return cli_misc.cmd_scene_delete(self.paths, args)
    def create_scene(self, body):
        """页面上的「+ 新建场景…」（20:30 四）。"""
        from .. import cli_misc
        class _Args(object):
            pass
        args = _Args()
        args.scene = str(body.get("name") or "").strip()
        # N26：场景名最长 30 字符（前端提示是第一道，API/CLI 也要拦）
        if len(args.scene) > 30:
            from ..errors import BridgeError
            raise BridgeError(
                "config",
                "场景名太长：最多 30 个字符（你输入了 %d 个）" % len(args.scene),
                hint=["起个短一点的名字，比如 车底盘 / 温湿度板",
                      "30 个字符是上限，界面只显示前 12 个汉字"],
            )
        args.baud = int(body.get("baud") or 0)
        args.com = str(body.get("com") or "")
        args.match = str(body.get("match") or "")
        args.match_location = str(body.get("match_location") or "")
        args.protocol = str(body.get("protocol") or "")
        args.newline = "\r\n"
        args.actor = "human"
        args.overwrite = bool(body.get("overwrite"))
        args.force_sample = False
        result = cli_misc.cmd_scene_create(self.paths, args)
        return result
    def guard_action(self, action, minutes=30):
        """值守开关（页面按钮 / 脚本都走这里）。人点的，一律按 by=human 放行。
        action: start / stop / extend（extend = 从"现在"再续 minutes 分钟）
        """
        from .. import guard
        root = self.paths["runtime_root"]
        action = str(action or "start").strip().lower()
        if action in ("stop", "end"):
            return {"ok": True, "guard": guard.stop(root, "human")}
        if action == "extend":
            return {"ok": True, "guard": guard.start(root, minutes, "human")}
        return {"ok": True, "guard": guard.start(root, minutes, "human")}
    def select_port(self, com):
        """选一个物理口（L1）：只改选择，不立刻重开。
        脚本/AI 常常是"先选口，下一次发送再用"；页面上的 [AI 自动选择] 走 `auto_port()`。
        """
        device = str(com or "").strip().upper()
        if not device:
            return {"ok": False, "error": {"kind": "config",
                                           "message": "要指定一个口号，例如 COM10"}}
        self.override_com = device
        self._device_cache = None
        try:
            self.state.update(override_com=device)
        except Exception as exc:  swallow("ports.py:281", exc)
        resp = {"ok": True, "port": device, "note": "已选 %s；下一次发送用它" % device}
        # 波特率提示（对面 2026-11-17 07:00 ③）：这个口上次用别的速率时提醒一句，
        # **不自动改** —— 也可能只是临时接了别的板子。默认给两个选项，人选。
        try:
            hint = self.baud_hint(device)
            if hint:
                resp["baud_hint"] = hint; resp["note"] = ("%s 之前用 %d，当前场景是 %d —— 用哪个？"
                                % (device, hint["last_baud"], hint["scene_baud"]))
        except Exception as exc:  swallow("ports.py:292", exc)
        return resp
    def remember_baud(self, device, baud):
        """记"这个口这次连的是什么波特率"（下次换口时用来提示）。"""
        import json
        import os
        device = str(device or "").strip().upper()
        baud = int(baud or 0)
        if not device or not baud:
            return
        path = os.path.join(self.paths.get("runtime_root") or "", "state", "port-bauds.json")
        data = {}
        try:
            with open(path, encoding="utf-8-sig") as handle:
                data = json.load(handle) or {}
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        data[device] = baud
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False)
            os.replace(tmp, path)
        except OSError:
            pass
    def baud_hint(self, device, requested_baud=0):
        """这个口"上次用的波特率"和"这次要用的"不一致时返回提示（否则 None）。"""
        import json
        import os
        from ..config import list_scenes
        device = str(device or "").strip().upper()
        scene_cfg = getattr(self.scene, "cfg", {}) or {}
        scene_baud = int(scene_cfg.get("baud") or 0) or int(getattr(self.scene, "baud", 0) or 0)
        if not device or not scene_baud:
            return None
        try:
            path = os.path.join(self.paths.get("runtime_root") or "", "state", "port-history.json")
            with open(path, encoding="utf-8-sig") as handle:
                history = json.load(handle) or {}
        except (OSError, ValueError):
            return None
        by_port = history.get("by_port") or {}
        # 优先用"这个口上次实际连过的波特率"（我们自己记的），比"上次用它的场景"更准
        # （2026-11-17：同一场景也可能换板子，场景波特率不能代表这个口）
        recorded = 0
        try:
            path2 = os.path.join(self.paths.get("runtime_root") or "", "state", "port-bauds.json")
            with open(path2, encoding="utf-8-sig") as handle:
                recorded = int((json.load(handle) or {}).get(device) or 0)
        except (OSError, ValueError):
            recorded = 0
        last_scene = str(by_port.get(device) or "").strip()
        if not last_scene and not recorded:      # 完全没历史 -> 不猜（判据 3）
            return None
        last_baud = recorded
        if not last_baud:
            try:
                for item in list_scenes(self.paths["common_config"], self.paths["protocol_root"]):
                    if item.get("name") == last_scene:
                        last_baud = int(item.get("baud") or 0)
                        break
            except Exception:
                last_baud = 0
        # 比的是"这次要用的速率"：给了 requested 就用它，否则用场景的
        # （场景波特率不能代表这个口 —— 同一场景也可能临时换板子）
        wanted = int(requested_baud or 0) or scene_baud
        if not last_baud or last_baud == wanted:
            return None
        return {"port": device, "last_baud": last_baud, "scene_baud": wanted,
                "last_scene": last_scene,
                "options": [{"label": "用 %d（上次）" % last_baud, "baud": last_baud},
                            {"label": "改成 %d（当前）" % wanted, "baud": wanted}]}
    def reconnect(self, com, baud):
        # 选的口号**现在不存在**就不记（用户 22:5x："选不出来的问题不该锁死，要问人"）。
        # 选的口号**现在不存在**就不记（用户 22:5x："选不出来的问题不该锁死，要问人"）。
        # 以前这里先写 override 再回头看能不能解析 —— 写进去就"记住"了，用户只看到
        # "串口未解析出来"，根本不知道自己被锁在哪个口上。
        if com:
            try:
                available = [item["device"] for item in scan_ports()]
            except Exception:
                available = []
            if available and com not in available:
                return {"ok": False,
                        "error": {"kind": "port_missing",
                                  "message": "现在找不到 %s。" % com,
                                  "hint": ["当前插着：%s" % "、".join(sorted(available)),
                                           "从下拉框里挑一个（或点「AI 自动选择」让程序按规则找）"]},
                        "candidates": sorted(available)}
        if com or baud:
            self._apply_override(com or self.override_com,
                                 baud or self.override_baud)
        # 真重建：watch 模式先停旧口再按新参数开
        if self.mode == "watch":
            resolved = self.current_device()
            self.loop.watch_mode = True
            self.loop.start(resolved["device"], int(self.effective_cfg().get("baud") or 115200))
        else:
            # 轻模式**不占口**，所以这里绝不能真去 open 一下做"验证"。
            # 两个理由（都是实测踩出来的）：
            #   1) 打开会撞上真正持口的那个进程（管家/定时发送线程/用户的串口助手），
            #      于是报"COM10 被其他程序占用"——但轻模式本来就不该占口，这是假警报；
            #   2) CH340 在打开瞬间会拉高 DTR/RTS，等于给板子来了一次复位。
            # 轻模式只需要确认"这个口现在存在"，扫描就够。
            resolved = self.current_device()
            self.state.update(port=resolved["device"],
                              baud=int(self.effective_cfg().get("baud") or 0))
        # 2026-11-14 用户**取消**：改串口（右侧 COM 口）不再把控制权改成人类。
        # 以前这里调 `_align_control_on_port()`，会把"这个口上最严格的控制权"套到当前场景，
        # 于是"只是换个口"就被动变成 human —— 用户说这条是描述有误时加的，属无用机制。
        # 现在：换口只管换口；控制权只有人自己点开关（或显式 /control）才变。
        resp = {"ok": True,
                "port": self.current_device()["device"],
                "baud": self.effective_cfg().get("baud"),
                # 页面上据此显示"已锁定 COMx（重启后仍在）"
                "override_com": self.override_com,
                "override_baud": self.override_baud}
        # 波特率提示（07:00 ③）：页面下拉框选了口但波特率还是场景值 -> 提示一句，
        # **不自动改**；给两个按钮让人选（也可能只是临时接了别的板子）。
        # 注意顺序：**先算提示，再记本次波特率** —— 反过来会把"上次的"覆盖成本次的，
        # 提示永远不出现（2026-11-17 实测踩到）。
        try:
            # 用**这次请求的 baud** 比；resp["baud"] 是场景生效值，跟场景永远相等，
            # 拿它比等于永远不提示（2026-11-17 实测踩到）
            hint = self.baud_hint(resp["port"], int(baud or 0))
            if hint:
                resp["baud_hint"] = hint
        except Exception as exc:  swallow("ports.py:428", exc)
        # N8：只有"人手动指定了 baud"才记进 port-bauds.json；
        # 自动解析/初始化不写，避免把错误值固化下来
        if baud:
            try:
                self.remember_baud(resp["port"], int(baud))
            except Exception as exc:  swallow("ports.py:435", exc)
        return resp
        # 波特率提示（07:00 ③）：页面下拉框选了口但波特率还是场景值 -> 提示一句，
        # **不自动改**；给两个按钮让人选（也可能只是临时接了别的板子）。
        try:
            hint = self.baud_hint(resp["port"])
            if hint:
                resp["baud_hint"] = hint
        except Exception as exc:  swallow("ports.py:444", exc)
        return resp


    def _align_control_on_port(self):
        """【已停用 · 2026-11-14 用户取消】换口不再对齐控制权。
        原来的行为：切到一个口之后，按"该口上最严格的控制权"（paused > human > ai）
        把当前场景的控制权也改过去。副作用就是用户说的"改一下右侧的 COM 口，
        托管权限自己变成人类"。
        现在没有任何地方调用它（`reconnect()` 里那行已删）。留着只为兼容可能的
        第三方调用；**不要再接回切口路径**。
        """
        return
    def auto_port(self):
        """「回到自动识别」：丢掉手动选的口，回到 config 的匹配规则（+ 猜）。
        只清 state 里的 override，**不动 config.json** —— 和 `_apply_override` 对称。
        清掉之后如果config也找不到口（拔了/换了口），**仍然算成功**：
        用户要的是"别再用我刚选的那个"，不是"必须马上找到一个"。
        所以返回 `resolved: null` + 错误详情，由页面提示下一步该点哪个按钮。
        """
        previous = self.override_com
        self._apply_override("", 0)
        resolved, error = None, None
        try:
            resolved = self.current_device()
        except BridgeError as exc:
            error = exc.to_dict()
        if resolved:
            if self.mode == "watch":
                try:
                    self.loop.start(resolved["device"],
                                    int(self.effective_cfg().get("baud") or 115200))
                except BridgeError as exc:
                    error = exc.to_dict()
            else:
                # 轻模式不占口：只记下"现在解析到哪个口"，好让页头显示出来
                self.state.update(port=resolved["device"],
                                  baud=int(self.effective_cfg().get("baud") or 0))
        result = {
            "ok": True,
            "cleared": previous,
            "port": (resolved or {}).get("device") or "",
            "source": (resolved or {}).get("source") or "",
        }
        if error:
            result["resolved"] = None
            result["resolve_error"] = error
            result["note"] = ("已回到自动识别，但按场景config暂时找不到串口。"
                              "插上设备后点「AI 自动选择」重新找一次。")
        return result


    def autodetect(self):
        """AI 自动选择：先按config解析，配不上时**真的去猜**。
        以前它只做"解析"：config写死 COM7、设备被 Windows 换成 COM10 时直接抛错，
        把正确的候选列在错误信息里却不去选。按钮叫「AI 自动选择」，
        用户期待的是"你帮我找找"——用户实测踩过（拔插 USB 换了口）。
        """
        cfg = self.scene.cfg
        reasons = {
            "match_serial": "按序列号 %r 精确匹配" % cfg.get("match_serial"),
            "match_vid_pid": "按 VID:PID %s 精确匹配" % cfg.get("match_vid_pid"),
            "match": "按描述关键字 %r 匹配" % cfg.get("match"),
            "com": "config里指定的串口号可用",
            "only_port": "当前只有一个串口设备",
            "only_usb_port": "当前只有一个真实 USB 串口（已排除蓝牙虚拟口）",
        }
        try:
            resolved = resolve_port(cfg)
        except BridgeError as exc:
            # 只有"config解析不出来"才去猜；端口被占用之类不能靠猜解决
            if exc.kind not in ("no_device", "ambiguous_device", "config"):
                raise
            resolved = guess_port(cfg)
            if resolved is None:
                raise exc
            story = {
                "match_serial": "按序列号",
                "match_vid_pid": "按 VID:PID",
                "match": "按描述关键字",
                "only_usb_port": "按「只有一块真实 USB 串口」",
            }.get(resolved["source"], "按规则")
            resolved["note"] = ("config里的串口已经不可用，%s 重新找到了它；"
                                "建议把 config.json 改成 match_vid_pid 或 match_serial，"
                                "以后换 USB 口就不用管了" % story)
        # 对面 14:30 ③：自动选择找到了口，但页面还锁着另一个口 -> 清掉锁并说明
        _prev = str(getattr(self, "override_com", "") or "")
        if _prev and _prev.strip().upper() != resolved["device"].strip().upper():
            self._apply_override("", 0)
            _old_note = str(resolved.get("note") or "")
            resolved["note"] = (_old_note + "；" if _old_note else "") + ("已改回场景口 %s（原来锁着 %s）" % (resolved["device"], _prev))
        result = {
            "ok": True,
            "port": resolved["device"],
            "description": resolved["description"],
            "vid_pid": resolved["vid_pid"],
            "reason": reasons.get(resolved["source"], resolved["source"]),
            "note": resolved["note"],
        }
        # 序列号一并回传：两块同型号板子（都是 CH340）时，这是唯一能分清的依据
        for port in scan_ports():
            if port["device"].lower() == resolved["device"].lower():
                result["serial_number"] = port.get("serial_number") or ""
                break
        return result


    def probe_port(self):
        """显式探测一次"这个口有没有被别的程序占着"。
        只有用户主动点「检测」才走这里：探测要真的 open 一次串口，
        而 CH340 打开瞬间会拉 DTR/RTS —— 对接着复位电路的板子等于一次硬复位。
        """
        # 1.78：和 /status 用**同一份解析结果、同样的新鲜度**。
        # 以前这里走 owner(probe=True) 的 15 秒缓存，而 /status 走 fresh=True，
        # 于是两个接口会给出相反结论（一个说"连着 COM7"，一个说"没连"）。
        # 1.78：**和 /status 走同一份解析**（`self.current_device()` 且带 override /
        # preferred 的同一套规则）。以前这里走 owner(probe=True) 的缓存，两边会打架。
        device, source, note = "", "", ""
        try:
            resolved = self.current_device()
            device = resolved["device"]
            source = resolved.get("source") or ""
            note = resolved.get("note") or ""
        except BridgeError as exc:
            # 解析不出来也要回答"这个口现在能不能用"，但把原因说清楚，
            # 不要再编一句"网页未连接串口"（那是旧文案，会误导）。
            device = str(self.override_com or "")
            note = exc.message
        value = self.ports.owner(probe=True, fresh=True)
        value = dict(value)
        value["port"] = device
        value["port_source"] = source
        if note and not value.get("detail"):
            value["detail"] = note
        value["status_port"] = device        # 供页面/自检对照：两边必须一致
        return dict({"ok": True}, **value)


    def set_mode(self, mode):
        if mode not in ("light", "watch"):
            raise BridgeError("config", "模式只能是 light 或 watch")
        if mode == self.mode:
            return {"ok": True, "mode": self.mode}
        # 管家在跑：监视模式交给它，网页仍然不拿口（否则两边抢口）
        daemon_url = self._daemon_url()
        if daemon_url:
            from . import daemon as daemon_mod
            result = daemon_mod.request(daemon_url, "/mode", {"mode": mode}, timeout=2.0)
            if result is None:
                self._daemon_cache = (0, None)      # 管家没了：退回本地逻辑
            elif not result.get("ok"):
                err = result.get("error") or {}
                raise BridgeError(err.get("kind") or "internal",
                                  err.get("message") or "管家拒绝切换模式",
                                  hint=err.get("hint"))
            else:
                self.mode = mode
                self.loop.stop()                    # 网页不再持口
                self.ports.hold_released_reason = "由管家持有（监视模式）"
                return {"ok": True, "mode": self.mode, "watch_running": True,
                        "via": "daemon"}
        _start_error = ""
        if mode == "watch":
            # B74：切监视前先停补采并确认它真的放开句柄，否则 watch 起不来还不报错
            try:
                from .. import polls as _polls
                _polls.stop(self.paths, wait_s=2.0)
            except Exception:
                pass
            # 切监视模式也遵守控制权：控制权不在 AI 就先不抢口
            self.mode = "watch"
            if self.ports.should_hold():
                self.ports.acquire_if_needed()
                # B74：口拿到之后必须真的把 watch loop 起起来（原来只 acquire 不 start）
                if not self.loop.running:
                    try:
                        _res = self.ports.current_device() or {}
                        _dev = str(_res.get("device") or "")
                        if not _dev:
                            _start_error = "current_device() 没给出端口"
                        else:
                            self.loop.watch_mode = True
                            self.loop.start(_dev,
                                            int(self.effective_cfg().get("baud") or 115200))
                    except Exception as _exc:
                        _start_error = "启动 watch 失败：%r" % (_exc,)
            else:
                _start_error = "控制权不在 AI，监视模式未占口"
                self.ports.hold_released_reason = "控制权不在 AI，监视模式暂不占口"
        else:
            self.loop.stop()
            self.mode = "light"
            self.ports.hold_released_reason = ""
            # B74-④：切回轻模式要自动重建补采（否则 polls.active=False、series 停更）
            try:
                from .. import polls as _polls2
                _dev2 = str((self.ports.current_device() or {}).get("device") or "")
                _polls2.boot(self.paths, self.scene.name, _dev2, self.effective_cfg())
            except Exception as _exc2:
                swallow("ports.py:b74-light", _exc2)
        result = {"ok": True, "mode": self.mode, "watch_running": self.loop.running}
        if _start_error:
            result["watch_error"] = _start_error
        # B74-②：监视模式没真正跑起来时必须留痕，不能 watch_running=false 还 alerts=[]
        if self.mode == "watch" and not self.loop.running:
            try:
                from ..state import SharedState
                SharedState(self.paths, self.scene.name).append_alert({
                    "rule": "监视模式未启动",
                    "reason": "切到监视模式但 watch loop 没跑起来：%s"
                              % (self.loop.last_error or "端口可能被其他程序占用"),
                    "blame": "watch",
                })
            except Exception:
                pass
            result["watch_error"] = self.loop.last_error or "watch loop 未运行"
        return result


    # ── 暂停（网页留着） vs 退出（网页也关）───────────────────────────────
    def pause_port(self):
        """暂停：释放串口，但网页继续可访问。想临时用串口助手时点这个。
        H17：必须连补采线程一起停，并立刻放掉保活句柄 —— 否则 12 秒内外部打不开口。
        """
        if self.loop.running:
            self.loop.stop()
        try:
            from .. import polls as _polls
            _polls.stop(self.paths, wait_s=2.0)
        except Exception:
            pass
        try:
            from .. import io as _io
            with _io._keep_lock:
                _io._keep_drop_locked()
        except Exception:
            pass
        self.paused = True
        self.ports.hold_released_reason = "已手动暂停，串口已释放"
        return {"ok": True, "paused": True, "watch_running": self.loop.running,
                "port_owner": self.ports.owner()}


    def resume_port(self):
        """从"暂停"恢复占用（只有控制权在 AI 且是 watch 模式才真的占口）。"""
        self.paused = False
        try:
            from .. import polls as _polls3
            _polls3.boot(self.paths, self.scene.name, self.current_device().get("device") or "")
        except Exception:
            pass
        self.ports.hold_released_reason = ""
        acquired = False
        if self.ports.should_hold():
            acquired = self.ports.acquire_if_needed()
        return {"ok": True, "paused": False, "acquired": acquired,
                "watch_running": self.loop.running, "port_owner": self.ports.owner()}


    def request_shutdown(self):
        self.shutdown_event.set()
        threading.Thread(target=self._shutdown_worker, name="shutdown", daemon=True).start()
    def wait_for_port(self, seconds=30.0):
        """等占用者松手，一松就接管（1.90）。
        只重试"打开"这一件事：**不杀任何进程**（占用者可能是烧录工具）。
        抢到就停、最多一个等待者、30 秒上限 —— 三条都在 waiter.wait_for_port 里。
        """
        from .. import waiter
        resolved = self.current_device()
        device = str(resolved.get("device") or "")
        if not device:
            return {"ok": False, "reason": "no_device",
                    "message": "还没解析出串口，先选一个口再等。"}
        result = waiter.wait_for_port(self.effective_cfg(), device,
                                      timeout_s=min(30.0, max(1.0, float(seconds))))
        if result.get("ok"):
            # 接管成功：把状态刷一遍，页面上的"被占用"要立刻消失
            self._port_owner_cache = {}
            return {"ok": True, "waited_ms": result.get("waited_ms", 0),
                    "attempts": result.get("attempts", 0), "device": device,
                    "note": "已接管；第一次发送会稍慢（要等设备起来）"}
        return result
