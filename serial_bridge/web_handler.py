# -*- coding: utf-8 -*-
"""网页的 HTTP 路由（从 supervisor.py 抽出来的）。

只做"把 URL 映射到 WebServer 的方法"这一件事：
解析请求体、调回调、把结果序列化成 JSON。
业务判断（控制权、端口、管家）全在 WebServer 里，这里不碰。
"""

import json
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

from .swallow import swallow
from .errors import BridgeError
from .ports import BAUD_CHOICES, scan_ports



def _tools_payload(paths, prefs_mod):
    """H10：工具面当前值 + 工具名单（core 来自 tool-profile.json，all 扫 tools/*.js）。"""
    import os as _os
    import re as _re
    import json as _json
    prefs = prefs_mod.read_prefs(paths)
    repo = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
    core, all_tools = [], []
    try:
        with open(_os.path.join(repo, "tools", "tool-profile.json"), encoding="utf-8-sig") as fh:
            core = list((_json.load(fh) or {}).get("core") or [])
        tools_dir = _os.path.join(repo, "tools")
        for name in _os.listdir(tools_dir):
            if not name.endswith(".js"):
                continue
            with open(_os.path.join(tools_dir, name), encoding="utf-8") as fh:
                body = fh.read()
            for hit in _re.finditer(r"name:\s*'(serial_[a-z_]+)'", body):
                if hit.group(1) not in all_tools:
                    all_tools.append(hit.group(1))
    except OSError:
        pass
    return {"ok": True, "core": core, "all": sorted(all_tools),
            "profile": prefs.get("tool_profile") or "full",
            "checked": prefs.get("tool_checked") or []}


def _tool_usage(paths):
    """H11：近 7 天工具使用 top10。读 state/tool-usage.jsonl（JS 埋点写的）。"""
    import json as _json
    import os as _os
    import time as _time
    root = str((paths or {}).get("runtime_root") or "")
    path = _os.path.join(root, "state", "tool-usage.jsonl")
    cutoff = (_time.time() - 7 * 86400) * 1000.0
    counts = {}
    total = 0
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = _json.loads(line)
                except ValueError:
                    continue
                if float(row.get("ts") or 0) < cutoff:
                    continue
                tool = str(row.get("tool") or "")
                if not tool:
                    continue
                counts[tool] = counts.get(tool, 0) + 1
                total += 1
    except OSError:
        pass
    top = sorted(counts.items(), key=lambda kv: -kv[1])[:10]
    return {"ok": True, "days": 7, "total": total,
            "top": [{"tool": name, "count": num} for name, num in top]}

# H31-b：/status 每次都要带“叫醒目标”候选，而 enrich_sessions 会扫会话目录（~150ms）。
# 页面 700ms 轮询一次，没必要每次都重算 —— 3 秒内复用。
_WAKE_CACHE = {"root": None, "at": 0.0, "data": {}}

