# -*- coding: utf-8 -*-
"""数据处理流水线的模式开关（G0）。

为什么先只做"开关 + 直通"：
    对面 2026-11-16 的派工表要求 **G0 先立框架** —— 三种模式可热切换，
    而 legacy 的输出必须与备份点 `before-calc-20261116` **逐字节一致**。
    所以这一层现在**不改任何输出**：legacy 就是原样返回；
    shadow / processed 也先走同一条路，等 1~13 号任务逐个落进来再分流。

三个模式（约定，别随意加）：
    legacy     原样返回（现在的行为；出错时的退路）
    shadow     对 AI 仍返回 legacy，但后台多算一份摘要用于对照（验证期 ≤2 天）
    processed  返回压缩后的摘要（省 token 的目标形态）

存储：**只用 uiprefs 的偏好文件**（`pipeline_mode` / 场景级 `pipeline_mode.<场景>`）。
为什么不自己读写 JSON：`selfcheck_prefs` 钉着"Python 侧只有 uiprefs.py 认这个文件名"，
多一个文件读写方就等于多一处可能的格式竞争。
"""
from . import uiprefs
from .swallow import swallow

MODES = ("legacy", "processed")   # 2026-11-17 19:45：shadow 取消运行时模式
# 有人还去切 shadow 时，必须明确告诉他"改用离线对拍"，别静默忽略
SHADOW_GONE = ("shadow 已取消（改成离线对拍）：用 python bench/replay.py --channel COM7 回放，"
               "线上只保留 legacy（回退开关）与 processed（正常模式）")
DEFAULT_MODE = "processed"
KEY = "pipeline_mode"


def source_of(paths, scene=""):
    """生效模式"来自哪里"（对面 14:40 第 ③ 条）：global / scene:<名字> / default。

    返回 {"mode":.., "source":"global"|"scene:示例设备"|"default", "scene":名字,
          "overrides": {场景: 模式}} —— overrides 用来提示"有 N 个场景会覆盖全局"。
    """
    name = str(scene or "").strip()
    prefs = uiprefs.read_prefs(paths) or {}
    overrides = {k[len(KEY) + 1:]: v for k, v in prefs.items()
                 if k.startswith(KEY + ".") and str(v) in MODES}
    if name:
        scoped = str(prefs.get("%s.%s" % (KEY, name)) or "").strip()
        if scoped in MODES:
            return {"mode": scoped, "source": "scene:%s" % name, "scene": name,
                    "overrides": overrides}
    mode = str(prefs.get(KEY) or "").strip()
    if mode in MODES:
        return {"mode": mode, "source": "global", "scene": name, "overrides": overrides}
    return {"mode": DEFAULT_MODE, "source": "default", "scene": name, "overrides": overrides}


def clear_mode(paths, scene=""):
    """清掉场景级覆盖（14:40 第 ① 条）。没写过就返回 False。"""
    name = str(scene or "").strip()
    if not name:
        return False
    prefs = uiprefs.read_prefs(paths) or {}
    key = "%s.%s" % (KEY, name)
    if key not in prefs:
        return False
    # 必须用 delete_prefs：write_prefs 是合并语义，会把删掉的键从磁盘旧值补回来
    return bool(uiprefs.delete_prefs(paths, [key]))


def get_mode(paths, scene=""):
    """当前模式：场景级覆盖优先，其次全局，最后默认 legacy。"""
    return source_of(paths, scene)["mode"]


def set_mode(paths, mode, scene=""):
    """切模式（热生效，不用重启）。返回写入后的当前模式。"""
    value = str(mode or "").strip()
    if value == "shadow":
        raise ValueError(SHADOW_GONE)
    if value not in MODES:
        raise ValueError("mode 只能是 %s，收到 %r" % (" / ".join(MODES), mode))
    name = str(scene or "").strip()
    key = ("%s.%s" % (KEY, name)) if name else KEY
    uiprefs.write_prefs(paths, {key: value})
    return get_mode(paths, scene)


