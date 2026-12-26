from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from checker.runner import clip_output, cpu_limit, normalize_stdin, parse_traceback

ROOT = Path(__file__).resolve().parent
DATA_ROOT = ROOT.parent / "data"
TRACER = ROOT / "tracer.py"

LIMITED_ENV = {
    "PATH": str(Path(sys.executable).parent),
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONIOENCODING": "utf-8",
    "PYTHONUNBUFFERED": "1",
    "HOME": tempfile.gettempdir(),
    "TMPDIR": tempfile.gettempdir(),
}
if os.name == "nt":
    # Windows Python will not start if these are missing from the environment.
    LIMITED_ENV["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", r"C:\Windows")
    LIMITED_ENV["WINDIR"] = os.environ.get("WINDIR", r"C:\Windows")
    LIMITED_ENV["TEMP"] = tempfile.gettempdir()
    LIMITED_ENV["TMP"] = tempfile.gettempdir()
    LIMITED_ENV["PATHEXT"] = ".EXE;.PY"

# Installed before pupil code. import sys keeps working, but the module the
# pupil receives cannot see sys.modules, sys.path or the import hooks. The
# interpreter itself keeps the real sys, so math and itertools still import.
SYS_GUARD = """\
import sys as _checker_sys
import types as _checker_types

_checker_blocked = {
    "modules",
    "meta_path",
    "path",
    "path_hooks",
    "path_importer_cache",
    "builtin_module_names",
    "stdlib_module_names",
    "flags",
    "__dict__",
}


def _checker_from_student():
    # Libraries such as string/re/json read sys.modules while importing.
    # Block the sensitive attributes only when student.py is the caller.
    try:
        frame = _checker_sys._getframe(2)
    except ValueError:
        return False
    name = frame.f_code.co_filename.replace("\\\\", "/").rsplit("/", 1)[-1]
    return name == "student.py"


class _CheckerSys(_checker_types.ModuleType):
    def __getattribute__(self, name):
        if name in _checker_blocked and _checker_from_student():
            raise AttributeError(name)
        return getattr(_checker_sys, name)

    def __setattr__(self, name, value):
        if name in _checker_blocked and _checker_from_student():
            raise AttributeError(name)
        setattr(_checker_sys, name, value)


_checker_sys.modules["sys"] = _CheckerSys("sys")
"""

LAUNCHER_PRELUDE = """\
import builtins
import io
import os
import runpy

ALLOWED = __ALLOWED__
MULTIPLE_INPUTS = __MULTIPLE_INPUTS__


def _resolve(file):
    # Every read path is the task file. Students often paste a desktop path
    # or a short alias; both should see the fixture, never the real disk.
    name = file if isinstance(file, (str, bytes)) else getattr(file, "name", None)
    if isinstance(name, bytes):
        name = name.decode("utf-8", "replace")
    if isinstance(name, str):
        # A pasted Windows or POSIX path can refer to any of several tables.
        # Only pass a prepared attachment name to open(), never the given path.
        leaf = name.replace("\\\\", "/").rsplit("/", 1)[-1]
        for allowed in ALLOWED:
            if leaf == allowed:
                return allowed
    if MULTIPLE_INPUTS:
        raise FileNotFoundError("Имя в open() не совпадает ни с одним из приложенных файлов.")
    return ALLOWED[0]


def _real(file, *args, **kwargs):
    # shim_open still points at the genuine builtins.open even after we rebind
    # the name below (and even when reachable as builtins.open), so there is
    # no hole where a student can grab the original through its alias.
    # Writes never go to the fixture: the launcher only exists when the task
    # has files, so a write mode is always a programming mistake.
    mode = args[0] if args else kwargs.get("mode", "r")
    if any(flag not in "rbtU" for flag in str(mode or "r")):
        raise PermissionError("запись в файл на проверяльщике запрещена")
    return shim_open(_resolve(file), *args, **kwargs)


def _install(module):
    if module is None:
        return
    try:
        setattr(module, "open", _real)
    except (AttributeError, TypeError):
        pass
    # io and builtins publish open() in __all__ as well.
    names = getattr(module, "__all__", None)
    if isinstance(names, (list, tuple)) and "open" in names:
        try:
            module.__all__ = tuple("builtins" if item == "open" else item for item in names)
        except (AttributeError, TypeError):
            pass


def _close_handles():
    # Drop any file descriptor the interpreter opened before student code runs
    # (e.g. via -X importtime logs) so its text is not readable through
    # /proc/self/fd/N. Linux only; silently skipped elsewhere.
    root = "/proc/self/fd"
    try:
        entries = os.listdir(root)
    except OSError:
        return
    for name in entries:
        try:
            number = int(name)
        except ValueError:
            continue
        if number in {0, 1, 2}:
            continue
        try:
            os.close(number)
        except OSError:
            continue


shim_open = builtins.open
_install(builtins)
_install(io)
_close_handles()

# runpy imports these while the pupil program starts. Load them first, while
# sys is still the real module, so their own "import sys" does not see the guard.
import pkgutil
import collections
import importlib

""" + SYS_GUARD

