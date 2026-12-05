# -*- coding: utf-8 -*-
"""会话持有者（1.38）：把串口"开着"跨多次工具调用复用。

为什么需要：工具每次调用都是一个独立的 CLI 进程，"发一条 → 关掉"。
那个智能体要干的事（`AT+PAIR=…,20` 二十秒配对窗口、`AT+INIT`→`AT+INQ`→`AT+PAIR` 连发）
都要求"口一直开着"。没有会话就得每条命令重新 open，DTR/RTS 还会复位板子。

它是什么：**一个只服务一个口的小 HTTP 进程**，持着串口，收到 POST /send 就写+读。
CLI 的 `send --hold` 会懒启动它；`close --com` 或 60 秒空闲让它退出。

三条硬约束：
  1. **不许绕过控制权**：CLI 在把命令交给会话之前，已经做过 AI 门禁检查
     （human / paused 一律拒），会话本身不重复判断、也不放宽。
  2. **不许把口占死**：任何请求都会续命，但 60 秒没人用就自己退出并删掉状态文件。
  3. **不许静默死**：进程退出（含被 kill）前尽量删状态文件；CLI 发现连不上就
     视为"会话已失效"，重新起一个，不让调用方看到"口被占着"这种假象。
"""

import argparse
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import io as serial_io
from .swallow import swallow
from .errors import BridgeError
from .log import Logger
from .cli_base import _paths as _resolve_paths



def _paths_for_push():
    """给跨进程投帧用的 paths（会话进程启动时已经解析过一次，直接用）。"""
    try:
        return _resolve_paths()
    except Exception:
        return {"runtime_root": os.path.join(os.getcwd(), "logs", ".runtime")}


def _post_frame_async(com, tx, rx):
    """投帧不阻塞：后台线程里做，失败也不影响收发（页面没开时不再拖 2 秒）。"""
    import threading
    try:
        threading.Thread(target=_post_frame, args=(com, tx, rx),
                         name="post-frame", daemon=True).start()
    except Exception as exc:
        swallow("session.py:post-frame-async", exc)


