# -*- coding: utf-8 -*-
"""B41：跑完 run_all 后，全局偏好/场景启用不该被自检改掉。

基线由 run_all 在开跑前写到 state/run-all-baseline.json（路径在 $SB_HYGIENE_BASELINE）。
没有基线就 SKIP（单独跑本文件时正常）。
"""
import io
import json
import os
import sys


def _load(path):
    try:
        with io.open(path, encoding="utf-8-sig") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def main():
    baseline_path = os.environ.get("SB_HYGIENE_BASELINE") or ""
    if not baseline_path or not os.path.isfile(baseline_path):
        print("SKIP: 没有基线（单独跑本自检时正常，run_all 会先写基线）")
        return 0

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from serial_bridge import cli_base

    paths = cli_base._paths()
    state_dir = os.path.join(paths["runtime_root"], "state")
    baseline = _load(baseline_path) or {}
    failures = []

    now_prefs = _load(os.path.join(state_dir, "uiprefs.json"))
    before_prefs = baseline.get("uiprefs")
    if before_prefs is not None and now_prefs != before_prefs:
        keys = set(before_prefs) | set(now_prefs or {})
        diff = {key: (before_prefs.get(key), (now_prefs or {}).get(key))
                for key in keys if (before_prefs or {}).get(key) != (now_prefs or {}).get(key)}
        failures.append("uiprefs 被改：%s" % diff)

    now_gate = _load(os.path.join(state_dir, "scene-gate.json"))
    before_gate = baseline.get("gate")
    if before_gate is not None and now_gate is not None:
        def _alive(names):
            # 忽略"目录已经不在"的幽灵项（自检里可能建/删过临时场景）
            from serial_bridge.cli_base import _paths as _p
            roots = str(_p().get("protocol_root") or "").split(os.pathsep)
            out_names = []
            for name in names or []:
                if any(os.path.isdir(os.path.join(root, name)) for root in roots if root):
                    out_names.append(name)
            return out_names

        if _alive(before_gate.get("enabled")) != _alive(now_gate.get("enabled")):
            failures.append("enabled 被改：%s -> %s"
                            % (before_gate.get("enabled"), now_gate.get("enabled")))

    print("=" * 70)
    if failures:
        print("FAIL 1 / PASS 0")
        for item in failures:
            print("  · " + item)
        print("=" * 70)
        return 1
    print("PASS 1 / FAIL 0（全局偏好与开跑前一致）")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main())
