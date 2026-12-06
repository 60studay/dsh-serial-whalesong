# -*- coding: utf-8 -*-
"""第 3 件判据：观测面板（不看代码只看这一行，能回答三件事）。

1. 压缩生效了吗 -> mode / parse
2. 这个窗口省了什么 -> before/after + ratio + omitted
3. 哪里出过错 -> parse=failed 的 reason、最近告警
"""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import observe  # noqa: E402

PASS = []
FAIL = []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s %s" % (name, detail))


def main():
    root = tempfile.mkdtemp(prefix="observe-")
    paths = {"runtime_root": root}
    try:
        # ① 没数据时也给一行（不返回 None）
        line = observe.render_line(observe.panel(paths, "测试场", "COM7"))
        check("① 没数据能渲染", isinstance(line, str) and line, line)

        # ② 记住一次压缩视图 -> 面板能读出压缩率与省略项
        observe.remember(paths, {"mode": "fields", "parse": "ok", "omitted": {"lines": 147},
                                 "before": 2306, "after": 87, "scene": "测试场"})
        data = observe.panel(paths, "测试场", "COM7", {"mode": "processed", "source": "global"})
        check("② 压缩率算对", data["ratio"] == round(87 / 2306.0, 3), data["ratio"])
        check("② 前后字符都在", (data["before"], data["after"]) == (2306, 87), data)
        check("② 省略项带出来", data["omitted"] == {"lines": 147}, data["omitted"])
        check("② 模式来自 source_of", data["mode_source"] == "global", data["mode_source"])

        # ③ 一行里三件事都能读到
        line = observe.render_line(data)
        check("③ 有模式", "processed" in line, line)
        check("③ 有解析状态", "解析 ok" in line, line)
        check("③ 有字节/字符与压缩比",
              ("2306→87" in line) or ("2306 字节" in line and "87 字符" in line),
              line)
        check("③ 有省略项", "lines×147" in line, line)

        # ④ 解析失败时理由要能看到（这就是"哪里出过错"）
        observe.remember(paths, {"mode": "fields", "parse": "failed",
                                 "parse_reason": "splitter.mode=fixed 还没接",
                                 "before": 100, "after": 100})
        data = observe.panel(paths, "测试场", "COM7")
        check("④ parse=failed", data["parse"] == "failed", data["parse"])
        check("④ 理由带出来", "fixed" in (data.get("parse_reason") or ""), data.get("parse_reason"))

        # ⑤ 告警存在时出现在一行里
        alerts = os.path.join(root, "alerts.jsonl")
        os.makedirs(os.path.dirname(alerts), exist_ok=True)
        import time as _time
        with open(alerts, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"ts": _time.time(), "rule": "无回显",
                                     "reason": "连续 3 次无回显", "notify": True},
                                    ensure_ascii=False) + "\n")
        row = observe.last_alert(paths, "测试场")
        check("⑤ 读到最近告警", "无回显" in (row.get("text") or ""), row)
        with open(alerts, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"ts": _time.time() - 3600, "rule": "无回显",
                                     "reason": "旧告警", "notify": True},
                                    ensure_ascii=False) + "\n")
        row = observe.last_alert(paths, "测试场")
        check("⑤-b 旧告警只报条数", bool(row.get("stale")) and "更早还有" in (row.get("text") or ""), row)

        # ⑥ 记住时缺字段不炸
        observe.remember(paths, {})
        check("⑥ 空信息不炸", isinstance(observe.last(paths), dict))
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("\n没通过：")
        for item in FAIL:
            print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
