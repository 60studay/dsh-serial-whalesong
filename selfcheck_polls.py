# -*- coding: utf-8 -*-
"""① extra_polls 判据：配置驱动 + 间隔夹紧 + 解析规则在配置里 + 不配则不变。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import polls  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    cfg = {"extra_polls": [
        {"command": "E", "every_ms": 300,
         "parse": {"type": "regex", "pattern": "^E(\\d) raw=(\\d+) total=(\\d+) spd=(-?\\d+)$",
                   "fields": ["ch", "raw", "total", "spd"]}},
        {"command": "X", "every_ms": 40},          # 低于下限
        {"command": "Y", "every_ms": 99999},       # 高于上限
        {"command": ""},                           # 非法，应被过滤
    ]}
    got = polls.polls_of(cfg)
    check("① 只保留合法项", len(got) == 3, len(got))
    check("① 间隔夹到 100ms", got[1]["every_ms"] == 100, got[1]["every_ms"])
    check("① 间隔夹到 5000ms", got[2]["every_ms"] == 5000, got[2]["every_ms"])

    rule = got[0]["parse"]
    fields = polls.parse_line("E1 raw=0 total=37 spd=12", rule)
    check("② 解析命中", fields == {"ch": "1", "raw": "0", "total": "37", "spd": "12"}, fields)
    check("② 不匹配返回 None", polls.parse_line("无关的一行", rule) is None)

    empty = polls.polls_of({})
    check("③ 不配就是空", empty == [])
    state = polls.start({"runtime_root": os.getcwd()}, {}, "COMX")
    check("③ 没配时不启动", state.get("active") is False, state)

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
