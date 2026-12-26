# -*- coding: utf-8 -*-
"""Offline control. The paper, the checker and the code runner are local.

After a paper is handed in, the answers and the code are written to a text file
on the desktop. A copy is kept and posted to the teacher's server when the
network is up; the server sends the letter. This program does not have the
mailbox password.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

HERE = Path(__file__).resolve().parent
ROOT = HERE if (HERE / "checker" / "control.py").is_file() else HERE.parent
sys.path.insert(0, str(ROOT))

WEB = ROOT / "web"
STATE_LOCK = threading.Lock()
PLAY_SLOTS = threading.BoundedSemaphore(2)
# One pupil, two places. A third run waits for a place a closed page is still
# releasing, instead of failing in a fraction of a second.
PLAY_WAIT = 3.0


def app_home() -> Path:
    override = os.environ.get("CHECKER_OFFLINE_HOME", "").strip()
    if override:
        path = Path(override)
    elif os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        path = Path(base) / "InformaticsChecker"
    else:
        path = Path.home() / ".informatics-checker"
    path.mkdir(parents=True, exist_ok=True)
    return path


def desktop_dir() -> Path:
    override = os.environ.get("CHECKER_DESKTOP", "").strip()
    if override:
        path = Path(override)
        path.mkdir(parents=True, exist_ok=True)
        return path
    if os.name == "nt":
        found = _windows_desktop()
        if found is not None:
            return found
    path = Path.home() / "Desktop"
    if not path.is_dir():
        path = Path.home() / "Рабочий стол"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _windows_desktop() -> Path | None:
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_byte * 8),
        ]

    folder = GUID(
        0xB4BFCC3A,
        0xDB2C,
        0x424C,
        (ctypes.c_byte * 8)(0xB0, 0x29, 0x7F, 0xE9, 0x9A, 0x87, 0xC6, 0x41),
    )
    buf = ctypes.c_wchar_p()
    hr = ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(folder), 0, None, ctypes.byref(buf))
    if hr != 0 or not buf.value:
        return None
    return Path(buf.value)


def _secret() -> str:
    path = app_home() / "secret"
    if not path.is_file():
        path.write_text(secrets.token_hex(32), encoding="utf-8")
    return path.read_text(encoding="utf-8").strip()


os.environ["CHECKER_ENV"] = "dev"
os.environ["CHECKER_RUNNER"] = "local"
os.environ["TEACHER_PIN"] = _secret()

from checker.control import (  # noqa: E402
    PAPER_BODY_LIMIT,
    ControlError,
    submission_for_grade,
    clean_progress,
    grade_variant,
    merge_progress,
    new_variant,
    past_grace,
    progress_is_stale,
    progress_reply,
    reject_bare_answers,
    resume_variant,
    task_file,
    validate_submission,
    variant_bank,
)
from checker.debugger import debug_pool  # noqa: E402
from checker.safety import find_forbidden  # noqa: E402
from checker.sandbox import run_playground  # noqa: E402
from checker.http_security import peer_closed  # noqa: E402
from checker.auth import hash_pin, verify_pin  # noqa: E402
from checker.mailer import enqueue_report, flush_outbox, report_text  # noqa: E402
from checker.syntax import explain_syntax, russian_traceback  # noqa: E402


def _state_path() -> Path:
    return app_home() / "papers.json"


def _empty_state() -> dict:
    return {"sessions": {}, "papers": {}, "accounts": {}}


def _load() -> dict:
    path = _state_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _empty_state()
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ControlError("Не удалось прочитать работы. Сохрани файл papers.json и обратись к учителю.") from exc
    if not isinstance(data, dict) or any(
        not isinstance(data.get(key, {}), dict) for key in ("sessions", "papers", "accounts")
    ):
        raise ControlError("Файл работ повреждён. Сохрани papers.json и обратись к учителю.")
    data.setdefault("sessions", {})
    data.setdefault("papers", {})
    data.setdefault("accounts", {})
    return data


def _save(state: dict) -> None:
    path = _state_path()
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _student_id(name: str) -> str:
    return hashlib.sha256(name.casefold().encode("utf-8")).hexdigest()[:24]


def _clean_name(raw: object) -> str:
    name = " ".join(str(raw or "").split())
    if not name or len(name) > 80:
        raise ControlError("Напиши имя, как в журнале.")
    return name


def _clean_password(raw: object) -> str:
    if not isinstance(raw, str):
        raise ControlError("Пароль от 4 до 72 символов.")
    password = raw.strip()
    if not (4 <= len(password) <= 72):
        raise ControlError("Пароль от 4 до 72 символов.")
    return password


def _account_key(name: str) -> str:
    return name.casefold()


def _open_session(state: dict, name: str) -> tuple[str, str]:
    token = secrets.token_hex(16)
    csrf = secrets.token_hex(16)
    state["sessions"][token] = {"id": _student_id(name), "name": name, "csrf": csrf}
    return token, csrf


def _view(sitting: dict) -> dict:
    questions = sitting.get("questions") if sitting.get("finished") else None
    opened = resume_variant(sitting["student_id"], sitting["token"], questions, float(sitting["deadline"]))
    progress = sitting.get("progress") if isinstance(sitting.get("progress"), dict) else {}
    if sitting.get("finished") and isinstance(sitting.get("result"), dict):
        stored = dict(sitting["result"])
        stored["tasks"] = opened["tasks"]
        stored["token"] = opened["token"]
        stored["now"] = opened["now"]
        stored["deadline"] = opened["deadline"]
        stored["finished"] = True
        stored["progress"] = progress
        return stored
    opened["progress"] = progress
    return opened


def _keep_questions(sitting: dict) -> dict:
    """Keep only displayed text and public input files in the local profile."""
    paper = resume_variant(sitting["student_id"], sitting["token"])
    questions = {}
    for task in paper["tasks"]:
        questions[task["id"]] = task
        if not task.get("file"):
            continue
        source = task_file(task["file"])
        if source is None:
            continue
        try:
            data = source.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
            version = hashlib.sha256(data).hexdigest()
            task["file_version"] = version
            folder = app_home() / "paper_files"
            folder.mkdir(exist_ok=True)
            path = folder / (version + "-" + task["file"])
            if not path.is_file():
                tmp = path.with_suffix(".tmp")
                tmp.write_bytes(data)
                tmp.replace(path)
        except OSError:
            # Losing a cache copy must not prevent hand-in or writing the report.
            continue
    return questions


def _still_open(sitting: dict | None) -> bool:
    return bool(sitting) and not sitting.get("finished") and not past_grace(float(sitting["deadline"]))


def _start(state: dict, session: dict, restart: bool) -> dict:
    own = state["papers"].get(session["id"])
    if isinstance(own, dict):
        if not own.get("finished") and not _still_open(own):
            _finish(state, own, own.get("progress", {}).get("answers") or {}, None)
        if not restart or not own.get("finished"):
            return _view(own)
    variant = new_variant(session["id"])
    sitting = {
        "student_id": session["id"],
        "name": session["name"],
        "token": variant["token"],
        "started": variant["started"],
        "deadline": variant["deadline"] / 1000,
        "finished": False,
        "result": None,
        "progress": {},
        "reported": False,
    }
    state["papers"][session["id"]] = sitting
    _save(state)
    return variant


def _resume(state: dict, session: dict, token: str) -> dict:
    own = state["papers"].get(session["id"])
    if isinstance(own, dict) and own["token"] == token:
        if not own.get("finished") and not _still_open(own):
            _finish(state, own, own.get("progress", {}).get("answers") or {}, None)
        return _view(own)
    raise ControlError("Войди в свой аккаунт и открой свой вариант.")


def _report_token() -> str:
    found = os.environ.get("CONTROL_REPORT_TOKEN", "").strip()
    if found:
        return found
    for path in (ROOT / "report_token", ROOT / "secrets" / "report_token"):
        try:
            if path.is_file():
                return path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
    return ""


def _report_url() -> str:
    return os.environ.get("CONTROL_REPORT_URL", "https://77.90.25.82/api/control/report").strip()


def _flush_safe() -> None:
    try:
        flush_outbox(app_home() / "outbox", _report_url(), _report_token())
    except Exception:
        traceback.print_exc()


def _outbox_loop() -> None:
    while True:
        _flush_safe()
        time.sleep(20)


def _mail_enabled() -> bool:
    return bool(_report_url() and _report_token())


def _queue_mail(name: str, text: str) -> str:
    if not _mail_enabled():
        return "disabled"
    try:
        enqueue_report(app_home() / "outbox", name, text)
    except OSError:
        return "failed"
    threading.Thread(target=_flush_safe, daemon=True).start()
    return "queued"


def _safe_filename(name: str) -> str:
    cleaned = "".join(ch for ch in name if ch not in '\\/:*?"<>|\r\n\t').strip()
    return cleaned[:80] or "ученик"


def save_report(name: str, text: str) -> Path:
    folder = desktop_dir()
    stamp = time.strftime("%Y-%m-%d %H%M%S")
    title = f"Контрольная {_safe_filename(name)} {stamp}"
    path = folder / f"{title}.txt"
    while True:
        try:
            with path.open("x", encoding="utf-8") as handle:
                handle.write(text)
            return path
        except FileExistsError:
            path = folder / f"{title} {secrets.token_hex(3)}.txt"


def _finish(state: dict, sitting: dict, answers: dict, drafts: dict | None) -> dict:
    if sitting.get("finished") and isinstance(sitting.get("result"), dict):
        return dict(sitting["result"])
    used = drafts if isinstance(drafts, dict) else sitting.get("progress", {}).get("drafts") or {}
    graded = answers if isinstance(answers, dict) else {}
    result = reject_bare_answers(
        grade_variant(sitting["student_id"], sitting["token"], graded),
        graded,
        used,
    )
    result["finished"] = True
    result["deadline"] = round(sitting["deadline"] * 1000)
    result["expired"] = result["now"] >= result["deadline"]
    pupil = sitting.get("name") or "ученик"
    text = report_text(pupil, result, graded, used)
    try:
        path = save_report(pupil, text)
        result["saved_to"] = str(path)
    except OSError as exc:
        result["save_error"] = "Работа проверена, но файл на рабочий стол не записался: " + str(exc)
    result["report_status"] = _queue_mail(pupil, text)
    sitting["finished"] = True
    sitting["questions"] = _keep_questions(sitting)
    sitting["progress"] = clean_progress({
        "answers": graded, "drafts": used,
        "savedAt": int(time.time() * 1000),
        "current": sitting.get("progress", {}).get("current", 0),
    })
    sitting["reported"] = result["report_status"] == "queued"
    sitting["result"] = result
    _save(state)
    return result


def _grade(state: dict, session: dict, token: str, payload: dict) -> dict:
    sitting = state["papers"].get(session["id"])
    if not isinstance(sitting, dict) or sitting.get("token") != token:
        raise ControlError("Эта контрольная уже другая. Обнови страницу.")
    replay = sitting.get("finished") and isinstance(sitting.get("result"), dict)
    if replay:
        result = dict(sitting["result"])
    else:
        progress = sitting.get("progress") if isinstance(sitting.get("progress"), dict) else {}
        bank = variant_bank(session["id"], token) if "editedAt" in payload else None
        graded, drafts = submission_for_grade(progress, payload, float(sitting["deadline"]), time.time(), bank)
        result = _finish(state, sitting, graded, drafts)
        if payload.get("sync_submission") is True and "editedAt" in payload:
            return {**result, "progress": sitting["progress"], "submitted": True}
    if payload.get("sync_submission") is True and (replay or result["expired"]):
        return {**result, "progress": sitting.get("progress", {})}
    return result


def _progress(state: dict, session: dict, token: str, payload: dict) -> dict:
    sitting = state["papers"].get(session["id"])
    if not isinstance(sitting, dict) or sitting.get("token") != token:
        return {"ok": False, "expired": False, "state": "missing"}
    if sitting.get("finished"):
        return {"ok": False, "expired": False, "state": "finished"}
    if time.time() > float(sitting["deadline"]):
        if past_grace(float(sitting["deadline"])):
            progress = sitting.get("progress") if isinstance(sitting.get("progress"), dict) else {}
            _finish(state, sitting, progress.get("answers") or {}, progress.get("drafts") or {})
        return {"ok": False, "expired": True, "state": "expired"}
    bank = variant_bank(session["id"], token) if "editedAt" in payload else None
    incoming = clean_progress(payload, bank)
    previous = sitting.get("progress") or {}
    if "editedAt" not in incoming and progress_is_stale(previous, incoming):
        return {"ok": False, "expired": False, "state": "stale"}
    sitting["progress"] = merge_progress(clean_progress(previous, bank), incoming)
    _save(state)
    return progress_reply("saved", incoming, sitting["progress"])


def _playground(payload: dict, cancel=None) -> dict:
    source = str(payload.get("code") or "").replace("\r\n", "\n")
    stdin = str(payload.get("stdin") or "").replace("\r\n", "\n")
    filename = str(payload.get("filename") or "")
    file_text = str(payload.get("file") or "").replace("\r\n", "\n")
    if len(source) > 80_000 or len(stdin) > 80_000 or len(file_text) > 1_500_000:
        return {"ok": False, "detail": "Слишком большой код, ввод или файл."}
    if not source.strip():
        return {"ok": False, "detail": "Напиши программу."}
    syntax = explain_syntax(source)
    if syntax:
        return {"ok": False, "status": "syntax", "line": syntax.line, "detail": syntax.explanation}
    blocked = find_forbidden(source, allow_open=bool(filename.strip()))
    if blocked:
        return {"ok": False, "status": "forbidden", "line": blocked.line, "detail": blocked.explanation}
    if not PLAY_SLOTS.acquire(timeout=PLAY_WAIT):
        return {"ok": False, "detail": "Сейчас много запусков. Подожди пару секунд и нажми ещё раз."}
    started = time.perf_counter()
    try:
        result = run_playground(source, stdin, filename, file_text, timeout=8.0, cancel=cancel)
    finally:
        PLAY_SLOTS.release()
    parts_ok = result.returncode == 0 and not result.timed_out
    return {
        "ok": True,
        "status": "timeout" if result.timed_out else ("error" if result.returncode else "ok"),
        "stdout": result.stdout,
        "stderr": result.stderr,
        "translation": russian_traceback(result.stderr),
        "line": result.error_line,
        "detail": result.error_message,
        "elapsed_ms": round((time.perf_counter() - started) * 1000),
        "ran": parts_ok,
    }


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:
        return

    def _cookies(self) -> dict[str, str]:
        found = {}
        for part in (self.headers.get("Cookie") or "").split(";"):
            if "=" not in part:
                continue
            key, value = part.split("=", 1)
            found[key.strip()] = unquote(value.strip())
        return found

    def _json(self, payload: dict, status: int = 200, cookies: list[tuple[str, str, bool]] | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value, httponly in cookies or []:
            flag = "HttpOnly; " if httponly else ""
            self.send_header("Set-Cookie", f"{name}={value}; {flag}Path=/; SameSite=Lax")
        self.end_headers()
        self.wfile.write(body)

    def _bytes(self, body: bytes, content_type: str, download: str = "") -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{download}"')
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self, limit: int) -> dict:
        length = int(self.headers.get("Content-Length") or "0")
        if length < 0 or length > limit:
            raise ControlError("Слишком большой запрос")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ControlError("Некорректный запрос")
        if not isinstance(payload, dict):
            raise ControlError("Некорректный запрос")
        return payload

    def _session(self, state: dict) -> dict | None:
        token = self._cookies().get("student", "")
        session = state["sessions"].get(token)
        return session if isinstance(session, dict) else None

    def _csrf_ok(self, session: dict) -> bool:
        sent = self.headers.get("X-CSRF-Token") or ""
        return secrets.compare_digest(sent, str(session.get("csrf") or ""))

    def do_GET(self) -> None:
        try:
            self._get()
        except ControlError as exc:
            self._json({"detail": str(exc)}, 400)
        except Exception:
            traceback.print_exc()
            self._json({"detail": "Внутренняя ошибка."}, 500)

    def do_POST(self) -> None:
        try:
            self._post()
        except ControlError as exc:
            self._json({"detail": str(exc)}, 400)
        except Exception:
            if peer_closed(self.connection):
                return
            traceback.print_exc()
            self._json({"detail": "Внутренняя ошибка."}, 500)

    def _get(self) -> None:
        path = urlparse(self.path).path
        if path in {"/", "/control"}:
            html = (WEB / "control.html").read_text(encoding="utf-8")
            delivery = (
                "Копия встанет в очередь на отправку учителю."
                if _mail_enabled() else "Передай файл учителю самостоятельно."
            )
            html = html.replace("<!--OFFLINE_NOTE-->", f"<p>После сдачи на рабочем столе появится файл работы. {delivery}</p>")
            self._bytes(html.encode("utf-8"), "text/html; charset=utf-8")
            return
        if path == "/api/site":
            self._json({"practice": False})
            return
        if path == "/api/student/me":
            with STATE_LOCK:
                session = self._session(_load())
            if not session:
                self._json({"ok": False})
                return
            self._json({"ok": True, "student": session.get("name") or "", "student_id": session["id"]})
            return
        if path == "/api/student/account":
            name = " ".join(((parse_qs(urlparse(self.path).query).get("student") or [""])[0]).split())
            with STATE_LOCK:
                accounts = _load().get("accounts") or {}
            encoded = accounts.get(name.casefold()) if name else None
            self._json({
                "ok": True,
                "exists": bool(encoded),
                "has_password": bool(encoded),
                "student": name,
            })
            return
        if path == "/favicon.svg":
            icon = WEB / "favicon.svg"
            if icon.is_file():
                self._bytes(icon.read_bytes(), "image/svg+xml")
                return
        if path.startswith("/api/control/file/"):
            name = unquote(path.removeprefix("/api/control/file/")).strip("/")
            version = (parse_qs(urlparse(self.path).query).get("v") or [""])[0]
            if not re.fullmatch(r"[a-zA-Z0-9_-]+\.txt", name) or (version and not re.fullmatch("[0-9a-f]{64}", version)):
                self._json({"detail": "Файл не найден"}, 404)
                return
            cached = app_home() / "paper_files" / (version + "-" + name)
            file_path = cached if version and cached.is_file() else task_file(name)
            if file_path is None:
                self._json({"detail": "Файл не найден"}, 404)
                return
            data = file_path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
            if version and hashlib.sha256(data).hexdigest() != version:
                self._json({"detail": "Эта версия файла недоступна."}, 404)
                return
            self._bytes(data, "text/plain; charset=utf-8", name)
            return
        if path.startswith("/static/"):
            self._static(WEB, path.removeprefix("/static/"))
            return
        if path.startswith("/vendor/"):
            self._static(WEB / "vendor", path.removeprefix("/vendor/"))
            return
        self._json({"detail": "Страница не найдена"}, 404)

    def _static(self, root: Path, rel: str) -> None:
        target = (root / rel).resolve()
        if root.resolve() not in target.parents or not target.is_file():
            self._json({"detail": "Страница не найдена"}, 404)
            return
        kind = {
            ".css": "text/css; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".svg": "image/svg+xml",
            ".html": "text/html; charset=utf-8",
        }.get(target.suffix, "application/octet-stream")
        self._bytes(target.read_bytes(), kind)

    def _post(self) -> None:
        path = urlparse(self.path).path
        limit = {
            "/api/playground": 2_000_000,
            "/api/debug": 2_000_000,
            "/api/control/grade": PAPER_BODY_LIMIT,
            "/api/control/validate": PAPER_BODY_LIMIT,
            "/api/control/progress": PAPER_BODY_LIMIT,
        }.get(path, 8_192)
        payload = self._read_json(limit)
        if path == "/api/debug":
            self._json(debug_pool.handle(payload, "desktop"))
            return
        if path == "/api/playground":
            self._json(_playground(payload, cancel=lambda: peer_closed(self.connection)))
            return
        with STATE_LOCK:
            state = _load()
            if path in {"/api/student/session", "/api/student/login", "/api/student/register", "/api/student/claim"}:
                name = _clean_name(payload.get("student"))
                password = _clean_password(payload.get("password"))
                key = _account_key(name)
                encoded = (state.get("accounts") or {}).get(key)
                if path == "/api/student/register":
                    if encoded:
                        self._json({"detail": "Такое имя уже занято. Войди со своим паролем.", "code": "taken"}, 409)
                        return
                    state["accounts"][key] = hash_pin(password)
                elif path == "/api/student/claim":
                    if not encoded:
                        state["accounts"][key] = hash_pin(password)
                    else:
                        self._json({"detail": "У этого имени уже есть пароль. Войди.", "code": "taken"}, 409)
                        return
                else:
                    if not encoded:
                        self._json({"detail": "Нет такого аккаунта. Сначала зарегистрируйся.", "code": "missing"}, 400)
                        return
                    if not verify_pin(password, encoded):
                        self._json({"detail": "Неверный пароль.", "code": "bad_password"}, 403)
                        return
                token, csrf = _open_session(state, name)
                _save(state)
                self._json(
                    {"ok": True, "student": name, "student_id": _student_id(name), "csrf": csrf},
                    cookies=[("student", token, True), ("student_csrf", csrf, False)],
                )
                return
            if path == "/api/student/logout":
                token = self._cookies().get("student", "")
                if token:
                    state["sessions"].pop(token, None)
                    _save(state)
                self._json(
                    {"ok": True},
                    cookies=[("student", "", True), ("student_csrf", "", False)],
                )
                return
            session = self._session(state)
            if not session:
                self._json({"detail": "Сначала войди в аккаунт."}, 401)
                return
            if not self._csrf_ok(session):
                self._json({"detail": "Обнови страницу и попробуй ещё раз."}, 403)
                return
            if path == "/api/control/start":
                result = _start(state, session, bool(payload.get("restart")))
                self._json(result)
                return
            if path == "/api/control/resume":
                result = _resume(state, session, str(payload.get("token") or ""))
                self._json(result)
                return
            if path == "/api/control/validate":
                token = str(payload.get("token") or "")
                sitting = state["papers"].get(session["id"])
                if (not sitting or sitting["token"] != token or sitting["finished"]
                        or time.time() >= float(sitting["deadline"])):
                    raise ControlError("Проверить заполнение можно только во время своей контрольной.")
                self._json(validate_submission(session["id"], token, payload))
                return
            if path == "/api/control/progress":
                result = _progress(state, session, str(payload.get("token") or ""), payload)
                self._json(result)
                return
            if path == "/api/control/grade":
                result = _grade(state, session, str(payload.get("token") or ""), payload)
                self._json(result)
                return
        self._json({"detail": "Страница не найдена"}, 404)


def main() -> None:
    if _mail_enabled():
        threading.Thread(target=_outbox_loop, name="control-outbox", daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    print(f"PORT {server.server_address[1]}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
