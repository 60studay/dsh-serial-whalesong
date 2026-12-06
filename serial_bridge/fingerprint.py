# -*- coding: utf-8 -*-
"""协议指纹（第二级识别）：这个口上**现在**插的是谁。

为什么位置不够用（2026-11-17 21:40）
    同一块 CH340 插在 1-9，示例设备和 示例板 两个场景的 match_location 都是 1-9 ——
    位置只能回答"这口插过谁"，回答不了"现在是谁"。
    位置匹配在"同一个口轮流插不同板"这件事上天生无解，所以必须有第二级。

第二级怎么判
    用"波特率 + 回包特征"打分：
      · 场景 config 里加 protocol_fingerprint：{"baud": 115200, "expect": ["OK VER 示例板-lab"]}
      · 先按该场景的 baud 试收发（先空读 300ms，再发一条探针命令）
      · 回包命中 expect 任一条 -> 该场景得分 1.0；全不中 -> 0
      · 最高分唯一 -> 认它；并列/全 0 -> **不猜**，返回 ambiguous 让人决定

铁律
    绝不因为"位置对上"就认定是谁；也绝不为了给答案而编一个最像的。
"""
DEFAULT_PROBE = "V"


def _decode(data):
    return bytes(data or b"").decode("utf-8", "replace")


def signature_of(scene_cfg):
    """从场景 config 里取指纹定义（允许简写成字符串）。"""
    sig = (scene_cfg or {}).get("protocol_fingerprint")
    if isinstance(sig, str):
        return {"baud": int((scene_cfg or {}).get("baud") or 0), "expect": [sig]}
    if isinstance(sig, dict):
        expect = sig.get("expect") or sig.get("patterns") or []
        if isinstance(expect, str):
            expect = [expect]
        return {"baud": int(sig.get("baud") or (scene_cfg or {}).get("baud") or 0),
                "expect": [str(item) for item in expect if str(item).strip()],
                "probe": str(sig.get("probe") or DEFAULT_PROBE)}
    return None


def score(text, signature):
    """回包对某个场景指纹的匹配度：命中任何 expect 就是 1.0。"""
    body = str(text or "")
    if not body.strip():
        return 0.0
    for pattern in (signature or {}).get("expect") or []:
        if pattern and pattern in body:
            return 1.0
    return 0.0


def score_attempts(texts, signature):
    """多次尝试取**最高分**（2026-11-17 22:20：第一次可能被脏数据污染）。

    返回 (best_score, per_attempt) —— per_attempt 用来在 evidence 里写清
    "尝试 1 得分 0 / 尝试 2 得分 1.0"，这样"第一次脏、第二次对"是看得见的。
    """
    if isinstance(texts, str):
        texts = [texts]
    per_attempt = [score(text, signature) for text in (texts or [])]
    return (max(per_attempt) if per_attempt else 0.0), per_attempt


def identify(candidates, probe_reader, deadline=None):
    """按指纹识别设备。

    candidates: [{"scene": "示例板测试板", "signature": {...}}]
    probe_reader: callable(baud, command) -> 收到的文本（真实环境里是 io.transact）
    返回 {"scene": 名字或 "", "confidence": 0..1, "evidence": [...],
          "ambiguous": bool, "candidates": [{scene, score}]}
    """
    import time as _time
    results = []
    evidence = []
    for item in candidates or []:
        if deadline and _time.time() > deadline:
            evidence.append("预算用尽，剩余候选未探测")
            break
        signature = item.get("signature") or {}
        baud = int(signature.get("baud") or 0)
        command = signature.get("probe") or DEFAULT_PROBE
        try:
            texts = probe_reader(baud, command)
        except Exception as exc:
            results.append({"scene": item.get("scene"), "score": 0.0,
                            "note": "probe failed: %r" % (exc,)})
            _msg = str(exc).lower()
            if "busy" in _msg or "占用" in _msg:
                evidence.append("端口被占用，停止继续探测")
                break
            continue
        hit, per_attempt = score_attempts(texts, signature)
        last = texts[-1] if isinstance(texts, list) and texts else texts
        results.append({"scene": item.get("scene"), "score": hit,
                        "attempts": per_attempt,
                        "sample": str(last or "")[:40]})
        if hit:
            index = per_attempt.index(hit) + 1 if per_attempt else 0
            evidence.append("%s @%d 第 %d 次命中（各次得分 %s）"
                            % (item.get("scene"), baud, index,
                               "/".join("%.1f" % s for s in per_attempt)))
    results.sort(key=lambda row: -row["score"])
    best = results[0] if results else {"scene": "", "score": 0.0}
    ties = [row for row in results if row["score"] == best["score"]]
    if best["score"] <= 0:
        return {"scene": "", "confidence": 0.0, "evidence": evidence,
                "ambiguous": True, "candidates": results,
                "reason": "两个场景都不像（没有回包或回包不匹配）—— 不猜，先按新设备处理"}
    if len(ties) > 1:
        return {"scene": "", "confidence": best["score"], "evidence": evidence,
                "ambiguous": True, "candidates": results,
                "reason": "多个场景同分（%s）—— 不猜，让人选"
                          % "、".join(row["scene"] for row in ties)}
    return {"scene": best["scene"], "confidence": best["score"], "evidence": evidence,
            "ambiguous": False, "candidates": results, "reason": ""}
