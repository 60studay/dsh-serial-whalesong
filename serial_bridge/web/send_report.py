"""发送成功后的副作用（日志/状态/判定/推帧/组包）：从 web/serial.py 拆出来。

拆的理由：H19-B 要在发送后处理里加「✓ 已发」标记，serial.py 已顶到 700 行硬线。
这里保持与拆出前**逐行等价**：同样的顺序、同样的异步日志、同样的判定与组包。

调用方（SerialMixin._send_inner）传 self 进来，所以 self.state / self.loop /
self.logger / self.mode / self.paths / self.scene 都照旧可用。
"""

import json
import os
import time

from .. import io as serial_io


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
        root = os.environ.get("SERIAL_BRIDGE_LOG_DIR") or ""
        if not root:
            return
        path = os.path.join(root, ".runtime", "state", "send-timing.jsonl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({"t": round(time.time(), 3), "line": line},
                                    ensure_ascii=False) + "\n")
    except Exception:
        pass


def report_success(server, command, result, resolved, cfg, com, danger_warning,
                   from_page, source, t_in):
    """一次成功发送的收尾：TX/RX 日志、状态、判定、推帧、组包（原 _send_inner 尾段）。"""
    t_post = t_in
    port_now = server.current_device().get("device", "")
    rx_now = result["rx_text"]

    def _log_async():
        try:
            server.logger.append("TX", command, port_now)
            if rx_now:
                server.logger.append("RX", rx_now)
        except Exception:
            pass
    try:
        import threading as _th
        _th.Thread(target=_log_async, daemon=True).start()
    except Exception:
        _log_async()
    server.state.update(port=resolved["device"], baud=int(cfg.get("baud") or 0))
    _timing("after_log_state %.0fms" % ((time.time() - t_post) * 1000.0))
    t_post = time.time()
    # 同步发送却一个字节都没收到 → 这是故障，不是"成功但回显为空"。
    # 抛之前必须先让规则知道"这次没回"（no_response 判据靠连续计数）。
    if result["empty"]:
        server.loop.no_response_streak += 1
        server._maybe_check("", "manual")
        raise serial_io.describe_no_response(resolved, cfg)
    server.loop.no_response_streak = 0
    # Bug 7：手动发的回显也要跑判定，否则"设备回了 FAULT 但 alerts 是空的"
    server._maybe_check(result["rx_text"], "manual", result.get("rx_bytes"))
    _timing("after_check %.0fms" % ((time.time() - t_post) * 1000.0))
    t_post = time.time()
    # AI 发起的命令记一帧，网页才看得到（Bug 8）
    if source != "web" or not from_page:
        server.loop._push_frame(command, result["rx_text"], result["rx_hex"],
                                result["bytes"],
                                source if source != "web" else
                                ("web" if from_page else "external"),
                                str(resolved.get("device") or ""))
    _timing("after_push %.0fms" % ((time.time() - t_post) * 1000.0))
    t_post = time.time()
    out = _decorate_for_page({
        "ok": True,
        "accepted": True,
        "mode": server.mode,
        "port": resolved["device"],
        "port_source": "override" if (com or server.override_com) else "auto",
        "rx_text": result["rx_text"],
        **({"warning": danger_warning} if danger_warning else {}),
        "rx_hex": result["rx_hex"],
        "bytes": result["bytes"],
        "elapsed_ms": result["elapsed_ms"],
        "note": resolved["note"],
    }, server, result["rx_text"])
    _timing("after_decorate %.0fms" % ((time.time() - t_post) * 1000.0))
    return out
