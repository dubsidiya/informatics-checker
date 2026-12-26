"""Short-lived Python debug sessions. The web server only brokers bounded JSON messages."""
from __future__ import annotations

import atexit
import json
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from checker.runner import normalize_stdin
from checker.safety import find_forbidden
from checker.sandbox import (LIMITED_ENV, LIMIT_WRAPPER, _kill_group,
                             _prepare_files, _safe_upload_name, launcher_source)
from checker.syntax import explain_syntax

_CHILD = Path(__file__).with_name("debug_child.py").read_text(encoding="utf-8")
_ACTIONS = ("start", "step", "next", "out", "continue", "cursor", "inspect", "input")
_EXPIRED = "Сеанс завершён. Запусти отладку ещё раз."


def _error(detail, **extra):
    return {"ok": False, "detail": detail, **extra}


def _text(value, limit):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError
    return value.replace("\r\n", "\n")


def _line(n):
    if type(n) is not int or not 1 <= n <= 80001:
        raise ValueError
    return n


def _collection(view):
    if view is None:
        return None
    scope, frame, path, start = view["scope"], view["frame"], view["path"], view["start"]
    if scope not in ("globals", "locals", "watches") or not isinstance(path, list) or len(path) > 6:
        raise ValueError
    if any(type(n) is not int or not 0 <= n < 2**53 for n in (frame, start, *path)):
        raise ValueError
    if (frame == 0) != (scope == "globals"):
        raise ValueError
    return dict(scope=scope, frame=frame, path=path, start=start, name=_text(view["name"], 120))


def _command(payload):
    points, watches = payload.get("points", []), payload.get("watches", [])
    if not isinstance(points, list) or not isinstance(watches, list) or len(points) > 100 or len(watches) > 10:
        raise ValueError
    action = payload["action"]
    return {
        "action": action,
        "prepare": action == "start" and payload.get("prepare") is True,
        "points": [{"line": _line(p["line"]), "condition": _text(p.get("condition", ""), 120)}
                   for p in points],
        "watches": [_text(w, 120) for w in watches],
        "collection": _collection(payload.get("collection")),
        "line": _line(payload["line"]) if action == "cursor" else 0,
        "value": _text(payload.get("value", ""), 8000) if action == "input" else "",
        "stdin": normalize_stdin(_text(payload.get("stdin", ""), 80000)) if action == "start" else "",
    }


class _Session:
    def __init__(self, owner, scope):
        self.owner = owner
        self.scope = scope
        self.created = time.monotonic()
        self.busy = True
        self.stopped = False
        self.proc = self.work = self.expiry = None
        self.status = ""

    def launch(self, source, files, filename, content):
        self.work = tempfile.TemporaryDirectory(prefix="debug_")
        root = Path(self.work.name)
        allowed = _prepare_files(root, files)
        if filename and not files:
            if filename.lower() in {"student.py", "_launcher.py", "_limits.py"}:
                filename = "data.txt"
            (root / filename).write_text(content, encoding="utf-8")
            allowed.append(filename)
        (root / "student.py").write_text(source + "\n", encoding="utf-8")
        (root / "_limits.py").write_text(LIMIT_WRAPPER, encoding="utf-8")
        launcher = launcher_source(allowed, multiple_inputs=len(files) > 1, debug=True)
        (root / "_launcher.py").write_text(_CHILD + "\n" + launcher + "\nDebugger().run()\n", encoding="utf-8")
        self.proc = subprocess.Popen(
            [sys.executable, "-I", "_limits.py", "20", "128", "_launcher.py"],
            cwd=root, env=LIMITED_ENV, start_new_session=os.name == "posix",
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )

    def exchange(self, command, timeout):
        proc = self.proc
        watchdog = threading.Timer(timeout, _kill_group, (proc,))
        watchdog.daemon = True
        watchdog.start()
        try:
            proc.stdin.write(json.dumps(command).encode() + b"\n")
            proc.stdin.flush()
            line = proc.stdout.readline(512001)
            if not line.endswith(b"\n"):
                raise EOFError
            reply = json.loads(line)
            if not isinstance(reply, dict) or reply.get("status") not in ("ready", "paused", "input", "done", "error"):
                raise ValueError
            self.status = reply["status"]
            return {k: reply[k] for k in ("status", "line", "steps", "detail", "stdout", "frames", "globals", "returned",
                                         "collection")
                    if k in reply}
        finally:
            watchdog.cancel()

    def close(self):
        if self.expiry:
            self.expiry.cancel()
        if self.proc:
            _kill_group(self.proc)
            self.proc.wait()
            self.proc.stdin.close()
            self.proc.stdout.close()
        if self.work:
            self.work.cleanup()


