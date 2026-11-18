# -*- coding: utf-8 -*-
"""值守复盘清单（E2）：结束值守时写 <runtime_root>/review/<日期>-<场景>.md。

为什么单独一个模块：guard.py 已经贴着 700 行结构守卫，这段带"取数"的逻辑放进去会顶穿。

设计要点（对面 2026-11-18 18:30 的两条）
  ① 空 runtime_root **必须拒绝**：以前 os.path.join("", "review") 会在"当前工作目录"
     下建一个野 review/（仓库根目录就被污染过一次）。
  ② 内容不能只有三行：要能把"这段时间发生了什么、该回看哪几段"说清楚，
     判据是打开文件能直接照着时间段去 serial_raw 复查。
"""
import io
import json
import os
import time


def _facts(runtime_root, scene, data):
    """汇总值守期间值得一提的数字；取不到的项就写"—"，不假装有。"""
    facts = []
    started = float((data or {}).get("started_at") or 0) or 0

    try:
        from . import notes as notes_mod
        rows = notes_mod.listing(runtime_root, scene, since=0, target="ai")
        if started:
            rows = [r for r in rows if float(r.get("ts") or 0) >= started]
        human = [r for r in rows if str(r.get("source") or "") == "page-user"]
        facts.append("期间留言：%d 条（其中人说 %d 条）" % (len(rows), len(human)))
    except Exception:
        facts.append("期间留言：—")

    try:
        from . import observe as observe_mod
        panel = observe_mod.panel(runtime_root, scene, "")
        line = (panel or {}).get("line") if isinstance(panel, dict) else ""
        facts.append("最近观测：%s" % (line or "—"))
    except Exception:
        facts.append("最近观测：—")

    try:
        from . import capture as capture_mod
        status = capture_mod.status(runtime_root) if hasattr(capture_mod, "status") else {}
        if isinstance(status, dict) and status.get("bytes_today") is not None:
            facts.append("capture 今日：%s 字节" % status.get("bytes_today"))
    except Exception:
        pass

    try:
        path = os.path.join(str(runtime_root), "state", "alerts.jsonl")
        if os.path.isfile(path):
            alerts = [json.loads(line) for line in
                      io.open(path, encoding="utf-8") if line.strip()]
            if started:
                alerts = [a for a in alerts if float(a.get("ts") or 0) >= started]
            if alerts:
                facts.append("期间告警：%d 条（最近：%s）" % (
                    len(alerts), str(alerts[-1].get("rule") or "?")))
                stamps = [time.strftime("%H:%M:%S", time.localtime(float(a.get("ts") or 0)))
                          for a in alerts[-3:] if a.get("ts")]
                if stamps:
                    facts.append("值得回看的时间段：%s" % " / ".join(stamps))
    except Exception:
        pass
    return facts


def write_review(runtime_root, scene, reason="", extra=None, facts=None):
    """写一份复盘清单，返回文件路径（写不了就返回空串）。"""
    root = str(runtime_root or "").strip()
    if not root:
        return ""
    try:
        folder = os.path.join(root, "review")
        os.makedirs(folder, exist_ok=True)
        safe = "".join(ch for ch in str(scene or "scene") if ch not in '\\/:*?"<>|')[:40]
        path = os.path.join(folder, "%s-%s.md" % (time.strftime("%Y-%m-%d"), safe))
        lines = ["# 值守复盘 · %s" % (scene or "?"), "",
                 "- 结束时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S"),
                 "- 结束原因：%s" % (reason or "到期/手动"), ""]
        lines += ["- %s：%s" % (k, v) for k, v in (extra or {}).items()]
        body = facts if facts is not None else _facts(root, scene, extra or {})
        lines += ["- %s" % item for item in body]
        with io.open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write("\n".join(lines) + "\n")
        return path
    except Exception:
        return ""
