# -*- coding: utf-8 -*-
"""selfcheck_pack：模拟 npm pack 的 files 选择，核对"包里不该有的东西"。

为什么不用 npm：这台机器上没有 npm.cmd（只有 node），而判据只关心**选中的文件集**。
这里按 package.json 的 files 规则做一个保守模拟（含 !排除），然后断言：
  ① 不含 flash/ logs/ state/ .runtime _dev/ _需求文档/ _归档/ _对话存档/ _模块配置备份/
  ② 不含 __pycache__ / *.pyc
  ③ bench/ 只允许 bench/replay.py（其余是原始数据，不该进包）
  ④ 选中的文本文件里不出现本机绝对路径 E:\\DSHwork 或 用户名
  ⑤ 包体量合理（文件数 / 总字节）
"""
import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FORBIDDEN_DIRS = ("flash/", "logs/", "state/", "_dev/", "_需求文档/", "_归档/",
                  "_对话存档/", "_模块配置备份/", "_testlogs/", ".runtime/",
                  "bench/")
ALLOW_BENCH = {"bench/replay.py"}
TEXT_EXT = {".py", ".js", ".json", ".md", ".yml", ".yaml", ".txt", ".html", ".css",
            ".jsonl", ".cfg", ".ini"}
PASS, FAIL, WARN = [], [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name if cond else "%s | %s" % (name, detail))


def _match(rel, pattern):
    """npm files 的 glob 简化版：** 跨目录，* 不跨目录（以前用 fnmatch，* 会跨 /，
    于是 web/*.css 被误判成能匹配 web/css/panels.css，H22 就这样漏了）。"""
    if pattern.endswith("/**"):
        prefix = pattern[:-3]
        return rel == prefix or rel.startswith(prefix + "/")
    if pattern.endswith("/**/*.py"):
        prefix = pattern[:-len("/**/*.py")]
        return rel.startswith(prefix + "/") and rel.endswith(".py")
    regex = ["^"]
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if char == "*":
            if pattern[index:index + 2] == "**":
                regex.append(".*")
                index += 2
                continue
            regex.append("[^/]*")
        elif char == "?":
            regex.append("[^/]")
        else:
            regex.append(re.escape(char))
        index += 1
    regex.append("$")
    return bool(re.match("".join(regex), rel))


def selected_files():
    profile = json.load(io.open(os.path.join(HERE, "package.json"), encoding="utf-8"))
    patterns = [item for item in (profile.get("files") or []) if isinstance(item, str)]
    include = [p for p in patterns if not p.startswith("!")]
    exclude = [p[1:] for p in patterns if p.startswith("!")]
    picked = []
    for dirpath, dirnames, filenames in os.walk(HERE):
        dirnames[:] = [name for name in dirnames if name not in (".git", "node_modules")]
        for filename in filenames:
            full = os.path.join(dirpath, filename)
            rel = os.path.relpath(full, HERE).replace("\\", "/")
            if any(_match(rel, pattern) for pattern in exclude):
                continue
            if any(_match(rel, pattern) for pattern in include):
                picked.append(rel)
    return sorted(set(picked))


def main():
    files = selected_files()
    check("① 选中的文件数 > 20", len(files) > 20, len(files))
    check("①b 包里带 serial_selfcheck.py（用户装完能自证）",
          "serial_selfcheck.py" in files, files[:5])
    for need in ("vendor/", "web/", "tools/", "locale/"):
        check("①c 包里含 %s" % need,
              any(name.startswith(need) for name in files), need)

    bad_dirs = [rel for rel in files
                if any(rel.startswith(prefix) for prefix in FORBIDDEN_DIRS)
                and rel not in ALLOW_BENCH]
    check("② 不含 flash/logs/state/_dev/_需求文档/bench 原始目录", not bad_dirs,
          bad_dirs[:5])

    bad_pyc = [rel for rel in files if "__pycache__" in rel or rel.endswith(".pyc")]
    check("③ 不含 __pycache__/*.pyc", not bad_pyc, bad_pyc[:5])

    bench_extra = [rel for rel in files if rel.startswith("bench/") and rel not in ALLOW_BENCH]
    check("④ bench/ 只允许 replay.py", not bench_extra, bench_extra[:5])

    leaks = []
    for rel in files:
        if os.path.splitext(rel)[1].lower() not in TEXT_EXT:
            continue
        path = os.path.join(HERE, rel)
        try:
            if os.path.getsize(path) > 2 * 1024 * 1024:
                continue
            text = io.open(path, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        for needle in ("E:\\\\DSHwork", "E:\\DSHwork", "Lenovo"):
            if needle in text:
                leaks.append("%s 含 %r" % (rel, needle))
                break
    check("⑤ 文案里没有本机绝对路径/用户名", not leaks, leaks[:5])

    # ⑦ H22：不只要"包里没脏东西"，还要"该有的关键资源在包里"。
    # 以前只查前者，结果 web/css 与 web/fonts 根本没进 files 也没人发现。
    index_html = io.open(os.path.join(HERE, "web", "index.html"), encoding="utf-8").read()
    refs = set()
    for match in re.finditer(r'(?:href|src)="(/[^"]+)"', index_html):
        ref = match.group(1).lstrip("/")
        if not ref or ref.startswith("http") or ref.startswith("//"):
            continue
        refs.add(ref)
    missing_refs = sorted(ref for ref in refs if ("web/" + ref) not in files)
    required = ["web/css/panels.css", "web/css/surface.css"]
    fonts = [rel for rel in files if rel.startswith("web/fonts/") and rel.endswith(".woff2")]
    missing = [rel for rel in required if rel not in files]
    check("⑦ 关键静态资源在包里（index 引用 + css/fonts）",
          not missing and not missing_refs and len(fonts) >= 2,
          "缺 %s / 引用缺 %s / 字体 %s" % (missing, missing_refs[:3], len(fonts)))

    total = 0
    for rel in files:
        try:
            total += os.path.getsize(os.path.join(HERE, rel))
        except OSError:
            pass
    check("⑥ 总字节 < 8 MB", total < 8 * 1024 * 1024, "%d 字节" % total)
    if total > 4 * 1024 * 1024:
        WARN.append("包体偏大：%.1f MB" % (total / 1048576.0))

    print("=" * 70)
    print("包内文件 %d 个 / %.2f MB" % (len(files), total / 1048576.0))
    print("PASS %d / FAIL %d / WARN %d" % (len(PASS), len(FAIL), len(WARN)))
    for item in FAIL:
        print("  · " + item)
    for item in WARN:
        print("  - " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
