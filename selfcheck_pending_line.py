# -*- coding: utf-8 -*-
"""D2b 判据：末尾残行不算帧 + 下一批拼接回来（对面 2026-11-18 17:10）。"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import pipeline, profile, uiprefs  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="d2b-")
    paths = {"runtime_root": root, "protocol_root": os.path.join(root, "protocols"),
             "protocol_roots": [os.path.join(root, "protocols")]}
    try:
        uiprefs.write_prefs(paths, {"pipeline_mode": "processed"})
        folder = os.path.join(paths["protocol_root"], "D2b场")
        os.makedirs(folder, exist_ok=True)
        profile._write(profile.profile_path(folder), {
            "profile_version": 2, "status": "confirmed",
            "splitter": {"mode": "lines", "sep": "\r\n"},
            "frames": [{"match": {"tag": "$M"},
                        "fields": [{"index": 1, "name": "a"}, {"index": 3, "name": "v"}]}],
            "confirmed": {"by": "human", "at": "x"}})

        full = "".join("$M,-1,15,%d\r\n" % v for v in (-1329, -1310, -1300))
        cut = full + "$M,-1,15,-1"          # 末尾残行（没有 CRLF）

        # ① 截断样本：只统计完整行，pending_lines=1，末值不得变成 -1
        got = pipeline.decorate({"scene": "D2b场", "port": "COM7", "response": cut,
                                 "bytes": len(cut)}, paths, "D2b场")
        view = got.get("view") or {}
        text = got.get("response") or ""
        check("① pending_lines=1", view.get("pending_lines") == 1, view.get("pending_lines"))
        # 残行 "$M,-1,15,-1" 若被当完整帧，v 会变成 -1329→-1（假突变）
        # 10:10：抖动指标把"首→末"改成"单调 a→b"或"抖 min~max"，断言改成看趋势
        check("① v 末值是 -1300 不是 -1", "-1300" in text and "-1 恒" not in text, text)
        got2 = pipeline.decorate({"scene": "D2b场", "port": "COM7", "response": full,
                                  "bytes": len(full)}, paths, "D2b场")
        view2 = got2.get("view") or {}
        check("② 完整样本 pending=0", view2.get("pending_lines") == 0, view2.get("pending_lines"))
        check("② 完整样本有字段", "v" in (got2.get("response") or ""), got2.get("response"))

        # ③ 下一批只发剩下那半行 -> 与上一批残行拼成完整帧
        tail = "$M,-1,15,-1"
        # 先制造一个残行（不同通道，避免和上面互相干扰）
        first = {"scene": "D2b场", "port": "COM11", "response": tail, "bytes": len(tail)}
        got3 = pipeline.decorate(first, paths, "D2b场")
        check("③ 只有残行时 pending=1", (got3.get("view") or {}).get("pending_lines") == 1,
              (got3.get("view") or {}).get("pending_lines"))
        second = {"scene": "D2b场", "port": "COM11", "response": "5\r\n", "bytes": 3}
        got4 = pipeline.decorate(second, paths, "D2b场")
        body4 = got4.get("response") or ""
        check("③ 拼接后 pending=0", (got4.get("view") or {}).get("pending_lines") == 0,
              (got4.get("view") or {}).get("pending_lines"))
        check("③ 拼回完整帧 -15", "-15" in body4, body4)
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