def _post_frame(com, tx, rx):
    """把这一条投进同场景网页的帧流（1.52）。网页没开就算了，不许影响收发。"""
    # 会话自己的状态文件只有 url/pid，没有"场景网页"的地址；
    # 所以由 CLI 在拉起会话时把网页地址塞进环境变量 WB_FRAME_URL（没有就不投）。
    url = os.environ.get("WB_FRAME_URL") or ""
    if not url:
        # 1.55：没有显式地址时用"最近活跃的页面"兜底（用户开着哪个就投给哪个）
        try:
            from . import push as _push
            _push.push_frame(_paths_for_push(), "", tx, rx, "session", com)
        except Exception as exc:  swallow("session.py:52", exc)
        return
    try:
        import urllib.request
        payload = json.dumps({"tx": tx, "rx": rx, "source": "session", "port": com},
                             ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(url.rstrip("/") + "/frames", data=payload,
                                         headers={"Content-Type": "application/json; charset=utf-8"})
        urllib.request.urlopen(request, timeout=2).close()
    except Exception as exc:  swallow("session.py:62", exc)


def _safe(device):
    return "".join(ch if ch.isalnum() else "-" for ch in str(device or ""))


def state_path(paths, com):
    return os.path.join(paths["runtime_root"], "state", "session-%s.json" % _safe(com))


def read_session(paths, com):
    """读会话状态；连不上/已死就当作没有（并顺手清理）。"""
    path = state_path(paths, com)
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def clear_session(paths, com):
    path = state_path(paths, com)
    try:
        os.unlink(path)
    except OSError:
        pass


class Session(object):
    def __init__(self, paths, com, baud, idle_s=60.0, port=0):
        self.paths = paths
        self.com = str(com or "").strip()
        self.baud = int(baud or 115200)
        self.idle_s = float(idle_s or 60.0)
        self.port = int(port or 0)
        self.logger = Logger(paths["log_root"], "会话")
        self.ser = None
        self.lock = threading.Lock()
        # 20:45 C 第 3 步（让位）：只护住"写字节"这一小段。
        # 别人要口时我们**把当前这条写完就放**（正常 <50ms），不在读回显上拖人。
        self._write_lock = threading.Lock()
        self._releasing = threading.Event()
        self.last_use = time.time()
        self.seq = 0
        self.stop_event = threading.Event()
        self.httpd = None

    # ── 端口 ────────────────────────────────────────────────────────────
    def open(self):
        cfg = {"baud": self.baud, "newline": "\r\n",
               "timeout_read_ms": 300, "wait_first_byte_ms": 1200}
        self.ser = serial_io.open_port(cfg, self.com, self.baud)
        self.logger.append("SESSION", "打开端口 %s @ %d（保持会话）" % (self.com, self.baud))

    def close(self):
        if self.ser is not None:
            try:
                self.ser.close()
            except Exception as exc:  swallow("session.py:122", exc)
            self.ser = None
        clear_session(self.paths, self.com)
        self.logger.append("SESSION", "释放端口 %s（会话结束）" % self.com)

    def release(self):
        """20:45 C 第 3 步：**别人要口就立刻放手**（例外：写完当前这条再放）。

        顺序是刻意的：
          1. 先立 `_releasing` 标记 —— 正在读回显的那条 send 会尽快收场
             （字节其实早就发出去了，只是不再等满 1.2 秒的回显窗口）
          2. 抢 `_write_lock` —— 如果这条命令正在写字节，等它写完（正常 <50ms），
             半条命令发出去比"等一下"更糟
          3. `close()` 关句柄并删除状态文件 —— 请求方看到状态文件没了就立刻重试打开，
             所以这里的删除**必须**发生在 close 之后
          4. 关 HTTP：本会话使命结束
        """
        if self._releasing.is_set():
            return
        self._releasing.set()
        self.logger.append("SESSION", "有人要口，让位（写完当前这条就放）%s" % self.com)
        with self._write_lock:
            pass
        self.close()
        self.stop_event.set()
        try:
            self.httpd.shutdown()
        except Exception as exc:  swallow("session.py:150", exc)

    # ── 收发 ────────────────────────────────────────────────────────────
    def send(self, text, wait=True, ack_pattern=None, first_ms=0, gap_ms=0):
        command = str(text or "")
        with self.lock:
            self.last_use = time.time()
            self.seq += 1
            n = self.seq
            if self.ser is None:
                raise BridgeError("port_busy", "session released; start a new hold call.")
            _t_tx = time.time()
            try:
                # B48：写之前先把"上一条命令残留/流式上报"的旧字节排干再清缓冲，
                # 否则旧字节会被当成本次回包（A 拿到 OK IDLE 就是这么来的）
                try:
                    drain_deadline = time.time() + 0.12
                    while time.time() < drain_deadline:
                        if not self.ser.read(256):
                            break
                    self.ser.reset_input_buffer()
                except Exception as exc:
                    swallow("session.py:b48-drain", exc)
                # 让位例外：write 已经开始就把这一条写完再放手（半条命令更糟）
                with self._write_lock:
                    self.ser.write((command + "\r\n").encode("utf-8"))
            except Exception as exc:
                # 拔线/驱动掉：会话必须自己收场（判据 6）
                self.logger.append("SESSION", "写入失败，会话关闭：%s" % exc)
                self.stop_event.set()
                raise BridgeError("port_busy", "session write failed (the device may be unplugged): %s" % exc)
            self.logger.append("TX", command, self.com)
            if not wait:
                return {"ok": True, "submitted": True, "seq": n}
            raw = b""
            _first = (float(first_ms) if first_ms else 1200.0) / 1000.0
            _gap = (float(gap_ms) if gap_ms else 600.0) / 1000.0
            deadline = time.time() + _first
            # ⚠️ 总预算必须有：示例设备这类**主动上报**的设备 10Hz 刷 `$P/$M/$S`，
            # "等线路安静"永远等不到 —— 静默窗口每来一字节就续命，这条 send 就永不返回
            # （实测：CLI 卡 8 秒后被 watchdog 杀掉，连接被重置）。
            total = deadline + _gap
            while time.time() < deadline and not raw:
                if self._releasing.is_set():
                    break
                self.last_use = time.time()     # 正在发/收，别让空闲看门狗把它当闲着
                try:
                    chunk = self.ser.read(256)
                except Exception:
                    if self._releasing.is_set():
                        break
                    raise
                if chunk:
                    raw += chunk
                else:
                    time.sleep(0.01)
            # B48/B53：有确认句就"读到匹配或到预算"，不等静默（流式设备永远不静默）
            if raw and ack_pattern:
                try:
                    import re as _re
                    regex = _re.compile(str(ack_pattern))

                    def _matched(buffer):
                        text_now = buffer.decode("utf-8", "replace")
                        return any(regex.match(line.strip())
                                   for line in text_now.splitlines() if line.strip())

                    while not _matched(raw) and time.time() < total:
                        if self._releasing.is_set():
                            break
                        self.last_use = time.time()
                        try:
                            chunk = self.ser.read(256)
                        except Exception:
                            break
                        if chunk:
                            raw += chunk
                        else:
                            time.sleep(0.01)
                    if _matched(raw):
                        try:
                            self.logger.append(
                                "SESSION", "ack_early at %dms（pattern=%s）"
                                % ((time.time() - _t_tx) * 1000.0, str(ack_pattern)[:20]))
                        except Exception:
                            pass
                        tail = time.time() + 0.12
                        while time.time() < tail:
                            try:
                                more = self.ser.read(256)
                            except Exception:
                                break
                            if not more:
                                break
                            raw += more
                        text_out = raw.decode("utf-8", "replace")
                        try:
                            from . import capture as capture_mod
                            capture_mod.set_root(self.paths.get("runtime_root"))
                            capture_mod.record(None, self.com, raw)
                        except Exception as exc:
                            swallow("session.py:b48-capture", exc)
                        _post_frame_async(self.com, command, text_out)
                        self.last_use = time.time()
                        return {
                            "ok": True, "seq": n,
                            "rx_text": text_out,
                            "rx_hex": " ".join("%02X" % b for b in raw),
                            "bytes": len(raw),
                            "yielded": self._releasing.is_set(),
                            "early": "ack",
                        }
                except Exception as exc:
                    swallow("session.py:b48-ack", exc)
            if raw:
                quiet = time.time() + 0.25
                while time.time() < quiet and time.time() < total:
                    if self._releasing.is_set():
                        break
                    self.last_use = time.time()
                    try:
                        chunk = self.ser.read(256)
                    except Exception:
                        if self._releasing.is_set():
                            break
                        raise
                    if chunk:
                        raw += chunk
                        quiet = time.time() + 0.25
                    else:
                        time.sleep(0.01)
            text_out = raw.decode("utf-8", errors="replace")
            # 任务 1：会话进程才是真正持口收发的那一层，落盘钩子必须在这里
            # （2026-11-16 实测：CLI send 走的就是这条，io.transact 根本没被调用）
            if raw:
                try:
                    from . import capture as capture_mod
                    capture_mod.set_root(self.paths.get("runtime_root"))
                    capture_mod.record(None, self.com, raw)
                except Exception as exc:  swallow("session.py:219", exc)
            if text_out:
                self.logger.append("RX", text_out)
            # 任务 9 接线（对面 05:00：先接这个，纯旁路、失败绝不影响收发）
            try:
                from . import trend as trend_mod
                if trend_mod.enabled(self.paths):
                    numbers = trend_mod.extract_numbers(text_out)
                    if numbers:
                        trend_mod.push_columns(self.com, time.time() * 1000.0, numbers,
                                               capacity=5000)
                        # 06:20/07:00：短命会话也要留痕 —— 连"当前未闭合的桶"一起写，
                        # 否则发一条命令就退出的场景永远等不到桶闭合（趋势查不到）
                        for index in range(len(numbers)):
                            trend_mod.flush_buckets(
                                self.paths, trend_mod.channel_for(self.com, index),
                                bucket_ms=1000, include_open=True)
            except Exception as exc:
                try:
                    self.logger.append("TREND", "push 失败：%s" % exc)
                except Exception as exc:  swallow("session.py:240", exc)
            _post_frame_async(self.com, command, text_out)
            self.last_use = time.time()
            return {
                "ok": True,
                "seq": n,
                "no_new_response": not raw,
                "rx_text": text_out,
                "rx_hex": " ".join("%02X" % b for b in raw),
                "bytes": len(raw),
                # 这一条是"写到一半被要求让位"的：字节已发完，回显只收了这部分
                "yielded": self._releasing.is_set(),
            }

    # ── HTTP ────────────────────────────────────────────────────────────
    def serve(self):
        self.open()
        handler = self._make_handler()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), handler)
        url = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        payload = {"url": url, "port": self.httpd.server_address[1],
                   "pid": os.getpid(), "com": self.com, "baud": self.baud,
                   "started": time.time(), "idle_s": self.idle_s}
        path = state_path(self.paths, self.com)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        threading.Thread(target=self._watchdog, name="session-idle", daemon=True).start()
        try:
            # poll_interval 0.2 -> 0.05：`shutdown()` 要等 serve_forever 转一圈才退出，
            # 那 200ms 会算在"放口"的账上（keep=3000 实测 3.25 秒，卡在 3 秒线上）。
            self.httpd.serve_forever(poll_interval=0.05)
        finally:
            self.close()

    def _watchdog(self):
        while not self.stop_event.is_set():
            # 10:45 判据 2：轮询从 0.5 秒收紧到 0.1 秒。
            # 原来 keep=3000 时要拖到 3.68 秒才放开（"3 秒内放口"这条就破了），
            # 现在空闲到点后很快就能放，代价只是一个每 0.1 秒醒一次的守护线程。
            time.sleep(0.1)
            if time.time() - self.last_use > self.idle_s:
                self.logger.append("SESSION", "空闲 %.0f 秒，自动释放 %s" % (self.idle_s, self.com))
                self.stop_event.set()
                try:
                    self.httpd.shutdown()
                except Exception as exc:  swallow("session.py:286", exc)
                return

    def _make_handler(self):
        session = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):     # 不刷屏
                pass

            def _json(self, code, data):
                body = json.dumps(data, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path.startswith("/ping"):
                    self._json(200, {"ok": True, "seq": session.seq, "com": session.com})
                elif self.path.startswith("/trend"):
                    # 任务 9 接线（对面 2026-11-17 05:40 选 a：会话内查询热数据）
                    try:
                        from urllib.parse import urlparse, parse_qs
                        from . import trend as trend_mod
                        query = parse_qs(urlparse(self.path).query)
                        channel = (query.get("channel") or [""])[0] or \
                            trend_mod.channel_for(session.com, 0)
                        if channel and "#" not in channel:      # 只给口号 -> 默认第 0 列
                            channel = trend_mod.channel_for(channel, 0)
                        bucket_ms = int((query.get("bucket_ms") or ["60000"])[0])
                        agg = (query.get("agg") or ["mean"])[0]
                        limit = int((query.get("limit") or ["0"])[0])
                        since_ms = int((query.get("since_ms") or ["0"])[0])
                        snap = trend_mod.snapshot(channel)
                        # 06:20：把已闭合的桶落盘，跨进程也能查到
                        trend_mod.flush_buckets(self.paths, channel, bucket_ms, agg)
                        merged = trend_mod.query(self.paths, channel, bucket_ms, agg,
                                                 limit, since_ms)
                        self._json(200, {"ok": True, "kind": "trend", "channel": channel,
                                         "buffer_since_ms": snap["since_ms"],
                                         "snapshot_since_ms": merged["snapshot_since_ms"],
                                         "source": merged["source"],
                                         "available": snap["available"] or bool(merged["buckets"]),
                                         "buckets": merged["buckets"]})
                    except Exception as exc:
                        self._json(500, {"ok": False, "error": {"kind": "internal",
                                                                "message": str(exc)[:120]}})
                else:
                    self._json(404, {"ok": False})

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    body = json.loads(raw.decode("utf-8") or "{}")
                except ValueError:
                    self._json(400, {"ok": False, "error": {"kind": "config", "message": "bad json"}})
                    return
                if self.path.startswith("/close"):
                    self._json(200, {"ok": True, "closed": True})
                    threading.Thread(target=self._stop, daemon=True).start()
                    return
                if self.path.startswith("/release"):
                    # 让别人要口时能一步到位：先回话，再在后台真正放手
                    self._json(200, {"ok": True, "released": True, "com": session.com})
                    threading.Thread(target=session.release, daemon=True).start()
                    return
                if self.path.startswith("/send"):
                    import time as _th
                    _t_h = _th.time()
                    try:
                        from . import polls as _polls_wake
                        _polls_wake.wake(session.paths, "")
                    except Exception:
                        pass
                    try:
                        result = session.send(body.get("text") or "", body.get("wait", True),
                                          body.get("ack_pattern"),
                                          body.get("first_ms") or 0, body.get("gap_ms") or 0)
                        try:  # B66-b A-2：send-tx 打点（session 路径）
                            from . import send_tx as _send_tx
                            _send_tx.write(session.paths, via="session",
                                           total_ms=(_th.time() - _t_h) * 1000.0)
                        except Exception:
                            pass
                    except BridgeError as exc:
                        try:
                            from . import send_tx as _send_tx2
                            _send_tx2.write(session.paths, via="session",
                                            total_ms=(_th.time() - _t_h) * 1000.0)
                        except Exception:
                            pass
                        self._json(400, {"ok": False, "error": exc.to_dict()})
                        return
                    self._json(200, result)
                    return
                self._json(404, {"ok": False})

            def _stop(self):
                time.sleep(0.05)
                session.stop_event.set()
                try:
                    session.httpd.shutdown()
                except Exception as exc:  swallow("session.py:373", exc)

        return Handler


def main(argv=None):
    parser = argparse.ArgumentParser(description="鲸歌串口会话（内部用）")
    parser.add_argument("--com", required=True)
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--idle", type=float, default=60.0)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--entry", default="bridge.py", help="仅用于路径解析")
    args = parser.parse_args(argv)

    paths = _resolve_paths()
    session = Session(paths, args.com, args.baud, args.idle, args.port)
    try:
        session.serve()
    except KeyboardInterrupt:
        pass
    except BridgeError as exc:
        clear_session(paths, args.com)
        sys.stderr.write("会话启动失败：%s\n" % exc.message)
        return 1
    finally:
        clear_session(paths, args.com)
    return 0


if __name__ == "__main__":
    sys.exit(main())
