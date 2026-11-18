# -*- coding: utf-8 -*-
"""F3 接线：`bridge.py kb --query ...`（参数与实现都放这里，cli.py 只加两行）。"""
import os


def add_kb_parser(sub):
    parser = sub.add_parser("kb", help="在仓库文档里检索关键词（只读）")
    parser.add_argument("--query", required=True)
    parser.add_argument("--limit", type=int, default=8)
    return parser


def repo_root_of(paths):
    """从 runtime_root（通常是 <repo>/logs/.runtime）推到仓库根。"""
    root = str(paths.get("runtime_root") or "").strip()
    for _ in range(3):
        parent = os.path.dirname(root)
        if not parent or parent == root:
            break
        root = parent
        if os.path.isdir(os.path.join(root, "serial_bridge")):
            return root
    return os.path.dirname(os.path.dirname(str(paths.get("runtime_root") or "")))


def cmd_kb(paths, args):
    from . import cli_base, kb
    root = repo_root_of(paths)
    hits = kb.search(root, str(args.query), limit=int(args.limit))
    return cli_base._ok({"query": args.query, "root": root,
                         "count": len(hits), "hits": hits})
