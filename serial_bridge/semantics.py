# -*- coding: utf-8 -*-
"""W3：多种返回共存 + 同 tag 多含义（mode_after/mode_before）+ 未知帧兜底。

规则：
  · 多条帧规格共存，按顺序匹配
  · 同一 tag 多含义：规格可带 mode_after / mode_before（按**最近一次发出的命令**决定）
  · 未知帧不丢：原文可见、不进统计、登记 pending_semantics（样本 + 首次出现时间 + 次数）
  · 升类型：给 pending 里那条补上合法 type 后重解析 -> 进统计、pending 消失
"""
import time

from . import frames


def _now():
    return round(time.time(), 3)


class Semantics:
    """一个场景的帧语义表 + 未知帧登记簿。"""

    def __init__(self, specs=None):
        self.specs = [frames.validate(spec) for spec in (specs or [])]
        self.pending = {}
        self.last_command = ""
        self.history = []

    # ── 命令上下文（mode_after / mode_before 用）──────
    def note_command(self, command):
        command = str(command or "").strip()
        if command:
            self.last_command = command
            self.history.append({"command": command, "at": _now()})

    def _mode_ok(self, spec):
        after = list(spec.get("mode_after") or [])
        before = list(spec.get("mode_before") or [])
        if after and self.last_command not in after:
            return False
        if before and self.last_command in before:
            return False
        return True

    # ── 解析 ────────────────────────────────────────
    def parse(self, line):
        for spec in self.specs:
            if not self._mode_ok(spec):
                continue
            got = frames.parse_line(line, spec)
            if not got:
                continue
            names = [str(f.get("name") or "f%d" % (i + 1))
                     for i, f in enumerate(spec.get("fields") or [])]
            fields = {}
            for index, value in enumerate(got["values"]):
                key = names[index] if index < len(names) else "f%d" % (index + 1)
                fields[key] = value
            tag_shown = got["tag"]
            return {"matched": True, "tag": tag_shown, "ch": got["ch"],
                    "values": got["values"],
                    "spec": "%s/%s" % (tag_shown or "?", spec.get("type") or "raw"),
                    "fields": fields,
                    "type": spec.get("type") or "raw",
                    "shape": spec.get("shape") or "numbers", "raw": str(line).strip()}
        text = str(line).strip()
        if text:
            self._register(text)
        return {"matched": False, "raw": text}

    def _register(self, text):
        cell = self.pending.get(text)
        if cell:
            cell["count"] += 1
        else:
            self.pending[text] = {"sample": text, "first_seen": _now(), "count": 1,
                                 "hint": "给这条补一个合法 type 就能进统计"}

    def parse_many(self, lines):
        known, unknown = [], []
        for line in lines or []:
            got = self.parse(line)
            (known if got["matched"] else unknown).append(got)
        return {"known": known, "unknown": unknown,
                "pending": list(self.pending.values())}

    # ── 升类型 ───────────────────────────────────────
    def upgrade(self, sample, type_name, shape="numbers", tag="?", fields=None,
                mode_after=""):
        spec = {"type": type_name, "shape": shape,
                "match": {"tag_re": "^\\s*([A-Za-z][A-Za-z0-9]{0,7})", "tag": tag},
                "fields": fields or []}
        if mode_after:
            spec["mode_after"] = mode_after
        self.specs.append(frames.validate(spec))
        self.pending.pop(str(sample).strip(), None)
        return self.specs[-1]

    def report(self):
        return {"specs": len(self.specs), "pending": list(self.pending.values()),
                "last_command": self.last_command}
