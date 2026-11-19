# -*- coding: utf-8 -*-
"""今日单子第 5 条判据：10 秒目录。

① 每个桶有 bytes/lines/first_tag/last_tag/error_words/max_gap_ms/source
② 错误词能数出来（ERROR/FAIL/错误）
③ 被动段进桶时 source=passive（与 active 同桶 -> mixed）
④ 空档桶 source=silence / listen_gap
⑤ 桶宽可调（--bucket-s 5 -> 5 秒）
"""
import io
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import capture, directory, silence  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="dir-")
    paths = {"runtime_root": root, "log_root": root}
    try:
        # capture 默认关（隐私优先）：测试前先打开，否则 record 直接返回 0
        from serial_bridge import uiprefs
        uiprefs.write_prefs(paths, {"capture_enabled": True})
        capture.record(paths, "COM7", b"$P,1,2\r\n$P,3,4\r\n")
        time.sleep(0.05)
        capture.record(paths, "COM7", b"ERROR: motor stall\r\n$M,1,2\r\n")
        # 被动段（索引 + 区间）
        cap = os.path.join(root, "capture")
        os.makedirs(cap, exist_ok=True)
        import io as _io
        import json as _json
        now = time.time()
        with _io.open(os.path.join(cap, "_passive.jsonl"), "a", encoding="utf-8") as handle:
            for index in range(5):
                handle.write(_json.dumps({"channel": "COM7", "ts": now - index,
                                          "bytes": 100}) + "\n")
        # 空档
        silence.append(root, now - 30, now - 20, "silence", "COM7")
        silence.append(root, now - 20, now - 10, "listen_gap", "COM7")

        got = directory.build(paths, "COM7", 0, 0, 10000)
        buckets = got["buckets"]
        check("① 有桶", len(buckets) >= 1, len(buckets))
        first = buckets[0]
        for key in ("t0", "t1", "bytes", "lines", "first_tag", "last_tag",
                    "error_words", "max_gap_ms", "source"):
            check("① 字段 %s" % key, key in first, list(first))
        check("① 首 tag 抓到了", any(b["first_tag"] == "$P" for b in buckets),
              [b["first_tag"] for b in buckets])
        check("② 错误词数出来", sum(b["error_words"] for b in buckets) >= 1,
              [b["error_words"] for b in buckets])
        check("③ 被动段有桶", any(b["source"] in ("passive", "mixed") for b in buckets),
              [b["source"] for b in buckets])
        check("④ 空档桶有 silence", any(b["source"] == "silence" for b in buckets),
              [b["source"] for b in buckets])
        check("④ 空档桶有 listen_gap", any(b["source"] == "listen_gap" for b in buckets),
              [b["source"] for b in buckets])

        five = directory.build(paths, "COM7", 0, 0, 5000)
        check("⑤ 桶宽可调", five["bucket_ms"] == 5000, five["bucket_ms"])
        check("⑤ 计数结构在", "bytes" in five["counts"] and "lines" in five["counts"],
              five["counts"])

        # ⑥ 缓存：第一次算完要落盘；第二次查同一区间要命中
        stats1 = got.get("stats") or {}
        check("⑥ 第一次算过就写盘", int(stats1.get("written") or 0) > 0, stats1)
        cachedir = os.path.join(root, "index")
        check("⑥ 缓存目录建出来", os.path.isdir(cachedir))
        files = os.listdir(cachedir) if os.path.isdir(cachedir) else []
        check("⑥ 缓存文件名 <channel>-<date>.jsonl",
              any(name.startswith("COM7-") and name.endswith(".jsonl") for name in files),
              files)

        again = directory.build(paths, "COM7", 0, 0, 10000)
        stats2 = again.get("stats") or {}
        check("⑥ 第二次命中缓存", int(stats2.get("cached") or 0) > 0, stats2)

        # ⑦ 90 天前的缓存会被清掉
        import time as _t
        old_path = os.path.join(cachedir, "COM7-2020-01-01.jsonl")
        io.open(old_path, "w", encoding="utf-8").write("{}\n")
        _t_old = _t.time() - 200 * 86400
        os.utime(old_path, (_t_old, _t_old))
        pruned = directory.prune_cache(paths, days=90)
        check("⑦ 过期缓存被清理", pruned.get("removed", 0) >= 1, pruned)
        check("⑦ 过期文件确实没了", not os.path.isfile(old_path))
    finally:
        shutil.rmtree(root, ignore_errors=True)

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
