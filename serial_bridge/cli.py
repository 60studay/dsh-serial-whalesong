"""命令行入口：index.js 只跟这一层说话。
约定：
- stdout 永远是一行 JSON（``{"ok": true, "data": ...}`` 或 ``{"ok": false, "error": {...}}``）
- 失败时 **不打印 Python 堆栈**，退出码 1
- 所有设备知识来自场景config，这里只有通用逻辑
子命令（与 index.js 的工具一一对应）：
    scan                         列出串口 + 场景          → cli_query
    info   --scene S             场景参数 + 协议档案       → cli_query
    send   --scene S --command C [--as human|ai] [--auto] → 本文件（三级降级链）
    read   --scene S [--lines N] 读日志尾部               → cli_query
    status --scene S             控制权状态 + 最近告警     → cli_query
    control --scene S --action   切控制权                → cli_query
    watch  --scene S --action start|stop|status [--set k=v] → 本文件
    daemon --scene S --action start|stop|status          → 本文件
    web    --scene S [--port P] [--mode light|watch]     → cli_web
    webctl --action open|status|close|reap               → cli_web
    prefs  [--set KEY=VALUE]                             → cli_web
1.19 拆分说明：这个文件原来 751 行，塞了"输出格式 + 路径解析 + 11 个子命令 +
argparse 定义"四层。现在：
    cli_base.py   → 输出约定 / 路径规则 / 小工具（谁都要用，放这里避免循环 import）
    cli_query.py  → 五个"问一句答一句"的只读类命令
    cli_web.py    → 网页那组命令（web / webctl / prefs）
本文件只留**发送**与**入口**：`send` 的三级降级链（管家 → 网页 → 直接开串口）
是整个 CLI 里最容易出事的一段，留在入口旁边，改的时候一眼能看全。
对外引用不变：`from serial_bridge.cli import _paths / _default_scene / build_parser`
这类调用（bridge.py、daemon.py、selfcheck_*.py）照旧能用 —— 下面把名字 re-export 了。
"""
import argparse
import json
import io
import os
import sys
import time
import urllib.error
import urllib.request
from . import cli_query, cli_web
from . import cli_ask, cli_identify, cli_infer, cli_notes, cli_profile, cli_shadow
from . import io as serial_io
from . import session as session_mod
from . import push as push_mod
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
from . import cli_forward
from . import diag
from . import cli_clock, cli_kb, cli_prune, cli_listen, cli_silence
from . import cli_usage
from . import (cli_directory, cli_segments, cli_events, cli_tap, cli_raw, cli_poll, cli_ladder, cli_index, cli_stream, cli_help, cli_calc, cli_scenecheck)
from . import cli_misc
from .cli_base import (BASE, Logger, _coerce, _emit, _fail, _guard_refuse, _guard_stop, _ok, _paths,
                       _scene, default_log_root)
from .cli_web import _default_scene
from .swallow import swallow
from .errors import BridgeError
from .dangers import explain as danger_explain, matching as danger_match
from .cli_forward import (_ensure_session, _forward_to_web, _session_alive,
                          _session_http, _warn_page_not_seeing)
from .ports import resolve_port, same_model_ports
from .rules import RuleEngine
from .state import SharedState, _safe_name
__all__ = ["BASE", "Logger", "build_parser", "main", "default_log_root",
           "cmd_daemon", "cmd_send", "cmd_watch", "_coerce", "_emit", "_fail",
           "_ok", "_paths", "_scene"]
def cmd_scene_suggest(paths, args):
    from . import scene_suggest
    return scene_suggest.main(paths, args)
def cmd_scene_set(paths, args):
    """B65：改场景设置（白名单 + rev 乐观锁；冲突立刻返回，不等待）。"""
    from . import scene_set
    from .errors import BridgeError
    changes = {}
    for item in getattr(args, "sets", []) or []:
        if "=" not in str(item):
            return _fail(BridgeError("config", "参数要写成 key=value：%s" % (item,)))
        key, value = str(item).split("=", 1)
        changes[key.strip()] = value.strip()
    result = scene_set.apply(paths, args.scene, changes,
                             rev=getattr(args, "rev", None),
                             who=str(getattr(args, "who", "ai") or "ai"))
    if not result.get("ok"):
        if result.get("conflict"):
            return _ok(result)
        return _fail(BridgeError("config", (result.get("error") or {}).get("message") or "改配置失败"))
    return _ok(result)