def decorate(payload, paths, scene=""):
    """给一次工具返回挂上"当前模式"，并在 legacy 之外预留分流点。

    **legacy 下必须一个字段都不多**（对面 2026-11-16 22:45 的要求）：
    "一键回退"要干净，回退后的返回形状必须和加流水线之前完全一样。
    要看当前模式走 `bridge.py pipeline --action get`。
    """
    mode = get_mode(paths, scene)
    if mode == "legacy":       # B40：只有显式 legacy 才原样返回（默认已改成 processed）
        return payload

    # 21:10（对面实证：processed 被套了两遍）—— decorate 必须**幂等**。
    # 第二遍会把"字段摘要"当成原始数据再压一次：parse 从 partial 变 no-match，
    # 还会多写一个 window 文件。这里直接原样返回。
    if str((payload or {}).get("pipeline") or "") in ("processed", "shadow"):
        return payload
    if isinstance((payload or {}).get("view"), dict) and "parse" in payload["view"]:
        return payload
    out = dict(payload or {})
    out["pipeline"] = mode
    if mode == "processed":
        return _to_processed(out, paths, scene)
    if mode == "shadow":
        _write_shadow(payload, paths, scene)
        _attach_span(out, payload, paths)      # 13:15 第 1 条：shadow 也带时间窗
        return out
    return out


_TAILS = {}          # 通道 -> 上一批末尾没收到换行的那一段（D2b）
_TAIL_MAX = 4096     # 残行最多留这么多字节，防设备一直不发换行把内存吃光


def split_complete(text):
    """按行切，只返回**完整行**（以 \n 结尾），并给出末尾残行。

    为什么不能 splitlines()：末尾半帧 "$M,-1,15,-1" 没有换行，
    splitlines 也会把它当一行 -> 字段摘要把 -1 当真实值（假突变）。
    """
    raw = str(text or "")
    if not raw:
        return [], ""
    parts = raw.split("\n")
    tail = parts.pop() if raw[-1] != "\n" else ""
    lines = [line for line in parts if line.strip()]
    return lines, tail


def _rows_from_text(text, channel=""):
    """把一段文本按行变成 window 需要的 records（D2b：残行不入帧）。"""
    key = str(channel or "")
    carry = _TAILS.pop(key, "") if key else ""
    joined = (carry + text) if carry else text
    lines, tail = split_complete(joined)
    if key and tail:
        _TAILS[key] = tail[-_TAIL_MAX:]      # 留给下一批拼接
    rows = [{"raw": line} for line in lines]
    return rows, (1 if tail else 0)


def _render_fields(active, lines, budget):
    """用 confirmed profile 解析 + 渲染字段摘要。

    14:30（A1）：状态拆四态 ok / partial / no-match / failed。
      · no-match —— 这段样本里没有 profile 认识的帧（例如 V 的回包），**不是失败**
      · failed   —— 分帧方式不支持、解析抛异常、字段全是非数值
    """
    from . import fieldview, parse_state

    splitter = active.get("splitter") or {}
    mode = str(splitter.get("mode") or "lines")
    if mode != "lines":
        return {"parse": "failed",
                "reason": "profile 的 splitter.mode=%s，本轮只接了 lines" % mode}
    result = fieldview.render(lines, active.get("frames") or [], budget,
                              text_lines=active.get("text_lines") or [])
    state = parse_state.state_of(result, total_rows=len(lines))
    if not result.get("text"):
        return {"parse": state, "reason": result.get("reason") or "字段摘要为空",
                "parsed_rows": result.get("parsed_rows", 0),
                "total_rows": result.get("total_rows", len(lines))}
    return {"parse": state, "text": result["text"], "frames": result.get("frames", 0),
            "reason": "", "parsed_rows": result.get("parsed_rows", 0),
            "total_rows": result.get("total_rows", len(lines))}


def _bounds_now(paths, scene):
    try:
        from . import bounds
        return bounds.describe(paths, scene)
    except Exception:
        return {}


def _trim_half_line(text):
    """末行不完整就截到上一个换行，并加"…（截断）"（不许半行）。"""
    body = str(text or "")
    if not body or body.endswith("\n") or body.rstrip().endswith("…（截断）"):
        return body
    cut = body.rfind("\n")
    if cut <= 0:
        return body + "…（截断）"
    return body[:cut] + "\n…（截断）"


