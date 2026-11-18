# -*- coding: utf-8 -*-
"""`bridge.py prune`：手动跑一次清理 / 看占用 / 改上限。"""


def add_prune_parser(sub):
    parser = sub.add_parser("prune", help="存储清理：run / usage / set")
    parser.add_argument("--action", default="run", choices=["run", "usage", "set"])
    parser.add_argument("--set", action="append", metavar="KEY=VALUE",
                        help="例如 capture_max_mb=50")
    return parser


def cmd_prune(paths, args):
    from . import cli_base, retention, uiprefs

    root = paths["runtime_root"]
    action = str(getattr(args, "action", "run"))
    if action == "usage":
        return cli_base._ok({"usage": retention.usage(root),
                             "settings": retention.settings(paths)})
    if action == "set":
        changed = {}
        for item in getattr(args, "set", None) or []:
            if "=" not in item:
                continue
            key, value = item.split("=", 1)
            key = key.strip()
            if key not in retention.DEFAULTS:
                continue
            try:
                number = int(float(value))
            except ValueError:
                continue
            changed["retention_" + key] = number
        if changed:
            uiprefs.write_prefs(paths, changed)
        return cli_base._ok({"changed": changed, "settings": retention.settings(paths)})
    result = retention.run(root)
    result["usage"] = retention.usage(root)
    return cli_base._ok(result)
