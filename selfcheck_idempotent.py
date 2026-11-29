# -*- coding: utf-8 -*-
"""21:10 判据：decorate 幂等（只压一次、只写一个 window 文件）+ 新写入不出现 source=human。"""
import io
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import notes, pipeline, profile, uiprefs  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="idem-")
    paths = {"runtime_root": root, "protocol_root": os.path.join(root, "protocols"),
             "protocol_roots": [os.path.join(root, "protocols")]}
    try:
        # B41：用临时 runtime，别改用户全局偏好（paths 已经是临时根，只需写偏好）
        uiprefs.write_prefs(paths, {"pipeline_mode": "processed"})
        folder = os.path.join(paths["protocol_root"], "幂等场")
        os.makedirs(folder, exist_ok=True)
        profile._write(profile.profile_path(folder), {
            "profile_version": 2, "status": "confirmed",
            "splitter": {"mode": "lines", "sep": "\r\n"},
            "frames": [{"match": {"tag": "$M"},
                        "fields": [{"index": 1, "name": "a"}, {"index": 3, "name": "v"}]}],
            "confirmed": {"by": "human", "at": "x"}})

        payload = {"scene": "幂等场", "port": "COM7",
                   "response": "".join("$M,-1,15,%d\r\n" % v for v in (-1300, -1290)),
                   "bytes": 40}
        first = pipeline.decorate(payload, paths, "幂等场")
        check("① 第一次有 pipeline", first.get("pipeline") == "processed", first.get("pipeline"))
        parse1 = (first.get("view") or {}).get("parse")
        check("① 第一次 parse 不是 no-match", parse1 != "no-match", parse1)

        second = pipeline.decorate(first, paths, "幂等场")
        check("② 第二次原样返回（同一对象）", second is first or second == first, type(second))
        check("② parse 没被改成 no-match",
              (second.get("view") or {}).get("parse") == parse1,
              (second.get("view") or {}).get("parse"))

        # window 目录只应有一个文件，且内容是原文（不是摘要）
        window = os.path.join(root, "window")
        files = sorted(os.listdir(window)) if os.path.isdir(window) else []
        check("③ 只写一个 window 文件", len(files) == 1, files)
        if files:
            body = io.open(os.path.join(window, files[0]), encoding="utf-8").read()
            check("③ window 里是原文", "$M,-1,15,-1300" in body, body[:60])

        # ④ 新写入不许出现 source=human；旧记录读出来映射 page-user
        rec = notes.append(root, "幂等场", "CLI 打的", actor="human", target="ai", source="cli")
        check("④ CLI 写入 source=cli", rec.get("source") == "cli", rec.get("source"))
        legacy = notes.append(root, "幂等场", "旧值", actor="human", target="ai", source="human")
        check("④ 旧值 human 收敛成 page-user", legacy.get("source") == "page-user",
              legacy.get("source"))
        bad = [r for r in notes.listing(root, "幂等场")
               if str(r.get("source") or "") == "human"]
        check("④ listing 里没有 human", not bad, bad[:1])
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
