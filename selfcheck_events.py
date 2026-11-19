# -*- coding: utf-8 -*-
"""P6 判据（台账）：
 ① 同类事件 60 秒内合并成一条（count+1，窗口延长）
 ② 一天最多 500 条（超出不再记，记一条 dropped）
 ③ 保留 90 天（超期文件被删）
 ④ 每条带 raw 指针（raw_from_ms / raw_to_ms），按 id 能取回
"""
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import events  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="p6-")
    try:
        now = time.time()

        # ① 60 秒内同类合并
        first = events.append(root, "帧丢失", "帧丢失 1", now, now + 1, channel="COM7")
        second = events.append(root, "帧丢失", "帧丢失 1", now + 20, now + 21, channel="COM7")
        check("① 合并成一条", first["id"] == second["id"], (first["id"], second["id"]))
        check("① count 累加", second["count"] == 2, second["count"])
        check("① 窗口延长", second["t1"] > first["t1"], (first["t1"], second["t1"]))

        # 超过 60 秒 -> 新的一条
        third = events.append(root, "帧丢失", "帧丢失 1", now + 120, now + 121, channel="COM7")
        check("① 超过 60 秒另起一条", third["id"] != second["id"], (second["id"], third["id"]))
        check("① 不同类不合并",
              events.append(root, "高频", "高频", now + 125, now + 126)["id"] != third["id"])

        # ④ raw 指针 + 按 id 取回
        fetched = events.get(root, first["id"])
        check("④ 按 id 取回", fetched is not None and fetched["kind"] == "帧丢失", fetched)
        check("④ 带 raw 指针",
              fetched["raw_from_ms"] > 0 and fetched["raw_to_ms"] >= fetched["raw_from_ms"],
              fetched)

        # ② 每天上限
        old_limit = events.DAY_LIMIT
        events.DAY_LIMIT = 5
        try:
            made = 0
            for index in range(10):
                row = events.append(root, "溢出测试", "x", now + 300 + index * 130,
                                    now + 301 + index * 130)
                if row is not None:
                    made += 1
            total = len(events.listing(root))
            check("② 上限挡住了", made < 10, made)
            check("② 总条数受控", total <= 6 + 1, total)
        finally:
            events.DAY_LIMIT = old_limit

        # ⑤ 去重：同 kind + 同一分钟桶，重复 append 不新增（启动补扫会反复扫到）
        before = len(events.listing(root))
        one = events.append(root, "高频", "高频 15 行/秒", now + 400, now + 401)
        two = events.append(root, "高频", "高频 15 行/秒", now + 420, now + 421)
        three = events.append(root, "高频", "高频 15 行/秒", now + 440, now + 441)
        after = len(events.listing(root))
        check("⑤ 同分钟不重复记", after - before == 1, (before, after))
        check("⑤ 合并计数", one["id"] == two["id"] == three["id"] and three["count"] == 3,
              (one["id"], two["id"], three["id"], three.get("count")))

        # ⑥ alerts 来源标记（规则的告警走 extra={"from": "rules"}）
        row = events.append(root, "版本不符", "规则命中", now + 500, now + 500,
                            extra={"severity": "warn", "from": "rules"})
        check("⑥ 事件带来源与严重度",
              row.get("from") == "rules" and row.get("severity") == "warn", row)

        # ③ 90 天保留
        folder = os.path.join(root, "state")
        old_file = os.path.join(folder, "events-2020-01-01.jsonl")
        with open(old_file, "w", encoding="utf-8") as handle:
            handle.write("{}\n")
        stamp = time.time() - 200 * 86400
        os.utime(old_file, (stamp, stamp))
        pruned = events.prune(root, days_keep=90)
        check("③ 过期事件被删", pruned.get("removed", 0) >= 1, pruned)
        check("③ 过期文件确实没了", not os.path.isfile(old_file))
    finally:
        shutil.rmtree(root, ignore_errors=True)

    # ⑦ A1：真实告警入口（SharedState.append_alert）-> 事件窗口 20 秒、severity 分档
    tmp2 = tempfile.mkdtemp(prefix="p6-alert-")
    try:
        from serial_bridge.state import SharedState
        state = SharedState(tmp2, "S2测试")
        state.append_alert({"rule": "版本不符", "reason": "规则命中", "notify": True})
        rows = events.listing(tmp2)
        alert_rows = [row for row in rows if row.get("from") == "rules"]
        check("⑦ 告警进了事件流", bool(alert_rows), rows)
        if alert_rows:
            one = alert_rows[0]
            width = float(one["t1"]) - float(one["t0"])
            check("⑦ 窗口是 ±10 秒（共 20 秒）", abs(width - 20.0) < 0.6, width)
            check("⑦ kind 是规则名", one["kind"] == "版本不符", one["kind"])
            check("⑦ notify=true -> severity warn", one["severity"] == "warn", one["severity"])
        state.append_alert({"rule": "参数错误", "reason": "不通知", "notify": False})
        rows2 = [row for row in events.listing(tmp2) if row.get("from") == "rules"]
        check("⑦ notify=false -> severity info",
              any(row["severity"] == "info" for row in rows2),
              [row.get("severity") for row in rows2])
    finally:
        shutil.rmtree(tmp2, ignore_errors=True)

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