def cmd_scene_enable(paths, args):
    """开放/关闭一个场景（A4）。默认不开放，用到才开放。"""
    from . import scene_gate
    on = not bool(getattr(args, "off", False))
    ok = scene_gate.enable(paths["runtime_root"], args.scene, on=on)
    return _ok({"scene": args.scene, "enabled": bool(ok and on),
                "all": scene_gate.enabled(paths["runtime_root"]),
                "note": ("已开放，可以用它发命令了" if on else "已关闭")})
def _prof(line):
    """SERIAL_BRIDGE_PROFILE=1 时把分段耗时打到 stderr（B49 用）。"""
    import os
    import sys
    if os.environ.get("SERIAL_BRIDGE_PROFILE"):
        sys.stderr.write("[profile-cli] %s\n" % line)
from .cli_send import cmd_send   # 纯搬运：实现见 cli_send.py

def cmd_daemon(paths, args):
    _guard_stop(paths, args, "stop the daemon")   # 值守期间不许收尾
    """管家：常驻持有连接的独立进程（start / stop / status）。
    start 是幂等的：已经在跑就返回现有 pid，不会起第二个。
    """
    from . import daemon as daemon_mod
    scene = _scene(paths, args.scene)
    port = int(args.port or daemon_mod.DEFAULT_PORT)
    idle = int(args.idle or daemon_mod.DEFAULT_IDLE_S)
    action = args.action
    if action == "start":
        status = daemon_mod.ensure_started(paths, scene.name, port=port, idle_s=idle)
        current = status.get("status") if isinstance(status, dict) else None
        return _ok({
            "running": True,
            "pid": (current or {}).get("pid") or status.get("pid"),
            "url": status.get("url"),
            "port": (current or status).get("port") or "",
            "control": (current or status).get("control") or "",
            "note": "管家已启动，占用 %s，期间串口助手打不开；空闲 %d 秒自动释放"
                    % ((current or status).get("port") or "串口",
                       (current or status).get("idle_timeout_s") or idle),
            "transport": (current or status).get("transport"),
        })
    if action == "stop":
        return _ok(daemon_mod.stop(paths, scene.name))
    status = daemon_mod.running(paths, scene.name)
    if not status:
        return _ok({"running": False, "scene": scene.name})
    return _ok(status)
