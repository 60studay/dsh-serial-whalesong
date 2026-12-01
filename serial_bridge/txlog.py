# -*- coding: utf-8 -*-
"""补采单拍的分段耗时落盘（页面内诊断用，只写不读）。"""
import json
import os


def write(cfg, prof):
    try:
        root = str((cfg or {}).get("_runtime_root") or "")
        if not root:
            return
        path = os.path.join(root, "state", "poll-tx.jsonl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(prof, ensure_ascii=False) + "\n")
    except Exception:
        pass
