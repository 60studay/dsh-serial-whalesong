# -*- coding: utf-8 -*-
"""`bridge.py index`：建索引 / 回取 / 查询（chunks、fields、actions）。"""


def add_index_parser(sub):
    node = sub.add_parser("index", help="SQLite 索引：build / fetch / query / act")
    node.add_argument("--action", default="query",
                      choices=["build", "fetch", "query", "act"])
    node.add_argument("--channel", default="")
    node.add_argument("--chunk", type=int, default=0)
    node.add_argument("--kind", default="chunks")
    node.add_argument("--tag", default="")
    node.add_argument("--summary", default="")
    node.add_argument("--limit", type=int, default=50)
    node.add_argument("--from-ms", dest="from_ms", type=int, default=0)
    node.add_argument("--to-ms", dest="to_ms", type=int, default=0)
    node.add_argument("--with-fields", dest="with_fields", action="store_true")
    return node


def cmd_index(paths, args):
    from . import cli_base, index

    action = str(getattr(args, "action", "query"))
    if action == "build":
        return cli_base._ok(index.build(paths, str(getattr(args, "channel", "") or ""),
                                        with_fields=bool(getattr(args, "with_fields", False))))
    if action == "fetch":
        try:
            data = index.fetch(paths, int(getattr(args, "chunk", 0) or 0))
        except ValueError as exc:
            # 校验失败必须让**外层** ok=false，否则调用方以为成功了
            from .errors import BridgeError
            return cli_base._fail(BridgeError(
                "index_mismatch", str(exc),
                hint=["索引坏了：index --action build 重建一次"]))
        return cli_base._ok({"chunk": int(getattr(args, "chunk", 0) or 0),
                             "bytes": len(data),
                             "head": data[:80].decode("utf-8", "replace")})
    if action == "act":
        index.act(paths, str(getattr(args, "kind", "mark")),
                  str(getattr(args, "summary", "") or ""))
        return cli_base._ok({"recorded": True})
    return cli_base._ok({"rows": index.query(
        paths, kind=str(getattr(args, "kind", "chunks")),
        channel=str(getattr(args, "channel", "") or ""),
        tag=str(getattr(args, "tag", "") or ""),
        from_ms=int(getattr(args, "from_ms", 0) or 0),
        to_ms=int(getattr(args, "to_ms", 0) or 0),
        limit=int(getattr(args, "limit", 50) or 50))})
