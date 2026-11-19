# -*- coding: utf-8 -*-
"""B3：解析失败时**自动**出问包（"一有懵就扔给 AI"的另一半）。

触发点：processed 压缩里 parse == "failed"（分帧不支持 / 字段全非数值 / 解析抛异常）。
防护：
  · 走 confidence.decide（>=0.9 不问、0.5~0.9 低置信问、<0.5 直接问）
  · 同 sha256 只问一次、每通道每小时 <=3 次（账本同一个）
  · 问包写到 <runtime>/ask/<时间戳>-<sha8>.json，payload 里只放引用（不塞全文）
"""
import io
import json
import os
import time


def _jsonable(value):
    if isinstance(value, (bytes, bytearray)):
        return value.decode("latin-1")
    return str(value)


def maybe_ask(paths, scene, text, profile=None, reason=""):
    """按阈值决定要不要自动出问包。返回 {action, band, ref?, reason?}。"""
    from . import ask_ai, confidence, infer

    runtime_root = str((paths or {}).get("runtime_root") or "").strip()
    if not runtime_root:
        return {"action": "skip", "reason": "没有 runtime_root"}
    data = str(text or "").encode("utf-8", "replace")
    if len(data) < 8:
        return {"action": "skip", "reason": "样本太短"}
    try:
        inferred = infer.infer(data)
    except Exception:
        inferred = {}
    decision = confidence.decide(inferred, runtime_root, channel=str(scene or ""), data=data)
    result = {"action": decision.get("action"), "band": decision.get("band"),
              "confidence": decision.get("confidence"),
              "reason": decision.get("reason")}
    if not decision.get("ask_now"):
        return result
    try:
        pack = ask_ai.pack(data, inferred, scene=str(scene or ""), channel=str(scene or ""),
                           profile=profile)
        if decision.get("band") == "low":
            pack["question"] = "（低置信，请先确认或纠正）" + str(pack.get("question") or "")
        pack["decision"] = decision
        pack["auto"] = {"why": str(reason or "parse failed")}
        folder = os.path.join(runtime_root, "ask")
        os.makedirs(folder, exist_ok=True)
        name = "%d-%s.json" % (int(time.time()), str(decision.get("sha256") or "")[:8])
        full = os.path.join(folder, name)
        with io.open(full, "w", encoding="utf-8", newline="\n") as handle:
            # 推断结果里有 bytes（sep/header），json 不能直接写 -> latin-1 转成字符串
            handle.write(json.dumps(pack, ensure_ascii=False, indent=2, default=_jsonable))
        confidence.mark_asked(runtime_root, decision, channel=str(scene or ""), scene=str(scene or ""))
        result.update({"ref": os.path.join("ask", name), "question": pack.get("question")})
        return result
    except Exception as exc:
        result.update({"action": "failed", "reason": "问包写不出来：%r" % (exc,)})
        return result