class DebugPool:
    """One HTTP request per stop. Never hold the registry lock waiting for a pupil's code."""
    def __init__(self, capacity=24, idle=180, timeout=5):
        self.sessions = {}
        self.lock = threading.Lock()
        self.slots = threading.BoundedSemaphore(4)
        self.capacity, self.idle, self.timeout = capacity, idle, timeout

    def stop(self, token, owner, timer=None):
        with self.lock:
            session = self.sessions.get(token)
            if not session or session.owner != owner or (timer and session.expiry is not timer):
                return
            self.sessions.pop(token)
            session.stopped = True
            if session.busy:
                if session.proc:
                    _kill_group(session.proc)
                return  # The worker owns final cleanup while reading the pipe.
        session.close()

    def close(self):
        with self.lock:
            active = list(self.sessions.items())
        for token, session in active:
            self.stop(token, session.owner)

    def handle(self, payload, owner, files=(), *, scope="", queued_denial=None):
        """Files and the optional access check come from the server, never the request."""
        try:
            return self._handle(payload, owner, files, scope, queued_denial)
        except (ValueError, KeyError, TypeError, RecursionError, AttributeError):
            return _error("Проверь код, ввод, точки останова и выражения.")

    def _handle(self, payload, owner, files, scope, queued_denial):
        action = payload["action"]
        token = _text(payload.get("session", ""), 64)
        if action == "stop":
            self.stop(token, owner)
            return {"ok": True, "status": "stopped"}
        if action == "pause":
            with self.lock:
                s = self.sessions.get(token)
                if s and s.owner == owner and s.scope == scope and s.busy and s.work:
                    (Path(s.work.name) / ".pause").touch()
                    return {"ok": True}
            return _error(_EXPIRED)
        if action not in _ACTIONS:
            return _error("Неизвестная команда отладчика.")
        command = _command(payload)
        if action == "start":
            source = _text(payload.get("code"), 80000)
            filename = _safe_upload_name(_text(payload.get("filename", ""), 255))
            content = _text(payload.get("file", ""), 1500000)
            if not source.strip():
                return _error("Сначала напиши программу.")
            issue = explain_syntax(source) or find_forbidden(source, allow_open=bool(files or filename))
            if issue:
                return _error(issue.explanation, line=issue.line)
            token = secrets.token_urlsafe(32)
        with self.lock:
            if action == "start":
                owned = sum(s.owner == owner for s in self.sessions.values())
                if owned >= (4 if owner.startswith("guest:") else 2):
                    return _error("Закрой другую отладку или попробуй позже.", not_started=True)
                if len(self.sessions) >= self.capacity:
                    return _error("Все места для отладки заняты. Попробуй чуть позже.", not_started=True)
                session = self.sessions[token] = _Session(owner, scope)
            else:
                session = self.sessions.get(token)
                if not session or session.owner != owner or session.scope != scope:
                    return _error(_EXPIRED)
                if session.busy:
                    return _error("Шаг ещё выполняется.")
                if action != "inspect" and (session.status == "input") != (action == "input"):
                    return _error("Программа ожидает другую команду.")
                (Path(session.work.name) / ".pause").unlink(missing_ok=True)
                session.busy = True
                session.expiry.cancel()
                session.expiry = None
        keep = False
        acquired = False
        try:
            # A class may start together. Keep the four-worker bound and
            # the shorter wait for single steps, input and guest sessions.
            class_start = action == "start" and owner.startswith("student:")
            acquired = self.slots.acquire(timeout=0)
            queued = not acquired
            if queued and not session.stopped:
                acquired = self.slots.acquire(timeout=1.5 if class_start else 0.8)
            if not acquired:
                if session.stopped:
                    return _error(_EXPIRED)
                # Nothing has been sent to Python. A paused process is still
                # waiting for exactly the same command, including input().
                keep = action != "start"
                return _error("Сервер занят. Попробуй через несколько секунд.", not_started=True)
            if queued and queued_denial:
                reason = queued_denial()
                if reason:
                    return _error(reason, access_denied=True)
            if session.stopped:
                return _error(_EXPIRED)
            if action == "start":
                session.launch(source, files, filename, content)
            if session.stopped:
                return _error(_EXPIRED)
            data = session.exchange(command, self.timeout)
            keep = session.status in ("ready", "paused", "input")
            return {"ok": True, **data, "session": token if keep else ""}
        except (OSError, EOFError, ValueError, RecursionError):
            return _error("Программа остановлена. Проверь время выполнения, объём памяти и вывод.")
        finally:
            if acquired:
                self.slots.release()
            with self.lock:
                keep = keep and not session.stopped
                if keep:
                    session.busy = False
                    remaining = max(0, 1200 - (time.monotonic() - session.created))
                    timer = threading.Timer(min(self.idle, remaining), lambda: self.stop(token, owner, timer))
                    session.expiry = timer
                    timer.daemon = True
                    timer.start()
                else:
                    self.sessions.pop(token, None)
            if not keep:
                session.close()


debug_pool = DebugPool()
atexit.register(debug_pool.close)
