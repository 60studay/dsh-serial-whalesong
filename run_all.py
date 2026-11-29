# -*- coding: utf-8 -*-
"""R4：106 个自检的总入口（三态 PASS / FAIL / ENV）。

用法：
  python run_all.py            # 跑全部
  python run_all.py --quiet    # 只打印汇总与失败项
规则：
  · 退出码非 0，且输出里出现 SKIP / 拿不到串口 / port_busy / 没插 之类 -> 记为 ENV（不算红）
  · 其余非 0 -> FAIL
  · 全绿时退出码 0；有 FAIL 时退出码 1
"""
import io
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ENV_MARKS = ("SKIP", "拿不到串口", "port_busy", "没有被测设备", "没插", "环境不满足",
             "not connected", "no device")


def _scripts():
    return sorted(name for name in os.listdir(HERE)
                  if name.startswith("selfcheck_") and name.endswith(".py"))


def _write_hygiene_baseline():
    """B41：run_all 前把全局偏好存一份，供 selfcheck_state_hygiene 事后比对。"""
    try:
        import json
        import tempfile
        from serial_bridge import cli_base
        paths = cli_base._paths()
        root = paths["runtime_root"]
        state_dir = os.path.join(root, "state")
        os.makedirs(state_dir, exist_ok=True)
        baseline = {}
        prefs_path = os.path.join(state_dir, "uiprefs.json")
        if os.path.isfile(prefs_path):
            with open(prefs_path, encoding="utf-8-sig") as handle:
                baseline["uiprefs"] = json.load(handle)
        gate_path = os.path.join(state_dir, "scene-gate.json")
        if os.path.isfile(gate_path):
            with open(gate_path, encoding="utf-8-sig") as handle:
                baseline["gate"] = json.load(handle)
        target = os.path.join(state_dir, "run-all-baseline.json")
        with open(target, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(baseline, handle, ensure_ascii=False)
        os.environ["SB_HYGIENE_BASELINE"] = target
    except Exception:
        pass


def main(argv):
    quiet = "--quiet" in argv
    results = []
    started = time.time()
    _write_hygiene_baseline()   # B41：先存一份全局偏好基线
    scripts = list(_scripts())
    # hygiene 必须最后跑：它比的是“跑完之后有没有被改”
    if "selfcheck_state_hygiene.py" in scripts:
        scripts.remove("selfcheck_state_hygiene.py")
        scripts.append("selfcheck_state_hygiene.py")
    for name in scripts:
        began = time.time()
        run = subprocess.run([sys.executable, name], cwd=HERE, capture_output=True,
                             text=True, encoding="utf-8", errors="replace")
        output = (run.stdout or "") + (run.stderr or "")
        elapsed = time.time() - began
        skipped = any(line.strip().startswith("SKIP:") for line in output.splitlines())
        if skipped or (run.returncode != 0 and any(mark in output for mark in ENV_MARKS)):
            state = "ENV"          # B36：显式 SKIP 也算 ENV（退出码 0 也一样）
        elif run.returncode == 0:
            state = "PASS"
        else:
            state = "FAIL"
        results.append((state, name, elapsed, output))
        if not quiet and state != "PASS":
            print("%-5s %-28s %.1fs" % (state, name, elapsed))

    passed = [row for row in results if row[0] == "PASS"]
    envs = [row for row in results if row[0] == "ENV"]
    fails = [row for row in results if row[0] == "FAIL"]

    print("=" * 70)
    print("总计 %d：PASS %d / ENV %d / FAIL %d（用时 %.1fs）"
          % (len(results), len(passed), len(envs), len(fails), time.time() - started))
    for state, name, _elapsed, output in fails:
        detail = [line for line in output.splitlines() if line.strip().startswith("·")]
        print("  FAIL %s %s" % (name, (detail[:2] or [""])[0][:120]))
    for state, name, _elapsed, _output in envs:
        print("  ENV  %s（环境问题，不算红）" % name)
    print("=" * 70)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