def _to_processed(payload, paths, scene):
    """processed：把 response/response_hex 换成 ≤600 字符的窗口视图。

    关键：原始文本**不丢**——落在 logs/.runtime/window/ 里，payload 里给 raw_ref。
    """
    from . import window as window_mod

    text = str(payload.get("response") or payload.get("rx_text") or "")
    channel = str(payload.get("channel") or payload.get("port") or "")
    rows, pending = _rows_from_text(text, channel)
    summary = {"frames": len(rows), "parsed": len(rows)}
    # 预算：既守 600 上限，也守"至少压到 1/5"（短回包 600 就够不到 1/5）
    # H7：默认上限 2000 字；场景 config 可用 view.max_chars 覆盖
    _cap = 2000
    try:
        from .config import load_scene as _load_scene
        _cfg = dict(_load_scene(paths["common_config"], paths["protocol_root"], scene).cfg or {})
        _cap = int((_cfg.get("view") or {}).get("max_chars") or 2000)
    except Exception as exc:  swallow("pipeline.py:view-cap", exc)
    budget = max(120, min(_cap, 2000))
    view = window_mod.window(rows, summary, budget=budget)
    # 20:35 第 1 件：**先解析再压**。有 confirmed profile 就走字段摘要，
    # 解析失败写明 parse=failed + 原因，并保留"抽行"作为回退（不假装成功）。
    fields_view = {"parse": "no-profile", "reason": "没有已确认的 profile"}
    # 收尾①（对面 13:50）：processed 视图走新压缩层（view.py），不再走旧的 window 路径
    try:
        from . import view as view_mod
        # ② 时间用真实接收时间（ts_from/ts_to），没有就用当前时间；绝不从 0 开始编号
        now_ms = int(__import__("time").time() * 1000)
        first_ms = int(payload.get("ts_from") or 0) or now_ms
        last_ms = int(payload.get("ts_to") or 0) or first_ms
        count = max(1, len(rows))
        if last_ms <= first_ms:
            # 单条回包：所有行用同一时刻（真实收货时间）
            stamps = [first_ms] * count
        else:
            step_ms = max(1, (last_ms - first_ms) // count)
            stamps = [first_ms + i * step_ms for i in range(count)]
        stamped = [(stamps[i], r.get("raw") or "") for i, r in enumerate(rows)]
        sampled = view_mod.sample(stamped, must_keep=[0, max(0, len(stamped) - 1)],
                                  max_chars=max(200, min(2000, budget)))
        if sampled.get("text"):
            view = {"text": sampled["text"], "mode": "view",
                    "lossy": True, "overflow": "",
                    # 15:40 ③：状态行只留块数；便签挪到 sticky 字段（页面那行不再被撑长）
                    "omitted": {"blocks": len(sampled.get("omitted_spans") or [])},
                    "sticky": sampled.get("summary") or "",
                    "includes": _bounds_now(paths, scene).get("includes"),
                    "excludes": _bounds_now(paths, scene).get("excludes"),
                    "omitted_spans": sampled.get("omitted_spans") or []}
    except Exception as exc:      # 不静默：把原因写进 view.note（16:50 ②）
        view["note"] = "新压缩层不可用：%s: %s，已回落旧视图" % (
            type(exc).__name__, str(exc)[:80])
    try:
        from . import profile as profile_mod
        scene_dir = profile_mod.scene_dir(paths, scene)
        active = profile_mod.load_active(scene_dir) if scene_dir else None
        if active:
            lines = [r["raw"] for r in rows]
            fields_view = _render_fields(active, lines, budget)
            if fields_view.get("text"):
                view = {"text": fields_view["text"], "mode": "fields",
                        "lossy": True, "overflow": "",
                        "omitted": {"lines": max(0, len(lines) - fields_view.get("frames", 0))}}
    except Exception as exc:
        fields_view = {"parse": "failed", "reason": "字段摘要出错：%r" % (exc,)}
    # B3：解析失败 -> 按阈值**自动**出问包（"一有懵就扔给 AI"）
    if view.get("text"):
        view["text"] = _trim_half_line(view["text"])

    # D1~D4（对面 05:25 要求不许撤）：两条路统一走白话呈现
    try:
        from . import plain as _plain
        _profile = None
        try:
            from . import profile as _profile_mod
            _dir = _profile_mod.scene_dir(paths, scene) if scene else ""
            _profile = _profile_mod.load_active(_dir) if _dir else None
        except Exception:
            _profile = None
        _plain_out = _plain.render(
            [(stamps[i] if i < len(stamps) else 0, rows[i].get("raw") or "")
             for i in range(len(rows))],
            profile=_profile, has_scene=bool(scene))
        if _plain_out.get("text"):
            view = {"text": _plain_out["text"], "mode": "plain",
                    "lossy": True, "overflow": "", "omitted": {}}
    except Exception as _exc:
        # B2：不许静默回退 —— note 与正文都要能看出"为什么格式变了"
        reason = "plain 渲染失败：%r" % (_exc,)
        view["note"] = reason
        if view.get("text"):
            view["text"] = (str(view["text"]) + "\n〔" + reason + "〕")[:3000]
        view["mode"] = "plain-failed"
    # 动作确认句（OK RUNNING / OK IDLE / OK 4 TARGETS / ERR…）—— 两种视图都要保留
    try:
        import re as _re
        pattern = r"^\s*(OK|ERR)(\s|$)"
        try:
            from .config import load_scene
            if scene:
                cfg = dict(load_scene(paths["common_config"], paths["protocol_root"],
                                      scene).cfg or {})
                pattern = str(cfg.get("ack_pattern") or pattern)
                # B48：命令级期望优先（S 只认 OK CH1，A 只认 RUNNING/ERR STATE）
                _acks = cfg.get("command_acks") or {}
                _cmd = str((payload or {}).get("command") or "").strip()
                if isinstance(_acks, dict) and _cmd:
                    _expected = str(_acks.get(_cmd.split(" ")[0]) or _acks.get(_cmd) or "")
                    if _expected:
                        pattern = _expected
        except Exception as exc:  swallow("pipeline.py:283", exc)
        # B42：从**原始回包**里挑确认句（text 可能已经带了【原始】前缀，行首就不再是 OK）
        _ack_source = str(locals().get("raw") or text)
        need = [line.strip() for line in _ack_source.splitlines()
                if _re.match(pattern, line.strip())]
        shown = str(view.get("text") or "")
        if need and "〔响应〕" not in shown:      # B42：视图为空（只有 OK 行）时也要给尾巴
            tail = "〔响应〕" + "；".join(need[:3])
            room = max(120, 3000 - len(tail) - 1)     # 先给尾巴留位
            if len(shown) > room:
                cut = shown[:room].rfind("\n")
                shown = shown[:cut] if cut > 0 else shown[:room]
            view["text"] = ((shown + "\n" + tail) if shown else tail)[:3000]
        elif not need and _acks if isinstance(_acks, dict) else False:
            # 有命令级期望却一条都没匹配上 -> 如实说，不拿别人的确认句顶上
            view["note"] = "这条命令没有拿到确认句（设备可能没回/回得慢）"
    except Exception as exc:  swallow("pipeline.py:295", exc)
    if str(fields_view.get("parse")) == "failed":
        try:
            from . import autoask
            ask = autoask.maybe_ask(paths, scene, text, profile=None,
                                    reason=str(fields_view.get("reason") or ""))
            if ask.get("ref") or ask.get("action") in ("low", "ask", "skip"):
                view["ask"] = ask
        except Exception as exc:  swallow("pipeline.py:304", exc)
    raw_ref = ""
    try:
        import os
        import time as _t
        root = str(paths.get("runtime_root") or "")
        if root and not payload.get("window_ref"):
            folder = os.path.join(root, "window")
            os.makedirs(folder, exist_ok=True)
            name = "w-%d-%d.txt" % (int(_t.time() * 1000), os.getpid())
            with open(os.path.join(folder, name), "w", encoding="utf-8",
                      newline="") as handle:      # newline="" 否则 \r\n 会被写成 \r\r\n
                handle.write(text)
            raw_ref = os.path.join("window", name)
    except Exception:
        raw_ref = ""
    out = dict(payload)
    out["response"] = view["text"]
    # 会话/网页那条路还会带 rx_text（全文）和 rx_hex（更大）—— 不换掉等于没压
    if "rx_text" in payload:
        out["rx_text"] = view["text"]
    if payload.get("response_hex") or payload.get("rx_hex"):
        out["response_hex"] = ""
        out["rx_hex"] = ""
    out["bytes"] = payload.get("bytes")
    # 时间窗元数据（对面 13:15 第 1 条）：ts_from/ts_to + raw_ref 行号区间
    _attach_span(out, payload, paths)
    out["view"] = {"mode": view["mode"], "lossy": view["lossy"],
                   "omitted": view["omitted"] or {}, "overflow": view.get("overflow") or "",
                   "pending_lines": pending,
                   "parse": fields_view.get("parse", "no-profile"),
                   **({"parse_reason": fields_view["reason"]} if fields_view.get("reason") else {})}
    if raw_ref:
        out["window_ref"] = raw_ref     # 压缩视图的全文文件（raw_ref 现在指 capture 行号区间）
    # 第 3 件（观测面板）：记下"最近一次压缩视图"的样子，页面那一行从这读
    try:
        from . import observe as observe_mod
        observe_mod.remember(paths, {"mode": view["mode"],
                                     "parse": fields_view.get("parse", "no-profile"),
                                     "parse_reason": fields_view.get("reason") or "",
                                     "omitted": view["omitted"] or {},
                                     "before": len(text), "after": len(view["text"]),
                                     "scene": str(scene or "")})
    except Exception as exc:  swallow("pipeline.py:348", exc)
    return out


def _write_shadow(payload, paths, scene):
    """shadow：AI 收到的仍是 legacy，但把"压缩后会是什么样"记下来做对照。"""
    try:
        import json
        import os
        import time as _t
        from . import window as window_mod

        root = str(paths.get("runtime_root") or "")
        if not root:
            return
        text = str(payload.get("response") or payload.get("rx_text") or "")
        rows = _rows_from_text(text)
        view = window_mod.window(rows, {"frames": len(rows), "parsed": len(rows)})
        folder = os.path.join(root, "shadow")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, _t.strftime("%Y-%m-%d") + ".jsonl")
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps({"at": int(_t.time() * 1000), "scene": str(scene or ""),
                                     "legacy_len": len(text), "view_len": len(view["text"]),
                                     "lossy": view["lossy"], "omitted": view["omitted"] or {},
                                     "view": view["text"]}, ensure_ascii=False) + "\n")
    except Exception as exc:  swallow("pipeline.py:375", exc)


