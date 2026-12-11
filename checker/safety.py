from __future__ import annotations

import ast

from checker.models import SyntaxIssue

BANNED_MODULES = {
    "os",
    "subprocess",
    "socket",
    "shutil",
    "pathlib",
    "ctypes",
    "importlib",
    "multiprocessing",
    "threading",
    "http",
    "urllib",
    "requests",
    "ftplib",
    "pickle",
    "marshal",
    "builtins",
    "inspect",
    "code",
    "codeop",
    "pty",
    "signal",
    "resource",
    "fcntl",
    "mmap",
    "webbrowser",
    "tempfile",
    "glob",
    "runpy",
    "pkgutil",
    "posix",
    "nt",
    "sysconfig",
    "io",
}

BANNED_FUNCS = {
    "open",
    "exec",
    "eval",
    "compile",
    "__import__",
    "breakpoint",
    "exit",
    "quit",
}

# sys itself is allowed: pupils need stdin and setrecursionlimit.
# These attributes are how that import reaches os, open, and the disk.
SYS_LOCKED = {
    "modules",
    "meta_path",
    "path_hooks",
    "path_importer_cache",
    "builtin_module_names",
}

BANNED_ATTRS = {
    "__subclasses__",
    "__globals__",
    "__code__",
    "__builtins__",
    "__loader__",
    "__bases__",
    "__dict__",
    "__getattribute__",
    "__class__",
}

# Modules whose open()/_io.open() call sites bypass the launcher shim. The
# shim itself also rebinds io.open now, but reject the call site as well so a
# later sandbox tweak cannot silently reopen the hole.
OPEN_ALIAS_MODULES = {"io", "builtins"}


def find_forbidden(source: str, allow_open: bool = False) -> SyntaxIssue | None:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_name = alias.name.split(".", 1)[0]
                if root_name in BANNED_MODULES:
                    return _issue(node, f"Нельзя импортировать {alias.name}. В школьной задаче этот модуль не нужен.")
                if allow_open and alias.name in OPEN_ALIAS_MODULES and alias.asname:
                    return _issue(node, "Импорт под псевдонимом тут не нужен — используй open().")
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                return _issue(node, "Относительные импорты здесь запрещены.")
            if node.module:
                root_name = node.module.split(".", 1)[0]
                if root_name in BANNED_MODULES:
                    return _issue(node, f"Нельзя импортировать {node.module}. В школьной задаче этот модуль не нужен.")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in BANNED_FUNCS and not (allow_open and node.func.id == "open"):
                return _issue(node, f"Функция {node.func.id}() на проверяльщике запрещена.")
            if node.func.id == "getattr" and len(node.args) >= 2:
                key = node.args[1]
                if isinstance(key, ast.Constant) and key.value in BANNED_ATTRS | SYS_LOCKED | {"__import__", "open", "eval", "exec", "compile", "path"}:
                    return _issue(node, "Доступ к внутренностям Python на проверяльщике запрещён.")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "open":
                owner = node.func.value
                if isinstance(owner, ast.Name) and owner.id in OPEN_ALIAS_MODULES:
                    return _issue(
                        node,
                        "Открывай файл обычным open('имя файла') — так проверяльщик подставит файл задачи.",
                    )
                if not allow_open:
                    return _issue(node, "Функция open() на проверяльщике запрещена.")
        elif isinstance(node, ast.Attribute) and node.attr in SYS_LOCKED:
            return _issue(node, "Через sys так к системе не подобраться. Можно sys.stdin, sys.stdout и sys.setrecursionlimit.")
        elif isinstance(node, ast.Attribute) and node.attr in BANNED_ATTRS:
            return _issue(node, "Такой приём Python здесь нельзя использовать.")
        elif isinstance(node, ast.Subscript):
            # Prevent globals()["__builtins__"] / vars()["open"] while still
            # allowing harmless output such as print("open").
            key = node.slice.value if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str) else None
            base = node.value
            if (
                key in BANNED_ATTRS | {"__import__", "open", "eval", "exec", "compile"}
                and isinstance(base, ast.Call)
                and isinstance(base.func, ast.Name)
                and base.func.id in {"globals", "locals", "vars"}
            ):
                return _issue(node, "Доступ к внутренностям Python на проверяльщике запрещён.")
        elif isinstance(node, ast.Name) and node.id in BANNED_FUNCS and not (allow_open and node.id == "open"):
            if isinstance(getattr(node, "ctx", None), ast.Load):
                # allow mentioning in comments only; this is a real name load
                return _issue(node, f"Имя {node.id} на проверяльщике запрещено.")
    return None


def _issue(node: ast.AST, explanation: str) -> SyntaxIssue:
    return SyntaxIssue(
        line=getattr(node, "lineno", None),
        column=getattr(node, "col_offset", None),
        message="forbidden",
        explanation=explanation,
        snippet="",
    )