LAUNCHER = LAUNCHER_PRELUDE + """
runpy.run_path("student.py", run_name="__main__")
"""


def launcher_source(names: Iterable[str], *, multiple_inputs: bool = False, debug: bool = False) -> str:
    """Bind the same file list locally, in the debugger and in Judge0 submissions."""
    template = LAUNCHER_PRELUDE if debug else LAUNCHER
    # The launcher is Python source with literal braces, not a format string.
    # Count original inputs, not aliases. Single-file tasks also substitute
    # a different fixture under the same public name for some test cases.
    template = template.replace("__MULTIPLE_INPUTS__", repr(multiple_inputs))
    return template.replace("__ALLOWED__", repr(list(names) or ["student.py"]))


LIMIT_WRAPPER = """\
import os
import sys

try:
    import resource
    cpu = int(sys.argv[1])
    memory = int(sys.argv[2]) * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    resource.setrlimit(resource.RLIMIT_FSIZE, (20_000_000, 20_000_000))
    resource.setrlimit(resource.RLIMIT_NPROC, (8, 8))
    try:
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    except (ValueError, OSError):
        pass
except Exception:
    pass
os.execv(sys.executable, [sys.executable, "-I", sys.argv[3]])
"""


@dataclass
class RunResult:
    stdout: str
    stderr: str
    returncode: int
    timed_out: bool
    error_type: str = ""
    error_line: int | None = None
    error_message: str = ""


def _write_source(source: str, directory: Path | None = None) -> str:
    handle = tempfile.NamedTemporaryFile(
        mode="w",
        suffix=".py",
        prefix="student_",
        delete=False,
        encoding="utf-8",
        dir=str(directory) if directory else None,
    )
    with handle:
        handle.write(source)
        if not source.endswith("\n"):
            handle.write("\n")
    return handle.name


def _fixture_aliases(src: Path) -> list[str]:
    """Names a student may pass to open() for one fixture file.

    The real filename always works. Topic shortcuts are added beside it:
    17.txt for ЕГЭ 17, 9.txt for ЕГЭ 9, 24.txt for ЕГЭ 24.
    """
    names = [src.name]
    if src.suffix == ".txt" and src.stem != "24":
        names.append(src.stem + ".txt")
    parent = src.parent.name
    alias = {
        "ege3": "3.txt", "ege9": "9.txt", "ege10": "10.txt",
        "ege17": "17.txt", "ege18": "18.txt", "ege22": "22.txt",
        "ege24": "24.txt", "ege26": "26.txt", "ege27": "27.txt",
    }.get(parent)
    if alias:
        names.append(alias)
    unique: list[str] = []
    for name in names:
        if name not in unique:
            unique.append(name)
    return unique