def build_parser():
    parser = argparse.ArgumentParser(description="DSH Whalesong（鲸歌）v2")
    sub = parser.add_subparsers(dest="action_name")
    cli_query.add_parsers(sub)
    loop = sub.add_parser("loopback")
    loop.add_argument("--from", dest="from_com", required=True, help="写入的口，例如 COM10"); loop.add_argument("--to", dest="to_com", required=True, help="读取的口，例如 COM7")
    loop.add_argument("--data", required=True, help="要写出去的文本"); loop.add_argument("--expect", default="", help="期望从 --to 读到什么（可选，用于判定）")
    loop.add_argument("--baud", type=int, default=115200); loop.add_argument("--timeout-ms", type=int, default=1500)
    loop.add_argument("--newline", default="\\r\\n", help="写入时追加的换行（默认 CRLF）"); loop.add_argument("--scene", default="", help="只用于日志目录与页面归属（可选）")
    close = sub.add_parser("close")
    close.add_argument("--by", default="", help="值守期间：human = 人自己点/自己敲，放行"); close.add_argument("--com", default="", help="要释放哪个口的会话；省略=全部")
    probe_cmd = sub.add_parser("probe-novel", help="陌生设备探测（默认只静听）")
    probe_cmd.add_argument("--com", required=True); probe_cmd.add_argument("--seconds", type=float, default=3.0)
    probe_cmd.add_argument("--i-know-the-risk", dest="i_know_the_risk",
                           action="store_true",
                           help="允许发只读探针（AT/V/ABCD/AA55）；不发config类命令")
    probe_cmd.set_defaults(func=cli_misc.cmd_probe_novel)
    update = sub.add_parser("scene-update", help="改场景：命令表增删改 / 追加说明")
    update.add_argument("--scene", required=True); update.add_argument("--command-set", dest="command_set", default="")
    update.add_argument("--command-upsert", dest="command_upsert", default=""); update.add_argument("--command-delete", dest="command_delete", default="")
    update.add_argument("--protocol-append", dest="protocol_append", default=""); update.add_argument("--note", default="")
    update.set_defaults(func=cli_misc.cmd_scene_update)
    delete = sub.add_parser("scene-delete", help="删场景（示例要 --force；user 进 .trash）")
    delete.add_argument("--scene", required=True); delete.add_argument("--force", action="store_true")
    delete.set_defaults(func=cli_misc.cmd_scene_delete)
    pname = sub.add_parser("port-name", help="给 USB 位置起名（别名），或列出已有别名")
    pname.add_argument("--location", default=""); pname.add_argument("--name", default="")
    pname.set_defaults(func=cli_misc.cmd_port_name)
    create = sub.add_parser("scene-create", help="新建一个场景（AI/用户都能用）")
    create.add_argument("--scene", required=True); create.add_argument("--baud", type=int, required=True)
    create.add_argument("--com", default=""); create.add_argument("--match", default=""); create.add_argument("--match-location", dest="match_location", default="")
    create.add_argument("--protocol", default=""); create.add_argument("--source", default=""); create.add_argument("--prompt", default="")
    create.add_argument("--extra-polls", dest="extra_polls", default="", help="主动补采配置（JSON 数组）")
    create.add_argument("--newline", default="\r\n"); create.add_argument("--actor", default="human"); create.add_argument("--overwrite", action="store_true"); create.add_argument("--force-sample", dest="force_sample", action="store_true")
    create.add_argument("--purpose", default="", help="用途（只记录）"); create.add_argument("--trim", default="", help="压缩（只存）"); create.add_argument("--fast-lane", default="auto", choices=["auto", "on", "off"])
    create.set_defaults(func=cli_misc.cmd_scene_create)
    sug = sub.add_parser("scene-suggest", help="S3：问不问建场景 / 记住'别建'")
    sug.add_argument("--name", required=True); sug.add_argument("--decline", action="store_true")
    sug.set_defaults(func=cmd_scene_suggest)
    gate = sub.add_parser("scene-enable", help="开放/关闭一个场景（默认不开放）")
    gate.add_argument("--scene", required=True)
    gate.add_argument("--off", action="store_true")
    gate.set_defaults(func=cmd_scene_enable)
    sset = sub.add_parser("scene-set", help="B65：改场景设置（白名单 + rev 乐观锁）")
    sset.add_argument("--scene", required=True)
    sset.add_argument("--set", action="append", default=[], dest="sets",
                      help="key=value，可重复")
    sset.add_argument("--rev", type=int, help="读到的 rev（不符则冲突返回）")
    sset.add_argument("--who", default="ai", choices=["ai", "human"])
    sset.set_defaults(func=cmd_scene_set)
    say = sub.add_parser("say", help="AI 对人说一句（绝不走串口）")
    say.add_argument("--scene", required=True)
    say.add_argument("--text", required=True)
    say.add_argument("--need", default="info",
                     choices=["info", "action"],
                     help='action = 需要人动手（页面会响、高亮、等「已完成」）')
    say.set_defaults(func=cli_misc.cmd_say)
    notes_cmd = sub.add_parser("notes", help="读人说的话（1.100）")
    notes_cmd.add_argument("--scene", required=True)
    notes_cmd.add_argument("--since", type=int, default=0)
    notes_cmd.add_argument("--target", default="")
    notes_cmd.add_argument("--source", default="", help="留言来源（cli/tool/script）")
    notes_cmd.add_argument("--all", action="store_true",
                           help="读全部历史（默认只回未读；每条正文截到 200 字）")
    notes_cmd.set_defaults(func=cli_notes.cmd_notes)
    send = sub.add_parser("send")
    send.add_argument("--scene", default="",
                      help="场景名；**可省** —— 只给 --com 也能发（1.35）")
    send.add_argument("--com", default="", help="临时指定串口，不写回config（1.38）")
    send.add_argument("--baud", type=int, default=0, help="临时指定波特率，不写回config（1.38）")
    send.add_argument("--command", default="")   # N14：--hex 时可不给
    send.add_argument("--hex", default="",
                      help="按字节发（如 \"AB CD 0D 0A\"），不补换行")
    send.add_argument("--as", dest="actor", default="human", choices=["human", "ai"])
    send.add_argument("--auto", action="store_true", help="按自动命令处理，强制白名单检查")
    send.add_argument("--location", default="",
                      help="按 USB 位置定位（如 1-9，插拔不变）")
    send.add_argument("--where", default="",
                      help="按**别名**定位（如 示例设备线）；口号请用 --com")
    send.add_argument("--name", default="",
                      help="配合 --location：给这个位置起名（别名）")
    send.add_argument("--send-budget", dest="send_budget", type=float, default=0.0,
                      help="单次发送总预算（秒，默认 3.0；超时立刻报 deadline_exceeded）")
    send.add_argument("--retry-once", dest="retry_once", action="store_true",
                      help="回包为空/污染时重发一次（默认关；危险命令永不重发）")
    send.add_argument("--auto-baud", action="store_true",
                      help="依次试 BAUD_CHOICES，用第一条有回显的档位发这条命令")
    send.add_argument("--yes", action="store_true", help="确认发送场景里标记为 dangerous_commands 的命令")
    send.add_argument("--keep-ms", dest="keep_ms", type=int, default=0,
                      help="发完保持会话多少毫秒（默认取偏好 session_keep_ms=3000）")
    send.add_argument("--hold", action="store_true",
                      help="保持串口打开，供后续调用复用（会话）；空闲 60 秒自动释放")
    send.add_argument("--idle", type=float, default=60.0, help="会话空闲多少秒释放（默认 60）")
    send.add_argument("--no-wait", action="store_true", help="发完立刻返回，不等回显（批量下命令用）")
    wait = sub.add_parser("wait"); wait.add_argument("--scene", default="")
    wait.add_argument("--timeout-ms", type=int, default=30000)
    guard = sub.add_parser("guard")
    guard.add_argument("--action", default="status", choices=["start", "stop", "status", "defer", "deferred", "clear-deferred", "tick"])
    guard.add_argument("--minutes", type=int, default=0)
    guard.add_argument("--scene", default="", help="留空 = 唯一的场景")
    guard.add_argument("--by", default="ai")
    guard.add_argument("--note", default="", help="defer：值守结束后要办的活")
    cli_misc.add_pipeline_parser(sub); cli_misc.add_raw_parser(sub); cli_misc.add_capture_parser(sub); cli_misc.add_trend_parser(sub); cli_shadow.add_shadow_parser(sub); cli_infer.add_infer_parser(sub); cli_profile.add_profile_parser(sub); cli_identify.add_identify_parser(sub); cli_ask.add_ask_parser(sub) ; cli_clock.add_clock_parser(sub); cli_kb.add_kb_parser(sub); cli_prune.add_prune_parser(sub); cli_listen.add_listen_parser(sub); cli_silence.add_silence_parser(sub); cli_directory.add_directory_parser(sub); cli_segments.add_segments_parser(sub); cli_events.add_events_parser(sub); cli_tap.add_tap_parser(sub); cli_poll.add_poll_parser(sub); cli_ladder.add_ladder_parser(sub); cli_index.add_index_parser(sub); cli_stream.add_stream_parsers(sub); cli_help.add_help_parser(sub); cli_calc.add_calc_parser(sub); cli_scenecheck.add_scenecheck_parser(sub)
    watch = sub.add_parser("watch")
    watch.add_argument("--scene", required=True)
    watch.add_argument("--action", default="status", choices=["start", "stop", "status"])
    watch.add_argument("--set", action="append", metavar="KEY=VALUE")
    daemon = sub.add_parser("daemon")
    daemon.add_argument("--scene", required=True)
    daemon.add_argument("--action", default="status", choices=["start", "stop", "status"])
    daemon.add_argument("--port", type=int, default=0)
    daemon.add_argument("--idle", type=int, default=0, help="空闲多少秒自动退出")
    cli_web.add_parsers(sub)
    usage_cmd = sub.add_parser("usage", help="工具使用报告（人读；--json 机器读）")
    usage_cmd.add_argument("--json", action="store_true")
    usage_cmd.add_argument("--exclude-cwd", dest="exclude_cwd", default="",
                           help="排除某个工作目录（如 D:\\work）后再统计")
    usage_cmd.add_argument("--exclude-title", dest="exclude_title", default="",
                           help="按标题/场景名关键字排除（近似：用 cwd + scene 匹配）")
    usage_cmd.set_defaults(func=cli_usage.cmd_usage)
    return parser