def _attach_span(out, payload, paths):
    """ts_from / ts_to / raw_ref（capture 行号区间）。取自 capture 的 last.json。

    legacy 模式下**不加**这三个字段（对面 13:15 让我们二选一）：
    我们选"只在 processed/shadow 加"，因为 legacy 的"零新增字段"是硬判据、
    有 parity 自检在守；processed 本来就带 view，多三个元数据不冲突。
    """
    try:
        from . import capture
        channel = str((payload or {}).get("port") or (payload or {}).get("channel") or "")
        span = capture.last_span(paths, channel) if channel else {}
        ts_ms = int(span.get("ts_ms") or 0)
        if not ts_ms:
            return
        out["ts_from"] = ts_ms
        out["ts_to"] = ts_ms + 5                     # 单段落盘：给 5ms 余量便于区间取回
        out["raw_ref"] = {"channel": channel, "line_from": span.get("line") or 0,
                          "line_to": span.get("line") or 0}
    except Exception as exc:  swallow("pipeline.py:397", exc)


def preview(text, paths, scene="", budget=600):
    """把一段回包压成"处理后"的样子，**不落 window 文件**（页面切换按钮用）。

    为什么单独一个函数：页面要能"点一下切原始 / 再点切回处理后"，
    但每帧都走 decorate 会写一堆 window 文件（21:10 那次二次压缩的教训）。
    """
    if not text:
        return ""
    if get_mode(paths, scene) == "legacy":      # B40：同上的口径统一
        return ""
    try:
        from . import fieldview, profile as profile_mod
        folder = profile_mod.scene_dir(paths, scene)
        active = profile_mod.load_active(folder) if folder else None
        if not active:
            return ""
        lines, _tail = split_complete(text)
        # 真实回包是 \r\n；也兼容只有 \n 的样本（去掉行尾 \r，免得 tag 对不上）
        rows = [line.rstrip("\r").encode("utf-8") for line in lines]
        result = fieldview.render(rows, active.get("frames") or [], budget)
        return str(result.get("text") or "")
    except Exception:
        return ""


def decorate_safe(payload, paths, scene=""):
    """给 cli 调用的薄包装：流水线本身出问题绝不能影响一次发送。

    调试用：设 WHALESONG_PIPE_DEBUG=1 会往 stderr 打一行"模式/前后长度"，
    端到端不生效时先看这行有没有出现（出现=走到了；不出现=根本没挂上）。
    """
    try:
        out = decorate(payload, paths, scene)
        import os
        if os.environ.get("WHALESONG_PIPE_DEBUG"):
            import sys
            sys.stderr.write("[pipe] mode=%s before=%d after=%d\n" % (
                get_mode(paths, scene), len(str((payload or {}).get("response") or "")),
                len(str((out or {}).get("response") or ""))))
        return out
    except Exception as exc:
        try:
            import os
            if os.environ.get("WHALESONG_PIPE_DEBUG"):
                import sys
                sys.stderr.write("[pipe] error=%r\n" % (exc,))
        except Exception as exc:  swallow("pipeline.py:447", exc)
        return payload
