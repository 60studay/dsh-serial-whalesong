# -*- coding: utf-8 -*-
"""`bridge.py tap`：全保真采集（旧）+ 只读旁观缓冲（T3）。

两种用法：
  bridge.py tap --scene X                    全保真采集：打开串口读 N 秒（旧行为）
  bridge.py tap --scene X --since-seq 0      只读 state/tap-X.jsonl，不打开串口、不发命令
"""


def add_tap_parser(sub):
    node = sub.add_parser("tap", help="全保真采集；加 --since-seq/--read 则只读旁观缓冲（不占口）")
    node.add_argument("--scene", default="")
    node.add_argument("--com", default="")
    node.add_argument("--baud", type=int, default=0)
    node.add_argument("--seconds", type=float, default=10)
    node.add_argument("--out", default="", help="相对 runtime 根的路径；不传就写到 tap/ 下")
    node.add_argument("--since-seq", type=int, default=None,
                      help="只读旁观缓冲：从这个行号之后取（不打开串口）")
    node.add_argument("--read", action="store_true", help="同 --since-seq 0：只读旁观缓冲")
    node.add_argument("--limit", type=int, default=200, help="一次最多返回多少行（默认 200）")
    return node


def cmd_tap(paths, args):
    from . import cli_base, cli_forward, tap, tapbuf
    from .config import load_scene

    scene_name = str(getattr(args, "scene", "") or "").strip()

    # T3：只读旁观 —— 用户动车时 AI 用这条，绝不碰串口
    if getattr(args, "since_seq", None) is not None or getattr(args, "read", False):
        if not scene_name:
            return cli_base._fail({"kind": "config",
                                   "message": "要指定 --scene，读哪个场景的旁观缓冲"})
        since = getattr(args, "since_seq", None)
        result = tapbuf.read(paths["runtime_root"], scene_name,
                             since_seq=0 if since is None else int(since),
                             limit=int(getattr(args, "limit", 200) or 200))
        result["readonly"] = True
        result["note"] = "只读旁观缓冲：没有打开串口、没有发任何命令"
        return cli_base._ok(result)

    scene = load_scene(paths["common_config"], paths["protocol_root"], scene_name) if scene_name else None
    cfg = dict(scene.cfg) if scene else {}
    if getattr(args, "com", ""):
        cfg["com"] = str(args.com)
        cfg["_override_com"] = str(args.com)
    if getattr(args, "baud", 0):
        cfg["baud"] = int(args.baud)
    resolved = cli_forward.resolve_or_ask(paths, scene_name, cfg) if scene else None
    if not resolved:
        return cli_base._ok({"error": "没有可用的串口（先 serial_list）"})
    result = tap.run(paths, cfg, resolved["device"],
                     seconds=float(getattr(args, "seconds", 10) or 10),
                     out_path=str(getattr(args, "out", "") or ""), by="cli")
    return cli_base._ok(result)