def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.action_name:
        parser.print_help()
        return 1
    paths = _paths()
    try:
        from . import port_state
        port_state.ensure_fresh(paths["runtime_root"], paths)
    except Exception as exc:  swallow("cli.py:653", exc)
    handler = {
        "scan": cli_query.cmd_scan,
        "info": cli_query.cmd_info,
        "send": cmd_send,
        "loopback": cli_misc.cmd_loopback,
        "close": cli_misc.cmd_close,
        "read": cli_query.cmd_read,
        "status": cli_query.cmd_status,
        "control": cli_query.cmd_control,
        "wait": cli_misc.cmd_wait,
        "guard": cli_misc.cmd_guard,
        "pipeline": cli_misc.cmd_pipeline, "raw": cli_raw.cmd_raw, "capture": cli_misc.cmd_capture, "trend": cli_misc.cmd_trend, "shadow": cli_shadow.cmd_shadow, "infer": cli_infer.cmd_infer, "profile": cli_profile.cmd_profile, "identify": cli_identify.cmd_identify, "ask": cli_ask.cmd_ask,
        "watch": cli_misc.cmd_watch,
        "web": cli_web.cmd_web,
        "daemon": cmd_daemon,
        "webctl": cli_web.cmd_webctl,
        "prefs": cli_web.cmd_prefs,
        "say": cli_misc.cmd_say,
        "scene-enable": cmd_scene_enable,
        "scene-set": cmd_scene_set,
        "scene-suggest": cmd_scene_suggest,
        "port-name": cli_misc.cmd_port_name,
        "scene-create": cli_misc.cmd_scene_create,
        "scene-update": cli_misc.cmd_scene_update,
        "scene-delete": cli_misc.cmd_scene_delete,
        "probe-novel": cli_misc.cmd_probe_novel,
        "notes": cli_notes.cmd_notes, "clock": cli_clock.cmd_clock, "kb": cli_kb.cmd_kb,
        "prune": cli_prune.cmd_prune, "listen": cli_listen.cmd_listen, "silence": cli_silence.cmd_silence,
        "usage": cli_usage.cmd_usage, "directory": cli_directory.cmd_directory, "segments": cli_segments.cmd_segments, "events": cli_events.cmd_events, "tap": cli_tap.cmd_tap, "poll": cli_poll.cmd_poll, "ladder": cli_ladder.cmd_ladder, "index": cli_index.cmd_index, "live": cli_stream._cmd_live, "seq": cli_stream._cmd_seq, "window": cli_stream._cmd_window, "help": cli_help.cmd_help, "calc": cli_calc.cmd_calc, "scene-check": cli_scenecheck.cmd_scenecheck, "diff": cli_stream._cmd_diff, "tap": cli_tap.cmd_tap,
    }[args.action_name]
    try:
        return handler(paths, args)
    except BridgeError as exc:
        return _fail(exc)
    except KeyboardInterrupt:
        return _fail(BridgeError("internal", "interrupted"))
    except Exception as exc:  # 兜底：绝不把堆栈漏给插件层
        return _fail(BridgeError(
            "internal",
            "鲸歌内部错误。",
            hint=["report this message together with the detail below"],
            detail="%s: %s" % (type(exc).__name__, exc),
        ))
if __name__ == "__main__":
    import sys
    sys.exit(main())