class BridgeHandler(BaseHTTPRequestHandler):
    server_version = "SerialBridge/2.0"

    # ── 基础设施 ────────────────────────────────────────────────────────────
    @property
    def ctx(self):
        return self.server.context

    def log_message(self, *args):
        pass  # 静音，日志我们自己写

    def _send(self, status, body, content_type="application/json; charset=utf-8"):
        payload = body if isinstance(body, bytes) else str(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, data, status=200):
        self._send(status, json.dumps(data, ensure_ascii=False), "application/json; charset=utf-8")

    def _error(self, exc, status=400):
        data = exc.to_dict() if isinstance(exc, BridgeError) else {
            "kind": "internal", "message": str(exc)}
        self._json({"ok": False, "error": data}, status)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        try:
            return json.loads(raw)
        except ValueError:
            return {"raw": raw}

    # ── 路由 ────────────────────────────────────────────────────────────────
    def _peer_proxy(self, method, path, query):
        """E3：把 /peer/* 转给 DSH 宿主的 /api/whalesong/peer/*（页面同源，绕开 CORS）。

        只允许本机 host（127.0.0.1/localhost），避免这个代理变成开放转发器。
        """
        import json as _json
        import re as _re
        import urllib.error
        import urllib.parse
        import urllib.request
        host = (query.get("host") or [""])[0].rstrip("/")
        if not _re.match(r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$", host):
            return self._json({"ok": False, "error": "host 参数必须是本机地址"}, 400)
        params = {key: value for key, value in query.items() if key != "host"}
        url = host + "/api/whalesong" + path
        if params:
            url += "?" + urllib.parse.urlencode(params, doseq=True)
        data = None
        if method == "POST":
            length = int(self.headers.get("Content-Length") or 0)
            data = self.rfile.read(length) if length else b"{}"
        request = urllib.request.Request(url, data=data, method=method,
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=20) as resp:
                raw, status = resp.read(), resp.status
        except urllib.error.HTTPError as exc:
            raw, status = exc.read(), exc.code
        except Exception as exc:
            return self._json({"ok": False, "error": "宿主接口不可用：%s" % exc}, 502)
        try:
            payload = _json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            return self._json({"ok": False, "error": "宿主回了非 JSON"}, 502)
        return self._json(payload, status)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        try:
            if path == "/peer/board":
                import io as _io
                try:
                    limit = min(500, max(1, int((query.get("lines") or ["100"])[0] or 100)))
                except ValueError:
                    limit = 100
                board = str(self.ctx.get("board_path") or "")
                rows = []
                try:
                    with _io.open(board, "rb") as handle:
                        handle.seek(0, 2)
                        size = handle.tell()
                        handle.seek(max(0, size - 200000))
                        raw = handle.read().decode("utf-8", "replace")
                    rows = [line for line in raw.splitlines() if line.strip()][-limit:]
                except OSError:
                    pass
                return self._json({"ok": True, "path": board, "lines": rows})
            if path == "/narrow":
                # 窄屏验收辅助：/narrow?w=360&host=...&self=...&tab=peer
                import html as _html
                import urllib.parse
                try:
                    width = min(900, max(240, int((query.get("w") or ["360"])[0] or 360)))
                except ValueError:
                    width = 360
                height = min(1400, max(400, int(width * 2.9)))
                src = "/?surface=sidebar"
                for key in ("host", "self", "tab"):
                    value = (query.get(key) or [""])[0]
                    if value:
                        src += "&" + key + "=" + urllib.parse.quote(value, safe="")
                page = (
                    '<!doctype html><meta charset="utf-8"><title>narrow test</title>'
                    '<body style="margin:0;background:#333">'
                    '<div style="width:' + str(width) + 'px;height:' + str(height)
                    + 'px;overflow:hidden;border:1px solid #666">'
                    '<iframe src="' + _html.escape(src, quote=True)
                    + '" style="width:' + str(width) + 'px;height:' + str(height)
                    + 'px;border:0;background:#111"></iframe></div></body>'
                )
                return self._send(200, page, "text/html; charset=utf-8")
            if path.startswith("/peer/"):
                return self._peer_proxy("GET", path, query)
            if path in ("/", "/index.html"):
                # 1.61：**每次请求现读** index.html。以前实例启动时缓存一份，
                # 于是"用户开着的老实例"永远看不到新加的按钮（用户实测：
                # 新加的「载入历史」在他页面上根本没有）。HTML 只有十几 KB，读盘无所谓。
                html = self.ctx.get("load_page")() if self.ctx.get("load_page") else self.ctx["page"]
                # 1.81：**构建号 + 过期自检内联注入**。
                # 为什么不能交给 app.js：旧页面加载的就是旧 app.js，它根本没有
                # "检查自己过期没有"这段代码 —— 自举悖论。所以这段必须由服务端
                # 每次渲染时注进去，老页面刷新一次就能看到新构建号与升级提示。
                try:
                    import json as _json
                    import time as _time
                    stamp = self.ctx["static_stamp"]()
                    newest = max([float(v or 0) for v in stamp.values()] or [0.0])
                    build = _time.strftime("%m-%d %H:%M", _time.localtime(newest)) if newest else "dev"
                    inject = (
                        "<script>window.__WS_STAMP=%s;window.__WS_BUILD='%s';</script>"
                        "<script>(function(){var s=window.__WS_STAMP||{},b=window.__WS_BUILD;"
                        "var el=document.getElementById('buildNo');if(el){el.textContent=b;}"
                        "function newest(o){var m=0;for(var k in o){if(+o[k]>m)m=+o[k];}return m;}"
                        "function show(){if(document.getElementById('wsStale'))return;"
                        "var d=document.createElement('button');d.id='wsStale';d.type='button';"
                        "d.textContent='有新版 · 刷新';"
                        "d.style.cssText='position:fixed;right:10px;bottom:10px;z-index:9999;"
                        "border:1px solid #5b8cff;background:rgba(30,40,60,.92);color:#cfe0ff;"
                        "border-radius:999px;padding:3px 10px;font:12px system-ui;cursor:pointer;';"
                        "d.onclick=function(){location.reload();};document.body.appendChild(d);}"
                        "setInterval(function(){fetch('/status',{cache:'no-store'}).then(function(r){return r.json();})"
                        ".then(function(d){var st=d&&d.static_stamp;if(!st)return;"
                        "if(newest(st)>newest(s)+1){show();var tip=document.getElementById('buildNo');"
                        "if(tip&&!tip.dataset.stale){tip.dataset.stale='1';tip.textContent=b+' → 有新版';}}});},3000);})();</script>"
                        % (_json.dumps(stamp), build)
                    )
                    html = html.replace("</body>", inject + "</body>")
                except Exception as exc:  swallow("web_handler.py:93", exc)
                return self._send(200, html, "text/html; charset=utf-8")
            if path in ("/app.css", "/app.js", "/brand.png", "/custom.css") or (
                    path.startswith("/js/") and path.endswith(".js")) or (
                    # 1.112+：拆出来的子样式表（web/css/*.css）
                    path.startswith("/css/") and path.endswith(".css")) or (
                    path.startswith("/fonts/") and path.endswith(".woff2")):
                # R2/R2b 把样式和逻辑拆成了独立文件，必须真的能把它们发出去，
                # 否则页面一加载就是白屏（而且只在浏览器控制台报 404，很难查）。
                asset = self.ctx["asset"](path)
                if asset is None:
                    return self._json({"ok": False, "error": {
                        "kind": "not_found", "message": path}}, 404)
                body, content_type = asset
                return self._send(200, body, content_type)
            if path == "/status":
                data = self.ctx["status"]()
                # 2026-11-15：让页面看得到"下一次会叫醒谁"（页面归属优先，见 wake.pick_target）
                try:
                    import time as _time
                    from . import wake as _wake
                    _root = self.ctx["runtime_root"]()
                    now = _time.time()
                    if _WAKE_CACHE["root"] == _root and now - _WAKE_CACHE["at"] < 3.0:
                        data.update(_WAKE_CACHE["data"])
                    else:
                        fresh = {
                            "wake_target": _wake.pick_target(_root),
                            "wake_owner": _wake.page_owner(_root),
                            # 页面「叫醒目标」下拉的候选（对面 18:00 判据 1）
                            "wake_targets": _wake.enrich_sessions(
                                _root, _wake.known_sessions(_root), limit=12),
                        }
                        _WAKE_CACHE.update(root=_root, at=now, data=fresh)
                        data.update(fresh)
                except Exception as exc:  swallow("web_handler.py:120", exc)
                # 2026-11-15：把"最近一次叫醒的结果"带给页面（对面判据 2：
                # 没找到会话时页面要看得见，不能无声无息）
                try:
                    import json as _json
                    from pathlib import Path as _Path
                    wake_file = _Path(self.ctx["runtime_root"]()) / "state" / "last-wake.json"
                    if wake_file.exists():
                        data["last_wake"] = _json.loads(wake_file.read_text(encoding="utf-8"))
                except Exception as exc:  swallow("web_handler.py:130", exc)
                # 值守状态（对面 23:20：/status.guard）；页面据此显示"值守中 还剩 N 分"
                try:
                    from . import guard
                    data["guard"] = guard.view(self.ctx["runtime_root"]())
                except Exception:
                    data["guard"] = {"active": False}
                return self._json(data)
            # 外观（2.2）：背景图 / 不透明度 / 主色。运行期状态，存在 .runtime/ui-theme.json
            if path == "/theme":
                # tokens：公开的变量清单，写皮肤的人照着改（也是"接口"的一部分）
                return self._json({"ok": True, "theme": self.ctx["get_theme"](),
                                   "tokens": self.ctx["theme_tokens"]()})
            if path == "/theme/custom.css":
                # 运行期目录里的 theme/custom.css：想完全自定义的人把 CSS 放这儿
                found = self.ctx["theme_custom_css"]()
                if not found:
                    return self._json({"ok": False, "error": {
                        "kind": "not_found", "message": path}}, 404)
                return self._send(200, found, "text/css; charset=utf-8")
            # 本地图片（用户从电脑里选的）：从 .runtime/theme/ 里取，名字是审计过的
            if path.startswith("/theme/image/"):
                found = self.ctx["theme_image"](path.rsplit("/", 1)[-1])
                if not found:
                    return self._json({"ok": False, "error": {
                        "kind": "not_found", "message": path}}, 404)
                body, content_type = found
                return self._send(200, body, content_type)
            # 看客心跳：网页每 5 秒 ping 一次，关窗口时补一个 /bye。
            # /viewer 只读，**不刷新时间戳**（否则 open_web 一问就变成"有人看着"）。
            if path == "/ping":
                return self._json(self.ctx["ping"]())
            if path == "/bye":
                return self._json(self.ctx["bye"]())
            if path == "/viewer":
                return self._json(self.ctx["viewer"]())
            if path == "/poll":
                force = (query.get("force") or ["0"])[0] in ("1", "true", "yes")
                # since 存在 = 按游标读、不消费（1.17）；不传 = 老行为（取走），兼容外部脚本
                raw_since = (query.get("since") or [None])[0]
                since = None
                if raw_since not in (None, ""):
                    try:
                        since = float(raw_since)
                    except ValueError:
                        since = None
                return self._json(self.ctx["poll"](force, since))
            if path == "/scene-gate":
                return self._json(self.ctx["scene_gate_state"]())
            if path == "/notes":
                # 1.100：人机传话。GET 读、POST 写；**绝不走串口**
                try:
                    since = int(query.get("since", ["0"])[0])
                except Exception:
                    since = 0
                target = str(query.get("target", [""])[0] or "")
                return self._json(self.ctx["list_notes"](since, target))
            if path == "/tools":
                from . import uiprefs as _uiprefs
                return self._json(_tools_payload(self.ctx["paths"], _uiprefs))
            if path == "/tool-usage":
                return self._json(_tool_usage(self.ctx["paths"]))
            if path == "/history":
                # 1.80：页面关着时发生的收发，从**磁盘日志**补回来（内存环只留实时）
                from .web.history import tail_frames, scene_log_path
                lines = 50
                try:
                    lines = max(1, min(500, int(query.get("lines", ["50"])[0])))
                except Exception as exc:  swallow("web_handler.py:194", exc)
                frames = tail_frames(scene_log_path(self.ctx["paths"], self.ctx["scene_name"]), lines)
                return self._json({"ok": True, "from_log": True,
                                   "path": scene_log_path(self.ctx["paths"], self.ctx["scene_name"]),
                                   "frames": frames})
            if path == "/tap":
                # T3：旁观缓冲（polls 写的原始行）。只读文件，不打开串口、不发命令
                try:
                    since = int(query.get("since", ["0"])[0])
                except Exception:
                    since = 0
                try:
                    limit = int(query.get("limit", ["200"])[0])
                except Exception:
                    limit = 200
                from . import tapbuf
                return self._json(tapbuf.read(
                    self.ctx["runtime_root"](), self.ctx["scene_name"],
                    since_seq=since, limit=limit))
            if path == "/alerts":
                limit = int((query.get("limit") or ["20"])[0])
                return self._json({"ok": True, "alerts": self.ctx["alerts"](limit)})
            if path == "/ports":
                return self._json({"ok": True, "ports": scan_ports(),
                                   "bauds": BAUD_CHOICES})
            if path == "/rules":
                return self._json(self.ctx["get_rules"]())
            if path == "/channel":
                since = int((query.get("since") or ["0"])[0])
                limit = int((query.get("limit") or ["100"])[0])
                # S4（对面 23:55）：默认只看真消息；?all=1 才连自检消息一起给
                every = (query.get("all") or ["0"])[0] in ("1", "true", "yes")
                return self._json(self.ctx["channel_list"](since, limit,
                                                           include_tests=every))
            if path == "/favicon.ico":
                # 标签页图标也用同一只鲸鱼：用户一眼能在标签栏认出"这是鲸歌"，
                # 配合"[已失效]"前缀，失效标签更好认。
                asset = self.ctx["asset"]("/brand.png")
                if asset is None:
                    return self._send(204, b"")
                body, content_type = asset
                return self._send(200, body, content_type)
            return self._json({"ok": False, "error": {"kind": "not_found",
                                                      "message": path}}, 404)
        except BridgeError as exc:
            return self._error(exc)
        except Exception as exc:
            return self._error(exc, 500)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        try:
            if path.startswith("/peer/"):
                return self._peer_proxy("POST", path, query)
            # 图片上传走**原始字节**，必须在 `_body()` 之前处理：
            # _body() 会把 Content-Length 这么多字节当 JSON 读走，再读一次就永远等不到数据。
            if path == "/theme/image":
                name = (query.get("name") or [""])[0]
                length = int(self.headers.get("Content-Length") or 0)
                if not length:
                    raise BridgeError("config", "没有收到图片数据。")
                if length > 8 * 1024 * 1024 + 1024:
                    raise BridgeError("config", "图片太大了（上限 8 MB）。")
                raw = self.rfile.read(length)
                return self._json(self.ctx["save_theme_image"](raw, name))

            body = self._body()
            # N25 修：body 兜底 —— 有调用方把 JSON 数组当 body 发，body.get 会崩
            if isinstance(body, list):
                body = body[0] if body and isinstance(body[0], dict) else {}
            elif not isinstance(body, dict):
                body = {}

            if path == "/port/wait":
                # 1.90：等别的程序松手（30 秒上限、抢到就停、绝不杀进程）
                return self._json(self.ctx["wait_for_port"](
                    seconds=float(body.get("seconds") or 30)))

            if path == "/scene-commands":
                return self._json(self.ctx["read_scene_commands"](body))
            if path == "/scene-update":
                return self._json(self.ctx["update_scene"](body))
            if path == "/scene-delete":
                return self._json(self.ctx["delete_scene"](body))
            if path == "/scene-create":
                return self._json(self.ctx["create_scene"](body))
            if path == "/scene-switch":
                return self._json(self.ctx["switch_scene"](
                    str(body.get("scene") or ""), str(body.get("mode") or ""),
                    str(body.get("actor") or "page")))
            if path == "/scene-gate":
                return self._json(self.ctx["set_scene_gate"](body.get("enabled") or [],
                                                            body.get("order")))
            if path == "/user-wait":
                if str(body.get("action") or "start") == "stop":
                    return self._json(self.ctx["stop_wait"]())
                return self._json(self.ctx["start_wait"](
                    int(body.get("seconds") or 60), str(body.get("note") or "")))
            if path == "/question-extend":
                return self._json(self.ctx["extend_question"](
                    int(body.get("seconds") or 30)))
            if path == "/notes":
                return self._json(self.ctx["add_note"](
                    str(body.get("text") or ""),
                    str(body.get("target") or "human"),
                    str(body.get("actor") or "human"),
                    str(body.get("need") or "info"),
                    body.get("options"),
                    str(body.get("source") or "page-user")))
            if path == "/send":
                import time as _t_h
                _t_begin = _t_h.time()
                _result = self.ctx["send"](
                    str(body.get("text") or ""),
                    str(body.get("mode") or "text"),
                    str(body.get("actor") or "human"),
                    str(body.get("source") or "web"),
                    # 页面自己发的带 client=page；别的调用方（脚本/另一个智能体/curl）
                    # 不带 → 这条会在页面上留一行「外部」，看得见谁动过手
                    from_page=(str(body.get("client") or "") == "page"),
                    # 1.45：本次调用的端口/波特率覆盖（不落盘，只作用于这一条）
                    com=str(body.get("com") or ""),
                    baud=int(body.get("baud") or 0),
                    # 1.89：本次这条用什么编码（auto / utf-8 / gbk），hex 模式会被忽略
                    encoding=str(body.get("encoding") or ""),
                )
                try:
                    import json as _json_h
                    import os as _os_h
                    _root = str((self.ctx.get("paths") or {}).get("runtime_root") or "")
                    if _root:
                        _p = _os_h.path.join(_root, "state", "send-timing.json")
                        _os_h.makedirs(_os_h.path.dirname(_p), exist_ok=True)
                        _rows = []
                        if _os_h.path.isfile(_p):
                            try:
                                with open(_p, encoding="utf-8-sig") as _h:
                                    _rows = _json_h.load(_h) or []
                            except (OSError, ValueError):
                                _rows = []
                        _rows.append({"ms": round((_t_h.time() - _t_begin) * 1000.0, 1),
                                      "command": str(body.get("text") or "")})
                        with open(_p, "w", encoding="utf-8", newline="\n") as _h:
                            _h.write(_json_h.dumps(_rows[-20:], ensure_ascii=False))
                except Exception:
                    pass
                return self._json(_result)
            if path == "/frames":
                # 1.52：**页面之外**的发送者（会话进程 / CLI 直发）把帧投进来，
                # 否则用户开了窗口却什么都看不到（"我们说他干了，但什么也没给你看"）。
                return self._json(self.ctx["push_frame"](
                    str(body.get("tx") or ""),
                    str(body.get("rx") or ""),
                    str(body.get("source") or "external"),
                    str(body.get("port") or ""),          # 1.70：帧自己的口号
                    # 组 1（23:20）：被拦的帧带原因，页面才能说"被拦：位置变了"
                    error_kind=str(body.get("error_kind") or ""),
                    error_message=str(body.get("error_message") or ""),
                ))
            if path == "/control":
                # 缺字段/未知动作都用 400，但必须说清楚是哪一种
                action = str(body.get("action") or "").strip()
                if not action:
                    raise BridgeError(
                        "config",
                        "/control 需要一个 action 字段。",
                        hint=['请求体示例：{"action": "human"}',
                              "可选值：ai / pause / resume / human"],
                    )
                # actor 缺省当人类（网页按钮就是人类点的）；
                # 显式传 ai 时，会受"有人看着网页不许自授权"的规则约束
                return self._json(self.ctx["control"](action, str(body.get("actor") or "human")))
            if path == "/watch":
                return self._json(self.ctx["set_watch"](body))
            if path == "/listen":
                return self._json(self.ctx["listen"](body))
            if path == "/retention":
                return self._json(self.ctx["retention"](body))
            if path in ("/retention/usage",):
                return self._json(self.ctx["retention"]({}))
            if path == "/tools":
                # H10：工具面（core/full/custom）+ 实际工具名单
                from . import uiprefs as _uiprefs
                if self.command == "POST":
                    profile = str(body.get("profile") or "").strip().lower()
                    if profile not in ("core", "full", "custom"):
                        raise BridgeError("config", "profile 只能是 core / full / custom")
                    patch = {"tool_profile": profile}
                    if isinstance(body.get("checked"), list):
                        patch["tool_checked"] = [str(item) for item in body["checked"] if str(item).strip()]
                    return self._json({"ok": True,
                                       "prefs": _uiprefs.write_prefs(self.ctx["paths"], patch),
                                       "note": "改完要重启 DSH 会话才生效"})
                return self._json(_tools_payload(self.ctx["paths"], _uiprefs))
            if path == "/prefs":
                # 2026-11-18 08:25：页面要能改偏好（命令面板开关等）。
                # 以前页面 post('/prefs') 一直 404 —— 字符集那个开关其实没生效过。
                return self._json(self.ctx["set_prefs"](body))
            if path == "/theme":
                return self._json(self.ctx["set_theme"](body))
            if path == "/ping":
                return self._json(self.ctx["ping"]())
            if path == "/bye":
                # sendBeacon 只会发 POST，所以两个方法都要认
                return self._json(self.ctx["bye"]())
            if path == "/rules":
                return self._json(self.ctx["set_rules"](body))
            if path == "/channel":
                # AI ⇄ AI 通道：body 就是一条消息（from/type/claim/evidence/not_verified）
                return self._json(self.ctx["channel_send"](body))
            if path == "/channel/verify":
                # 一键复验：把这条消息的 evidence.cmd 重跑一遍，结果贴回通道
                return self._json(self.ctx["channel_verify"](
                    body.get("seq"), str(body.get("actor") or "human")))
            if path == "/port/pause":
                return self._json(self.ctx["pause_port"]())
            if path == "/port/probe":
                return self._json(self.ctx["probe_port"]())
            if path == "/alerts/clear":
                return self._json(self.ctx["clear_alerts"]())
            if path == "/port/resume":
                return self._json(self.ctx["resume_port"]())
            if path == "/guard":
                # action: start / stop / extend；minutes 默认 30。人点的，一律 by=human。
                return self._json(self.ctx["guard_action"](
                    str(body.get("action") or "start"),
                    int(body.get("minutes") or 5),
                    via=str(body.get("via") or ""),
                    session=str(body.get("session") or "")))
            if path == "/reconnect":
                return self._json(self.ctx["reconnect"](
                    str(body.get("com") or ""), int(body.get("baud") or 0)))
            if path == "/select-port":
                # L1：脚本/AI 也能"切口"（L4 的发送选口要靠它；以前只有 UI 能点）
                return self._json(self.ctx["select_port"](
                    str(body.get("com") or "")))
            if path == "/port/auto":
                # 「回到自动识别」：清掉页面手动选的口，回到 config 的匹配规则（1.18）
                return self._json(self.ctx["auto_port"]())
            if path == "/autodetect":
                return self._json(self.ctx["autodetect"]())
            if path == "/mode":
                return self._json(self.ctx["set_mode"](str(body.get("mode") or "light")))
            if path == "/shutdown":
                self._json({"ok": True, "shutdown": True})
                self.ctx["request_shutdown"]()
                return None
            return self._json({"ok": False, "error": {"kind": "not_found",
                                                      "message": path}}, 404)
        except BridgeError as exc:
            return self._error(exc)
        except Exception as exc:
            return self._error(exc, 500)
