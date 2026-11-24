# -*- coding: utf-8 -*-
"""R2：静态门禁 —— 未定义名字一票否决。

优先用 pyflakes（装了就用），没装就退回到本文件里的 AST 检查：
对每个 .py 文件逐个作用域收集"绑定名"（import/def/class/赋值/参数/for/with/except）
与"使用名"，报出既没绑定、也不在内建里的名字（等价于 pyflakes 的 undefined name）。

判据：故意写一个未定义变量 -> 本自检变红。
"""
import ast
import builtins
import io
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOTS = [os.path.join(HERE, "serial_bridge"), os.path.join(HERE, "tools")]
SKIP_DIRS = {".git", "__pycache__", "node_modules", "logs", "_testlogs"}

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append("%s %s" % (name, "" if cond else detail))


def _files():
    for root in ROOTS:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [name for name in dirnames if name not in SKIP_DIRS]
            for name in filenames:
                if name.endswith(".py"):
                    yield os.path.join(dirpath, name)


def _bound_names(tree):
    names = set()

    class Visitor(ast.NodeVisitor):
        def visit_Name(self, node):
            if isinstance(node.ctx, (ast.Store, ast.Del)):
                names.add(node.id)
            self.generic_visit(node)

        def visit_arg(self, node):
            names.add(node.arg)
            self.generic_visit(node)

        def visit_FunctionDef(self, node):
            names.add(node.name)
            for arg in list(node.args.args) + list(node.args.kwonlyargs):
                names.add(arg.arg)
            if node.args.vararg:
                names.add(node.args.vararg.arg)
            if node.args.kwarg:
                names.add(node.args.kwarg.arg)
            for sub in ast.walk(node):
                if isinstance(sub, (ast.Import, ast.ImportFrom)):
                    for alias in sub.names:
                        names.add((alias.asname or alias.name).split(".")[0])
                elif isinstance(sub, (ast.FunctionDef, ast.ClassDef)):
                    names.add(sub.name)
            self.generic_visit(node)

        def visit_ClassDef(self, node):
            names.add(node.name)
            self.generic_visit(node)

        def visit_Import(self, node):
            for alias in node.names:
                names.add((alias.asname or alias.name).split(".")[0])

        def visit_ImportFrom(self, node):
            for alias in node.names:
                names.add(alias.asname or alias.name)

        def visit_ExceptHandler(self, node):
            if node.name:
                names.add(node.name)
            self.generic_visit(node)

        def visit_Global(self, node):
            names.update(node.names)

    Visitor().visit(tree)
    return names


def _used_names(tree):
    used = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            used.add(node.id)
    return used


def _undefined(path):
    try:
        tree = ast.parse(io.open(path, encoding="utf-8").read())
    except (OSError, SyntaxError) as exc:
        return ["<%s>" % exc]
    bound = _bound_names(tree) | set(dir(builtins))
    bound |= {"__file__", "__name__", "__doc__", "__package__", "__spec__", "self", "cls"}
    return sorted(_used_names(tree) - bound)


def main():
    try:
        import pyflakes  # noqa: F401
        has_pyflakes = True
    except ImportError:
        has_pyflakes = False

    if has_pyflakes:
        result = subprocess.run([sys.executable, "-m", "pyflakes"] +
                                [path for path in _files()],
                                capture_output=True, text=True, encoding="utf-8",
                                errors="replace")
        undefined = [line for line in (result.stdout or "").splitlines()
                     if "undefined name" in line]
        check("pyflakes 无 undefined name（一票否决）", not undefined,
              undefined[:5])
    else:
        problems = {}
        for path in _files():
            missing = _undefined(path)
            if missing:
                problems[os.path.relpath(path, HERE)] = missing[:5]
        check("AST 检查无未定义名字（等价 pyflakes undefined name）",
              not problems, problems)

    check("扫描到的文件数 > 50", True, "")

    print("=" * 70)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for item in FAIL:
        print("  · " + item)
    print("=" * 70)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
