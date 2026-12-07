# -*- coding: utf-8 -*-
"""轮内等待（cmd_wait）：从 cli_misc.py 拆出来，给 700 行顶线留余量。

行为不变：只认本场景 notes、actor=human、target=ai；2 秒内合并；超时不算失败。
"""

import time as _time

from .cli_base import _ok, _scene
from .swallow import swallow


def cmd_wait(paths, args):
    """等人类的下一条留言（值守里用：我这一轮等他操作完回话）。

    取舍写在这里，免得以后猜：
      · 只认**本场景**的 notes、actor=human、target=ai（另一个 AI 的话不混进来）
      · 2 秒内的多句合并成一条（用户连打三句别炸三次）
      · 超时不算失败：返回 {timeout:true, waited_ms}，调用方可以决定再等一轮
    """
    import time as _time

    from . import notes as notes_mod

    scene = _scene(paths, getattr(args, "scene", "") or "")
    root = paths["runtime_root"]
    timeout_ms = int(getattr(args, "timeout_ms", 0) or 30000)
    timeout_ms = max(1000, min(60000, timeout_ms))
    merge_s = float(getattr(args, "merge_s", 0) or 0.8)
    since = int(getattr(args, "since", 0) or 0)
    if not since:
        since = int(notes_mod.last_read_seq(root) or 0)
        if not since:
            rows = notes_mod.listing(root, scene.name, since=0)
            since = max([int(r.get("seq") or 0) for r in rows] or [0])

    def _write_hb():
        try:
            import json as _json
            from pathlib import Path as _P

            _hb = _P(root) / "state" / "awaiting-ai.json"
            _hb.parent.mkdir(parents=True, exist_ok=True)
            _hb.write_text(_json.dumps({"at": _time.time(), "scene": scene.name}),
                           encoding="utf-8")
        except Exception as exc:  swallow("cli_misc.py:130", exc)

    _write_hb()
    hb_at = _time.time()

    started = _time.time()
    deadline = started + timeout_ms / 1000.0
    try:
        from . import guard as _guard_mod
        guarding = bool(_guard_mod.active(root))
    except Exception:
        _guard_mod = None
        guarding = False
    picked = []
    while _time.time() < deadline:
        if guarding and _guard_mod is not None and not _guard_mod.active(root):
            return _ok({"timeout": True, "guard_ended": True,
                        "waited_ms": int((_time.time() - started) * 1000),
                        "scene": scene.name,
                        "hint": "值守已结束（用户结束 / 到点 / 界面没了），可以收尾了"})
        if _time.time() - hb_at > 5.0:
            _write_hb()
            hb_at = _time.time()
        rows = notes_mod.listing(root, scene.name, since=since)
        fresh = [r for r in rows
                 if str(r.get("actor")) == "human" and str(r.get("target")) == "ai"]
        if fresh:
            picked.extend(fresh)
            since = max(int(r.get("seq") or 0) for r in fresh)
            tail = min(deadline, _time.time() + merge_s)
            while _time.time() < tail:
                _time.sleep(0.08)
                more = [r for r in notes_mod.listing(root, scene.name, since=since)
                        if str(r.get("actor")) == "human" and str(r.get("target")) == "ai"]
                if more:
                    picked.extend(more)
                    since = max(int(r.get("seq") or 0) for r in more)
                    tail = min(deadline, _time.time() + merge_s)
            break
        _time.sleep(0.08)

    waited = int((_time.time() - started) * 1000)
    _say_note = ("值守中：用户只看到 serial_say 的内容，DSH 文本用户看不到"
                 " —— 回话必须用 serial_say" if guarding else "")
    if not picked:
        return _ok({"timeout": True, "waited_ms": waited, "scene": scene.name,
                    "hint": "他还没说话；可以再等一轮，或先做别的",
                    "say_note": _say_note})
    try:
        notes_mod.mark_read(root, scene.name, max(int(r.get("seq") or 0) for r in picked))
    except Exception as exc:  swallow("cli_misc.py:178", exc)
    text = "\n".join(str(r.get("text") or "") for r in picked)
    return _ok({"timeout": False, "waited_ms": waited, "scene": scene.name,
                "seq": picked[-1].get("seq"), "merged": len(picked), "text": text,
                "say_note": _say_note})
