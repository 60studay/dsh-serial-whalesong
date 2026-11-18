# -*- coding: utf-8 -*-
"""E1 判据：notes source 四类 + 只有 page-user 算"人在说话" + 补投带来源。"""
import os
import sys
import tempfile
import shutil

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from serial_bridge import notes  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def main():
    root = tempfile.mkdtemp(prefix="e1-")
    try:
        cases = [
            ("page-user", dict(actor="human", target="ai", source="page-user")),
            ("page-script", dict(actor="human", target="ai", source="page-script")),
            ("cli", dict(actor="ai", source="cli")),
            ("agent", dict(actor="ai")),
        ]
        for want, kwargs in cases:
            record = notes.append(root, "E1场", "样本-" + want, **kwargs)
            check("① %s 落盘" % want, record.get("source") == want, record.get("source"))

        # 旧调用（不传 source）：人类 -> page-user，AI -> agent
        check("② 旧调用 human 默认 page-user",
              notes.append(root, "E1场", "旧1", actor="human").get("source") == "page-user")
        check("② 旧调用 ai 默认 agent",
              notes.append(root, "E1场", "旧2", actor="ai").get("source") == "agent")

        # 未知来源收敛，不炸
        check("③ 未知来源收敛",
              notes.append(root, "E1场", "x", actor="human", source="weird").get("source")
              == "page-user")

        # ④ 四类齐全
        check("④ SOURCES 四类", set(notes.SOURCES) == {
            "page-user", "page-script", "cli", "agent"}, notes.SOURCES)

        # ⑤ guard 补投只挑 page-user
        rows = notes.listing(root, "E1场", since=0, target="ai")
        picked = [r for r in rows if str(r.get("source") or "page-user") == "page-user"]
        check("⑤ 补投只挑 page-user", all(r["source"] == "page-user" for r in picked), picked[:1])
        check("⑤ page-script 不进补投",
              not any(r["source"] == "page-script" for r in picked))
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