def _prepare_files(work: Path, files: list[str]) -> list[str]:
    allowed: list[str] = []
    seen: set[Path] = set()
    for rel in files:
        src = (DATA_ROOT / rel).resolve()
        if DATA_ROOT.resolve() not in src.parents and src != DATA_ROOT.resolve():
            continue
        if not src.is_file() or src in seen:
            continue
        seen.add(src)
        for name in _fixture_aliases(src):
            shutil.copyfile(src, work / name)
            if name not in allowed:
                allowed.append(name)
    return allowed


def _kill_group(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
    except ProcessLookupError:
        return
    except OSError:
        try:
            proc.kill()
        except OSError:
            return


CAPTURE_LIMIT = 200_000


def _read_capped(stream, buf: bytearray, limit: int, overflow: list[bool]) -> None:
    try:
        while len(buf) < limit:
            chunk = stream.read(min(65_536, limit - len(buf)))
            if not chunk:
                return
            buf.extend(chunk)
        overflow[0] = True
    except Exception:
        return


def _write_stdin(proc: subprocess.Popen, data: bytes) -> None:
    try:
        if data and proc.stdin:
            proc.stdin.write(data)
        if proc.stdin:
            proc.stdin.close()
    except Exception:
        try:
            if proc.stdin:
                proc.stdin.close()
        except Exception:
            return


def _run_command(
    command: list[str],
    stdin: str,
    timeout: float,
    cwd: str,
    cancel: Callable[[], bool] | None = None,
) -> RunResult:
    kwargs: dict = {
        "stdin": subprocess.PIPE,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "cwd": cwd,
        "env": LIMITED_ENV,
    }
    if os.name == "posix":
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(command, **kwargs)
    stdout_b = bytearray()
    stderr_b = bytearray()
    overflow = [False]
    threads = [
        threading.Thread(target=_read_capped, args=(proc.stdout, stdout_b, CAPTURE_LIMIT, overflow), daemon=True),
        threading.Thread(target=_read_capped, args=(proc.stderr, stderr_b, CAPTURE_LIMIT, overflow), daemon=True),
        threading.Thread(target=_write_stdin, args=(proc, stdin.encode("utf-8")), daemon=True),
    ]
    for thread in threads:
        thread.start()
    deadline = time.monotonic() + timeout
    timed_out = False
    cancelled = False
    while proc.poll() is None and not overflow[0] and time.monotonic() < deadline:
        if cancel is not None and cancel():
            cancelled = True
            break
        time.sleep(0.05)
    if cancelled or overflow[0] or proc.poll() is None:
        timed_out = proc.poll() is None and not overflow[0] and not cancelled
        _kill_group(proc)
    try:
        proc.wait(timeout=1)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=1)
    for thread in threads:
        thread.join(timeout=1)
    for stream in (proc.stdout, proc.stderr, proc.stdin):
        try:
            if stream:
                stream.close()
        except Exception:
            pass
    stdout = clip_output(stdout_b.decode("utf-8", errors="replace"))
    stderr = clip_output(stderr_b.decode("utf-8", errors="replace"))
    if overflow[0]:
        return RunResult(
            stdout=stdout,
            stderr=stderr,
            returncode=-1,
            timed_out=False,
            error_type="OutputLimit",
            error_message="Программа напечатала слишком много и была остановлена.",
        )
    if cancelled:
        return RunResult(
            stdout=stdout,
            stderr=stderr,
            returncode=-1,
            timed_out=False,
            error_type="Cancelled",
            error_message="Запуск остановлен.",
        )
    if timed_out or proc.returncode is None:
        return RunResult(
            stdout=stdout,
            stderr=stderr,
            returncode=-1,
            timed_out=True,
            error_type="TimeoutError",
            error_message="Программа не уложилась во время — возможно, бесконечный цикл или слишком тяжёлый перебор.",
        )
    error_type, error_line, error_message = parse_traceback(stderr)
    return RunResult(
        stdout=stdout,
        stderr=stderr,
        returncode=proc.returncode if proc.returncode is not None else -1,
        timed_out=False,
        error_type=error_type,
        error_line=error_line,
        error_message=error_message,
    )


