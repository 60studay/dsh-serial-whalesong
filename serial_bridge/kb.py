# -*- coding: utf-8 -*-
"""F3 知识检索 `kb_search`：在本仓的中文文档里找一句话。

为什么需要：这个项目的知识全散在 `_需求文档/`、`_内务/`、各场景 `protocol.md` 里，
每次重新读一遍既贵又慢。这里做一个**只读**的本地检索：给关键词，回"哪几个文件、
哪几行"，我再决定读哪一段。

边界（刻意保守）
  · 只扫 .md / .txt / .json，且跳过 logs/、.git/、node_modules/、vendor/、.trash/
  · 不做全文索引、不建缓存：文档量级是几百 KB，每次现扫够快，也避免"索引过期骗人"
  · 命中按"关键词个数 + 是否标题行"排序，同分按文件路径稳定排序（可复现）
"""
import io
import os

SKIP_DIRS = {".git", "logs", "node_modules", "vendor", ".trash", "__pycache__",
             ".pytest_cache", "capture", "window"}
SUFFIXES = (".md", ".txt", ".json")
MAX_BYTES = 400 * 1024          # 单文件超过 400KB 跳过（日志/大 JSON）


def _roots(repo_root):
    """默认扫这些目录（存在才扫）。

    注意：插件仓库（dsh-serial-bridge）和"内务/需求文档"（工作区根）**不是同一层**，
    所以两边都扫 —— 否则搜"复盘"会一条都搜不到。
    """
    parent = os.path.dirname(os.path.normpath(repo_root))
    candidates = []
    for base in (repo_root, parent):
        candidates += [os.path.join(base, "_内务"),
                       os.path.join(base, "_需求文档"),
                       os.path.join(base, "protocols"),
                       os.path.join(base, "_dev", "protocols")]
    candidates.append(repo_root)
    out = []
    for path in candidates:
        if os.path.isdir(path) and path not in out:
            out.append(path)
    return out


def _iter_files(roots, repo_root):
    seen = set()
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            # 仓库根只扫一层，避免把 src/ 之类全拖进来
            if os.path.normpath(dirpath) == os.path.normpath(repo_root):
                dirnames[:] = []
            for name in filenames:
                if not name.lower().endswith(SUFFIXES):
                    continue
                path = os.path.join(dirpath, name)
                if path in seen:
                    continue
                seen.add(path)
                try:
                    if os.path.getsize(path) > MAX_BYTES:
                        continue
                except OSError:
                    continue
                yield path


def search(repo_root, query, limit=8, roots=None):
    """返回 [{file, line, text, score}]；file 是相对 repo_root 的路径。"""
    terms = [t for t in str(query or "").lower().split() if t]
    if not terms:
        return []
    hits = []
    for path in _iter_files(roots or _roots(repo_root), repo_root):
        try:
            text = io.open(path, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        lowered = text.lower()
        if not any(term in lowered for term in terms):
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            low = line.lower()
            matched = sum(1 for term in terms if term in low)
            if not matched:
                continue
            score = matched
            if line.lstrip().startswith("#"):
                score += 1.0            # 标题行更可能是"结论"所在
            hits.append({
                "file": os.path.relpath(path, repo_root),
                "line": number,
                "text": line.strip()[:200],
                "score": round(score, 1),
            })
    hits.sort(key=lambda item: (-item["score"], item["file"], item["line"]))
    return hits[:max(1, int(limit))]