def run_playground(
    source: str,
    stdin: str,
    upload_name: str = "",
    upload_text: str = "",
    timeout: float = 3.0,
    cancel: Callable[[], bool] | None = None,
) -> RunResult:
    """Run free-form code with one optional uploaded text file.

    The upload is visible only under its sanitized filename. open() can read
    that file, but every other path and every write mode stays blocked.
    """
    work = Path(tempfile.mkdtemp(prefix="play_"))
    try:
        student = work / "student.py"
        student.write_text(source if source.endswith("\n") else source + "\n", encoding="utf-8")
        wrapper = work / "_limits.py"
        wrapper.write_text(LIMIT_WRAPPER, encoding="utf-8")
        allowed: list[str] = []
        name = _safe_upload_name(upload_name)
        if name:
            (work / name).write_text(upload_text, encoding="utf-8", errors="replace")
            allowed.append(name)
        (work / "_launcher.py").write_text(
            launcher_source(allowed),
            encoding="utf-8",
        )
        command = [sys.executable, str(wrapper), str(cpu_limit(timeout)), "128", str(work / "_launcher.py")]
        return _run_command(command, normalize_stdin(stdin), timeout, str(work), cancel)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _safe_upload_name(name: str) -> str:
    raw = Path(str(name or "")).name.strip()
    if not raw or raw in {".", ".."}:
        return ""
    cleaned = "".join(ch for ch in raw if ch.isalnum() or ch in "._-")
    if not cleaned or cleaned.startswith("."):
        return ""
    return cleaned[:80]


def run_student(
    source: str,
    stdin: str,
    timeout: float = 1.5,
    files: list[str] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> RunResult:
    # Private workspace with mode 0700: on a shared host another local user
    # must not read the fixtures our student process is allowed to see.
    base = tempfile.mkdtemp(prefix="chk_")
    try:
        os.chmod(base, 0o700)
    except OSError:
        pass
    work = Path(base)
    try:
        student = work / "student.py"
        student.write_text(source if source.endswith("\n") else source + "\n", encoding="utf-8")
        wrapper = work / "_limits.py"
        wrapper.write_text(LIMIT_WRAPPER, encoding="utf-8")
        allowed = _prepare_files(work, files or [])
        (work / "_launcher.py").write_text(
            launcher_source(allowed, multiple_inputs=len(files or ()) > 1),
            encoding="utf-8",
        )
        command = [sys.executable, "-I", "-B", str(wrapper), str(cpu_limit(timeout)), "256", str(work / "_launcher.py")]
        return _run_command(command, normalize_stdin(stdin), timeout, str(work), cancel)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run_trace(source: str, stdin: str, timeout: float = 1.5, files: list[str] | None = None) -> list[dict]:
    if files:
        return []
    work = Path(tempfile.mkdtemp(prefix="trc_"))
    try:
        student = work / "student.py"
        student.write_text(source if source.endswith("\n") else source + "\n", encoding="utf-8")
        wrapper = work / "_limits.py"
        wrapper.write_text(LIMIT_WRAPPER, encoding="utf-8")
        command = [sys.executable, str(wrapper), str(cpu_limit(timeout)), "256", str(TRACER)]
        completed = _run_command(command, normalize_stdin(stdin), timeout, str(work))
        if completed.returncode != 0 or completed.timed_out:
            return []
        try:
            payload = json.loads(completed.stdout or "[]")
        except json.JSONDecodeError:
            return []
        return payload if isinstance(payload, list) else []
    finally:
        shutil.rmtree(work, ignore_errors=True)
