from __future__ import annotations

import csv
import hashlib
import json
import os
import shutil
import sqlite3
import threading
import time
import traceback
from html import escape
from http.cookies import SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from checker.access import practice_open, set_practice_open
from checker.drafts import DraftLimit, read_drafts, recover_drafts, save_draft
from checker.assets import accepts_gzip, catalog_bytes, static_bytes
from checker.auth import cookie_flags, hash_token, pin_fingerprint, verify_pin
from checker.backup import JournalTooLarge, RestoreBusy, restore_journal, restore_sqlite, sqlite_backup
from checker.config import get_config, reset_config
from checker.control import (
    BY_ID,
    PAPER_BODY_LIMIT,
    ControlDraftChanged,
    ControlError,
    capture_paper,
    compare_output,
    paper_bank,
    progress_reply,
    public_task,
    submission_for_grade,
    clean_progress,
    grade_variant,
    reject_bare_answers,
    CONTROL_GRACE_SECONDS,
    annotate_review,
    new_variant,
    papers_text,
    past_grace,
    resume_variant,
    review_program,
    task_file,
    validate_submission,
    variant_bank,
)
from checker.explain import deepen_explanation
from checker.mentor import add_mentor
from checker.grade import grade_solution
from checker.logic import normalize, same_answer
from checker.mailer import REPORT_BODY_LIMIT, ingest_report, report_text, schedule_control_mail
from checker import ans_review, mentor_retry, mentor_wait
from checker.tutor import ALLOWED_ACTIONS, ask_tutor, build_idea_steps, tutor_status
from checker.tutor_live import read_tutor_request, save_tutor_reply
from checker.sandbox import run_playground, run_student
from checker.debugger import debug_pool
from checker.safety import find_forbidden
from checker.syntax import explain_syntax, russian_traceback
from checker.http_security import RateLimiter, client_ip, origin_allowed, parse_content_length, peer_closed
from checker.observability import bump, log_event, new_request_id, snapshot
from checker.problems import get_problem, list_summaries, list_topics


def content_disposition(disposition: str, filename: str) -> str:
    fallback = filename.encode("ascii", "replace").decode("ascii").replace('"', "")
    return f"{disposition}; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename)}"
from checker.runner import RunnerError
from checker.solutions import SOLUTION_UNLOCK_FAILURES, build_solution, solution_source
from checker.store import (
    AmbiguousJournalStudent,
    DuplicateSubmission,
    ExamChanged,
    JournalFileError,
    JournalLoginConflict,
    StudentAuthError,
    active_assessment,
    checked_submission,
    claim_student,
    create_teacher_session,
    list_student_accounts,
    login_student,
    register_student,
    save_student_account,
    export_attempts,
    export_backup_json,
    export_csv,
    get_attempt,
    get_student_session,
    get_teacher_session,
    teacher_discussions,
    import_journal,
    init_store,
    latest_attempt,
    latest_control_records,
    list_attempts,
    control_bank_row,
    control_editor_open,
    control_file_copy,
    finish_control_sitting,
    get_control_sitting,
    list_expired_control_sittings,
    student_display_name,
    live_exam,
    problem_attempt_count,
    failed_attempt_count,
    probe_write,
    save_control_progress,
    save_control_sitting,
    record_attempt,
    record_solution_view,
    solution_view_count,
    list_solution_views,
    revoke_student_session,
    revoke_teacher_session,
    start_exam,
    student_attempts,
    student_exam,
    student_program,
    student_progress,
    summarize,
    update_exam,
)
from checker.version import version_info, version_line

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
_RATE = RateLimiter()
_GRADE_GATE: threading.BoundedSemaphore | None = None
_GRADE_GATE_LOCK = threading.Lock()
_SUBMISSION_LOCK = threading.Lock()
_SUBMISSIONS_RUNNING: set[tuple[str, str]] = set()
_PLAY_SLOTS = 3
_PLAY_GATE = threading.BoundedSemaphore(_PLAY_SLOTS)
_PLAY_CLASS_WAIT = 1.5
_PLAY_TIMEOUT = 8.0


def _problem_file(relative: str) -> Path | None:
    root = (ROOT / "data").resolve()
    path = (root / relative).resolve()
    return path if root in path.parents and path.is_file() else None


def _file_preview(relative: str) -> str:
    """A small excerpt of a public data file, even for single-line EGE 24 inputs."""
    if Path(relative).suffix.lower() not in {".csv", ".txt"}:
        return ""
    try:
        path = _problem_file(relative)
        if not path:
            return ""
        with path.open("rb") as stream:
            start = stream.read(4096).decode("utf-8-sig", errors="ignore")
    except OSError:
        return ""
    return "\n".join(line[:160] + ("…" if len(line) > 160 else "") for line in start.splitlines()[:4])


def _playground_response(payload: dict, cancel=None, *, files=None) -> dict:
    if not isinstance(payload, dict):
        raise TypeError("expected an object")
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
    # A zero-byte upload is still a valid readable file.  Use the filename to
    # distinguish "no upload" from an intentionally empty upload.
    blocked = find_forbidden(source, allow_open=bool(files or filename.strip()))
    if blocked:
        return {"ok": False, "status": "forbidden", "line": blocked.line, "detail": blocked.explanation}
    started = time.perf_counter()
    if files is None:
        result = run_playground(source, stdin, filename, file_text, timeout=_PLAY_TIMEOUT, cancel=cancel)
    else:
        result = run_student(source, stdin, timeout=_PLAY_TIMEOUT, files=files, cancel=cancel)
    elapsed = time.perf_counter() - started
    return {
        "ok": True,
        "status": "timeout" if result.timed_out else ("error" if result.returncode else "ok"),
        "stdout": result.stdout,
        "stderr": result.stderr,
        "translation": russian_traceback(result.stderr),
        "line": result.error_line,
        "detail": result.error_message,
        "elapsed_ms": round(elapsed * 1000),
    }


def _practice_response(payload: dict, cancel) -> dict:
    """Run one public example or custom input, without grading or saving."""
    if not isinstance(payload, dict) or set(payload) - {"code", "stdin", "problem_id", "example"}:
        raise ValueError
    try:
        problem = get_problem(payload.get("problem_id"))
    except KeyError:
        raise ValueError("Unknown problem") from None
    files = problem.files
    example = None
    if "example" in payload:
        index = payload["example"]
        sample = problem.example_file(index)
        example = problem.examples[index]
        if sample:
            files = [sample]
        payload["stdin"] = "" if sample else example.stdin
    result = _playground_response(payload, cancel, files=files)
    if example and result["ok"] and result["status"] == "ok":
        got, expected = result["stdout"], example.stdout
        result["matches"] = same_answer(got, expected)
        if not result["matches"]:
            actual, wanted = normalize(got), normalize(expected)
            pos = next((i for i, (a, b) in enumerate(zip(actual, wanted)) if a != b),
                       min(len(actual), len(wanted)))
            result["difference"] = {
                "line": actual.count("\n", 0, pos) + 1,
                "column": pos - actual.rfind("\n", 0, pos),
                "got": actual[pos:pos + 1],
                "expected": wanted[pos:pos + 1],
            }
    return result


def _review_response(payload: dict, cancel) -> dict:
    if not isinstance(payload, dict) or set(payload) != {"attempt_id", "task_id"}:
        raise ValueError
    attempt_id, task_id = payload["attempt_id"], payload["task_id"]
    if (type(attempt_id) is not int or not 0 < attempt_id < 2**63
            or not isinstance(task_id, str) or not task_id):
        raise ValueError
    attempt = get_attempt(attempt_id)
    if not attempt or attempt["problem_id"] != "control":
        raise ControlError("Сданная контрольная не найдена.")
    program, answer = review_program(attempt["code"], task_id)
    version = program.pop("file_version")
    if version:
        data = control_file_copy(program["filename"], version)
        if not isinstance(data, bytes) or hashlib.sha256(data).hexdigest() != version:
            raise ControlError("Файл из сданной работы недоступен. Запуск отменён.")
        program["file"] = data.decode("utf-8")
    result = _playground_response(program, cancel)
    if result.get("status") == "ok":
        result["comparison"] = compare_output(result["stdout"], answer)
    return result


def _gate() -> threading.BoundedSemaphore:
    global _GRADE_GATE
    with _GRADE_GATE_LOCK:
        if _GRADE_GATE is None:
            _GRADE_GATE = threading.BoundedSemaphore(get_config().grade_concurrency)
        return _GRADE_GATE


def _teacher_pin() -> str:
    cfg = get_config()
    return cfg.teacher_pin or ""


def _pin_ok(pin: str) -> bool:
    cfg = get_config()
    if cfg.teacher_pin_hash:
        return verify_pin(pin, cfg.teacher_pin_hash)
    if cfg.teacher_pin and not cfg.is_production:
        return pin == cfg.teacher_pin
    return False


def _fingerprint() -> str:
    cfg = get_config()
    secret = cfg.teacher_pin_hash or cfg.teacher_pin or "unset"
    return pin_fingerprint(secret)


class BoundedThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, addr, handler, thread_limit: int = 32):
        # A class can connect at once. Allow a full group in the listen backlog
        # while the accept loop dispatches workers, keeping the worker cap below.
        self.request_queue_size = max(self.request_queue_size, thread_limit)
        super().__init__(addr, handler)
        self.mentor_capacity = thread_limit // 3
        self._sema = threading.BoundedSemaphore(thread_limit)

    def process_request(self, request, client_address):
        # A browser can request the next card as soon as it has the complete
        # response, while the last worker is still logging it. Let one
        # accepted socket wait briefly. Do not start extra threads.
        if not self._sema.acquire(timeout=0.05):
            try:
                request.sendall(b"HTTP/1.0 503 Service Unavailable\r\nRetry-After: 1\r\n"
                                b"Content-Length: 0\r\nConnection: close\r\n\r\n")
            except OSError:
                pass
            try:
                request.close()
            except OSError:
                pass
            bump("http_503")
            return
        # ThreadingHTTPServer normally starts a worker here.  Calling the
        # handler directly (as this class used to) made every long-running
        # code check block the whole HTTP server despite a configured thread
        # limit.  Keep the connection cap, then hand off to ThreadingMixIn.
        try:
            super().process_request(request, client_address)
        except Exception:
            self._sema.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            self.finish_request(request, client_address)
        except Exception:
            self.handle_error(request, client_address)
        finally:
            try:
                self.shutdown_request(request)
            finally:
                self._sema.release()


class Handler(SimpleHTTPRequestHandler):
    def _control(self, path: str, raw: bytes) -> None:
        session = self._student()
        if not session:
            self._send_json({"detail": "Сначала войди в аккаунт."}, 401)
            return
        if not self._csrf_ok(session["csrf_hash"]):
            self._send_json({"detail": "Обнови страницу и попробуй ещё раз."}, 403)
            return
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except (json.JSONDecodeError, TypeError, UnicodeDecodeError):
            self._send_json({"detail": "Некорректный запрос"}, 400)
            return
        if not isinstance(payload, dict):
            self._send_json({"detail": "Некорректный запрос"}, 400)
            return
        student_id = session["student_id"]
        if path == "/api/control/validate":
            # Inspecting fields must never use up the budget for actually handing in.
            allowed = _RATE.allow_many([
                (f"control-validate:{student_id}", 12),
                ("control-validate-all", 400),
            ])
        elif path == "/api/control/progress":
            allowed = _RATE.allow_many([
                (f"control-progress:{student_id}", 40),
                # Thirty students saving at the personal cap must still all fit.
                (f"control-progress-ip:{self._client_ip()}", 1600),
                ("control-progress-all", 1600),
            ])
        else:
            allowed = _RATE.allow_many([
                (f"control:{student_id}", 40),
                (f"control-ip:{self._client_ip()}", 400),
                ("control-all", 400),
            ])
        if not allowed:
            bump("http_429")
            self._send_json({"detail": "Слишком много запросов. Подожди минуту."}, 429)
            return
        try:
            if path == "/api/control/start":
                result = self._control_start(session, bool(payload.get("restart")))
            elif path == "/api/control/resume":
                result = self._control_open(session, str(payload.get("token") or ""))
            elif path == "/api/control/validate":
                token = str(payload.get("token") or "")
                if not control_editor_open(student_id, token):
                    raise ControlError("Проверить заполнение можно только во время своей контрольной.")
                result = validate_submission(student_id, token, payload, paper_bank(control_bank_row(student_id, token)))
            elif path == "/api/control/progress":
                self._control_progress(session, str(payload.get("token") or ""), payload)
                return
            else:
                result = self._control_grade(session, str(payload.get("token") or ""), payload)
        except ControlError as exc:
            self._send_json({"detail": str(exc)}, 400)
            return
        except sqlite3.Error:
            bump("store_fail")
            log_event("control_store_fail", request_id=self.request_id)
            self._send_json({"detail": "Не удалось сохранить работу. Попробуй ещё раз."}, 503)
            return
        self._send_json(result)

    def _control_sitting(self, student_id: str, token: str) -> dict | None:
        # A browser can be shared by an entire class. Only the owner may resume a paper.
        own = get_control_sitting(student_id)
        return own if own and own["token"] == token else None

    def _control_open(self, session: dict, token: str) -> dict:
        sitting = self._control_sitting(session["student_id"], token)
        if not sitting:
            raise ControlError("Войди в свой аккаунт и открой свой вариант.")
        if not sitting.get("finished_at") and past_grace(float(sitting["deadline"])):
            return self._finalize_expired(session, sitting)
        return self._control_resume(sitting)

    def _sweep_expired_controls(self) -> None:
        for sitting in list_expired_control_sittings(CONTROL_GRACE_SECONDS):
            try:
                self._finalize_expired(None, sitting)
            except ControlError:
                continue

    def _control_start(self, session: dict, restart: bool = False) -> dict:
        self._sweep_expired_controls()
        student_id = session["student_id"]
        own = get_control_sitting(student_id)
        if own and (not restart or not own.get("finished_at")):
            return self._control_open(session, own["token"])
        result = new_variant(student_id)
        bank, files = capture_paper(result["tasks"])
        saved = save_control_sitting(
            student_id, result["token"], result["started"], result["deadline"] / 1000,
            previous_token=own["token"] if own else None, bank=bank, files=files,
        )
        if not saved:
            # A second tab obtained the same pupil's paper first.
            current = get_control_sitting(student_id)
            if not current:
                raise ControlError("Вариант изменился. Обнови страницу.")
            return self._control_open(session, current["token"])
        result["tasks"] = [public_task(key, bank) for key in bank]
        return result

    def _control_progress(self, session: dict, token: str, payload: dict) -> None:
        bank = paper_bank(control_bank_row(session["student_id"], token))
        if "editedAt" in payload:
            bank = variant_bank(session["student_id"], token, bank)
        incoming = clean_progress(payload, bank)
        status, saved = save_control_progress(session["student_id"], token, incoming, bank)
        if status == "expired":
            sitting = self._control_sitting(session["student_id"], token)
            if sitting and past_grace(float(sitting["deadline"])):
                self._finalize_expired(session, sitting)
        self._send_json(progress_reply(status, incoming, saved))

    def _control_resume(self, sitting: dict) -> dict:
        view = resume_variant(sitting["student_id"], sitting["token"], paper_bank(sitting), sitting["deadline"])
        if sitting.get("finished_at") and sitting.get("result_json"):
            result = self._finished_paper(sitting, sync=True)
            for key in ("tasks", "token", "now", "deadline", "limits"):
                result[key] = view[key]
            return result
        return self._with_progress(view, sitting)

    def _with_progress(self, result: dict, sitting: dict | None) -> dict:
        raw = sitting.get("progress_json") if sitting else None
        if not raw:
            return result
        try:
            progress = json.loads(raw)
        except json.JSONDecodeError:
            return result
        if isinstance(progress, dict):
            result["progress"] = progress
        return result

    def _saved_progress(self, sitting: dict | None) -> dict:
        if not sitting or not sitting.get("progress_json"):
            return {}
        try:
            progress = json.loads(sitting["progress_json"])
        except json.JSONDecodeError:
            return {}
        return progress if isinstance(progress, dict) else {}

    def _control_review(self, result: dict, given: dict, drafts: dict, bank: dict | None) -> list[dict]:
        review = []
        for item in result["results"]:
            task = (BY_ID if bank is None else bank)[item["id"]]
            question = public_task(item["id"], bank)
            draft = drafts.get(item["id"]) if isinstance(drafts, dict) else None
            code = draft.get("code") if isinstance(draft, dict) and isinstance(draft.get("code"), str) else ""
            stdin = draft.get("stdin") if isinstance(draft, dict) and isinstance(draft.get("stdin"), str) else ""
            parts = task.get("parts") or []
            part_marks = item.get("parts")
            raw = given.get(item["id"], "")
            if parts and isinstance(part_marks, list):
                if isinstance(raw, dict):
                    values = raw
                elif isinstance(raw, list):
                    values = {part["key"]: raw[index] if index < len(raw) else "" for index, part in enumerate(parts)}
                else:
                    values = {}
                for index, part in enumerate(parts):
                    row = {
                        "id": item["id"],
                        "part": part["key"],
                        "topic": task.get("topic", ""),
                        "title": f"{task.get('title', item['id'])} · {part['label']}",
                        "answer": str(values.get(part["key"], "")),
                        "ok": bool(part_marks[index]) if index < len(part_marks) else False,
                    }
                    row["grading"] = {"expected": task["answer"][index]}
                    if index == 0:
                        row["code"] = code
                        row["stdin"] = stdin
                        row["grading"]["question"] = question
                    if item.get("needs_code"):
                        row["needs_code"] = True
                        row["code_issue"] = item.get("code_issue")
                    review.append(row)
                continue
            review.append({
                "id": item["id"],
                "topic": task.get("topic", ""),
                "title": task.get("title", item["id"]),
                "answer": str(raw if type(raw) in (str, int) else ""),
                "ok": bool(item["ok"]),
                "code": code,
                "stdin": stdin,
                "grading": {"expected": task["answer"], "question": question},
                **({"needs_code": True, "code_issue": item.get("code_issue")} if item.get("needs_code") else {}),
            })
        return review

    def _finished_paper(self, sitting: dict, sync: bool) -> dict:
        result = json.loads(sitting["result_json"])
        result["finished"] = True
        return self._with_progress(result, sitting) if sync else result

    def _store_finish(self, session: dict | None, sitting: dict, result: dict, given: dict, drafts: dict,
                      bank: dict | None, *, sync: bool = False, combined: bool = False) -> dict:
        student_id = sitting["student_id"]
        result["deadline"] = round(sitting["deadline"] * 1000)
        if session and session.get("student_id") == student_id:
            name = session["student"]
            session_id = session.get("session_id")
        else:
            name = student_display_name(student_id) or "ученик"
            session_id = None
        # A failed autosave must not make resume show a different submission
        # from the one marked in the journal. Keep the last active tab index.
        progress = clean_progress({
            "answers": given, "drafts": drafts,
            "current": self._saved_progress(sitting).get("current", 0),
            "savedAt": int(time.time() * 1000),
        }, bank)
        previous = finish_control_sitting(
            student_id, sitting["token"], result, name=name, session_id=session_id,
            review=json.dumps(self._control_review(result, given, drafts, bank), ensure_ascii=False), progress=progress,
            expected_progress_json=sitting["progress_json"],
        )
        if previous is not None:
            return self._finished_paper(previous, sync)
        self._mail_control(name, result, given, drafts, bank)
        if sync and combined:
            return {**result, "progress": progress, "submitted": True}
        if sync and result["expired"]:
            return {**result, "progress": progress}
        return result

    def _mail_control(self, name: str, result: dict, given: dict, drafts: dict, bank: dict | None) -> None:
        try:
            schedule_control_mail(name, report_text(name, result, given, drafts, bank))
        except Exception:
            log_event("mail_fail", error="schedule")

    def _finalize_expired(self, session: dict | None, sitting: dict) -> dict:
        fresh = get_control_sitting(str(sitting["student_id"]))
        if not fresh or fresh["token"] != sitting["token"]:
            raise ControlError("Вариант изменился. Обнови страницу.")
        if fresh.get("finished_at") and fresh.get("result_json"):
            return self._control_resume(fresh)
        bank = paper_bank(fresh)
        progress = clean_progress(self._saved_progress(fresh), bank)
        saved, drafts = progress["answers"], progress["drafts"]
        result = reject_bare_answers(grade_variant(fresh["student_id"], fresh["token"], saved, bank), saved, drafts)
        result["finished"] = True
        result["expired"] = True
        result = self._store_finish(session, fresh, result, saved, drafts, bank, sync=True)
        view = resume_variant(fresh["student_id"], fresh["token"], bank, fresh["deadline"])
        for key in ("tasks", "token", "now", "deadline", "limits"):
            result[key] = view[key]
        return result

    def _control_grade(self, session: dict, token: str, payload: dict) -> dict:
        received = time.time()
        try:
            return self._grade_revision(session, token, payload, received)
        except ControlDraftChanged:
            if "savedAt" not in payload:
                raise
            # One overlapping autosave is normal. Recheck edit order against
            # the new snapshot, keeping the original hand-in time.
            return self._grade_revision(session, token, payload, received)

    def _grade_revision(self, session: dict, token: str, payload: dict, received: float) -> dict:
        student_id = session["student_id"]
        sitting = self._control_sitting(student_id, token)
        if not sitting:
            raise ControlError("Эта контрольная уже другая. Обнови страницу.")
        sync = payload.get("sync_submission") is True
        if sitting["finished_at"] and sitting["result_json"]:
            return self._finished_paper(sitting, sync)
        deadline = float(sitting["deadline"])
        bank = paper_bank(sitting)
        combined = "editedAt" in payload
        edit_bank = variant_bank(student_id, token, bank) if combined else bank
        graded, kept_drafts = submission_for_grade(self._saved_progress(sitting), payload, deadline, received, edit_bank)
        result = reject_bare_answers(grade_variant(student_id, token, graded, bank), graded, kept_drafts)
        result["finished"] = True
        result["expired"] = received >= deadline
        return self._store_finish(session, sitting, result, graded, kept_drafts, bank, sync=sync, combined=combined)

    def _editor_denial(self, session: dict | None, token: str, *, practice_file=False) -> str:
        # Both pages use the same runner. The control editor must belong to an
        # active paper, and cannot use its access to request practice files.
        if token:
            if session and not practice_file and control_editor_open(session["student_id"], token):
                return ""
            return "Проверь, что контрольная ещё идёт и открыт твой вариант."
        return "Сейчас открыта только контрольная." if self._practice_closed() else ""

    def _editor_allowed(self, session: dict | None, token: str, *, practice_file=False) -> bool:
        message = self._editor_denial(session, token, practice_file=practice_file)
        if not message:
            return True
        self._send_json({"ok": False, "detail": message}, 403)
        return False

    def _debug(self, raw: bytes) -> None:
        try:
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise ValueError
        except (ValueError, RecursionError):
            self._bad_request()
            return
        session = self._student()
        ip = self._client_ip()
        owner = f"student:{session['student_id']}" if session else f"guest:{ip}"
        start = payload.get("action") == "start"
        if payload.get("action") != "stop" and not _RATE.allow_many([
            (f"debug:{owner}", 600), (f"debug-ip:{ip}", 5000),
            *([(f"debug-start:{owner}", 24), ("debug-start-all", 200)] if start else []),
        ]):
            bump("http_429")
            self._send_json({"ok": False, "detail": "Слишком много команд отладки. Подожди минуту.",
                             "not_started": True}, 429)
            return
        scope = self.headers.get("X-Control-Token", "")
        practice_file = start and bool(payload.get("problem_id"))
        if payload.get("action") != "stop" and not self._editor_allowed(session, scope, practice_file=practice_file):
            return
        files = ()
        if practice_file:
            try:
                problem = get_problem(str(payload["problem_id"]))
                files = problem.files or ()
                if "example" in payload:
                    sample = problem.example_file(payload["example"])
                    if sample:
                        files = [sample]
            except ValueError:
                self._bad_request()
                return
            except KeyError:
                self._send_json({"detail": "Задача не найдена."}, 404)
                return

        def queued_denial():
            # The pupil may have signed out or the lesson may have ended
            # while this command waited for an execution slot.
            if peer_closed(self.connection):
                return "Соединение прервалось."
            current = self._student()
            if session and (not current or current["student_id"] != session["student_id"]):
                return "Войди в аккаунт ещё раз."
            return self._editor_denial(current, scope, practice_file=practice_file)

        result = debug_pool.handle(payload, owner, files, scope=scope, queued_denial=queued_denial)
        status = 403 if result.pop("access_denied", False) else 200
        self._send_json(result, status)

    def _playground(self, raw: bytes, path: str) -> None:
        review = path == "/api/teacher/control-run"
        practice = path == "/api/practice-run"
        session = self._teacher() if review else self._student()
        scope = self.headers.get("X-Control-Token", "")
        if review:
            if not session:
                self._send_json({"detail": "Нужен вход учителя"}, 401)
                return
            if not self._csrf_ok(session["csrf_hash"]):
                self._send_json({"detail": "Обновите страницу и повторите запуск."}, 403)
                return
            who = "teacher:" + session["session_id"]
        else:
            if not self._editor_allowed(session, scope, practice_file=practice):
                return
            who = session["student_id"] if session else self._client_ip()
        # One class often shares a single address, so the personal cap is what
        # stops a single student. The shared caps still keep thirty people
        # from starting hundreds of programs at once.
        if not _RATE.allow_many([
            (f"play:{who}", 20),
            (f"play-ip:{self._client_ip()}", 200),
            ("play-all", 200),
        ]):
            bump("http_429")
            self._send_json({"ok": False, "detail": "Слишком много запусков. Подожди минуту."}, 429)
            return
        # A class may press Run at the same time. Allow a short queue for
        # signed-in pupils without increasing concurrent Python processes.
        queued = not _PLAY_GATE.acquire(blocking=False)
        if queued and not _PLAY_GATE.acquire(timeout=_PLAY_CLASS_WAIT if session else 0.4):
            bump("http_503")
            self._send_json({"ok": False, "detail": "Сервер занят. Программа не запускалась. Повтори запуск через пару секунд."}, 503)
            return
        try:
            if queued:
                if peer_closed(self.connection):
                    return
                # The teacher may have closed practice, or a deadline may
                # have passed since this request joined the queue.
                current = self._teacher() if review else self._student()
                if session and (not current or current["session_id"] != session["session_id"]):
                    self._send_json({"ok": False, "detail": "Войди в аккаунт ещё раз."}, 401)
                    return
                if not review and not self._editor_allowed(current, scope, practice_file=practice):
                    return
                session = current
            if practice and session and active_assessment(session["student_id"]):
                self._send_json({"ok": False, "practice_assist": False,
                                 "detail": "Пробный запуск недоступен до конца работы."}, 403)
                return
            try:
                run = _playground_response
                if review:
                    run = _review_response
                elif practice:
                    run = _practice_response
                result = run(json.loads(raw.decode("utf-8")), lambda: peer_closed(self.connection))
                status = 200
            except ControlError as exc:
                result, status = {"ok": False, "detail": str(exc)}, 409
            except (UnicodeError, json.JSONDecodeError, TypeError, ValueError, RecursionError):
                result, status = {"ok": False, "detail": "Не удалось прочитать запрос."}, 400
            except Exception:
                if peer_closed(self.connection):
                    return
                log_event("playground_fail", error=traceback.format_exc(limit=6))
                result, status = {"ok": False, "detail": "Песочницу сейчас нельзя запустить."}, 500
        finally:
            _PLAY_GATE.release()
        self._send_json(result, status)

    def __init__(self, *args, _release=None, **kwargs):
        # _release is retained for backwards compatibility with older test
        # helpers. The server now releases the slot in the worker thread.
        self._release = _release
        self._headers_sent = False
        self._status = 0
        self.request_id = new_request_id()
        super().__init__(*args, directory=str(WEB), **kwargs)

    def finish(self) -> None:
        try:
            super().finish()
        finally:
            self._release = None

    def log_message(self, format, *args):
        return

    def _cfg(self):
        return get_config()

    def _client_ip(self) -> str:
        return client_ip(
            self.client_address[0],
            self.headers.get("X-Forwarded-For"),
            self._cfg().trusted_proxy_cidrs,
        )

    def _loopback(self) -> bool:
        return self.client_address[0] in {"127.0.0.1", "::1"}

    def _cookies(self) -> dict[str, str]:
        raw = self.headers.get("Cookie", "")
        jar = SimpleCookie()
        try:
            jar.load(raw)
        except Exception:
            return {}
        return {key: morsel.value for key, morsel in jar.items()}

    def _teacher(self) -> dict | None:
        return get_teacher_session(self._cookies().get("teacher", ""), _fingerprint())

    def _student(self) -> dict | None:
        return get_student_session(self._cookies().get("student", ""))

    def _practice_closed(self) -> bool:
        return not practice_open() and not self._teacher()

    def _help_restricted(self, session: dict) -> bool:
        return self._practice_closed() or bool(active_assessment(session["student_id"]))

    def _redirect(self, location: str) -> None:
        self.send_response(302)
        self._headers_sent = True
        self._status = 302
        self._security_headers()
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _security_headers(self, *, revalidate=False) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cache-Control", "private, no-cache" if revalidate else "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")
        self.send_header("X-Request-Id", self.request_id)

    def _set_cookie(self, name: str, value: str, max_age: int, httponly: bool = True) -> None:
        # Nginx terminates TLS. Use the configured public scheme, not the
        # plain HTTP connection from the proxy to this handler.
        secure = self._cfg().public_origin.lower().startswith("https://")
        self.send_header(
            "Set-Cookie",
            f"{name}={value}; {cookie_flags(secure=secure, max_age=max_age, httponly=httponly)}",
        )

    def _origin_ok(self, method: str) -> bool:
        return origin_allowed(
            self.headers.get("Origin", ""),
            self.headers.get("Referer", ""),
            self.headers.get("Host", ""),
            self._cfg().public_origin,
            loopback=self._loopback(),
            method=method,
        )

    def _csrf_ok(self, expected_hash: str) -> bool:
        got = self.headers.get("X-CSRF-Token", "")
        return bool(got) and hash_token(got) == expected_hash

    def do_HEAD(self) -> None:
        self._dispatch("HEAD")

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def _dispatch(self, method: str) -> None:
        start = time.monotonic()
        bump("requests")
        try:
            if method in {"GET", "HEAD"}:
                self._route_get(method)
            else:
                self._route_post()
        except Exception:
            traceback.print_exc()
            if not self._headers_sent:
                self._send_json({"detail": "Внутренняя ошибка проверяльщика.", "code": "internal"}, 500)
        finally:
            log_event(
                "http",
                request_id=self.request_id,
                method=method,
                path=urlparse(self.path).path,
                status=self._status,
                ms=int((time.monotonic() - start) * 1000),
            )

    def _route_get(self, method: str) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path).rstrip("/") or "/"
        query = parse_qs(parsed.query)

        if path == "/api/site":
            state = {"practice": practice_open()}
            requested = query.get("exam_id", [""])[0]
            if state["practice"] and requested:
                session = self._student()
                if session and len(requested) <= 16 and requested.isascii() and requested.isdecimal():
                    exam = student_exam(session["student_id"], int(requested))
                    if exam:
                        state["exam"] = {key: exam[key] for key in ("id", "status", "solved_ids", "skipped_ids")}
            elif state["practice"] and query.get("assist") == ["1"]:
                session = self._student()
                if session:
                    state["practice_assist"] = not active_assessment(session["student_id"])
            self._send_json(state, head=method == "HEAD")
            return
        if path in {"/", "/playground", "/profile"} and not practice_open():
            self._redirect("/control")
            return
        if path == "/":
            self._send_html(WEB / "index.html", method)
            return
        if path == "/profile":
            if not self._student():
                self._redirect("/")
                return
            self._send_html(WEB / "profile.html", method)
            return
        if path == "/playground":
            self._send_file(WEB / "playground.html", "text/html; charset=utf-8", method)
            return
        if path == "/control":
            self._send_html(WEB / "control.html", method)
            return
        if path.startswith("/api/control/file/"):
            name = path.removeprefix("/api/control/file/").strip("/")
            version = (query.get("v") or [""])[0]
            file_path = task_file(name)
            if not version and file_path is None:
                self._send_json({"detail": "Файл не найден"}, 404, head=method == "HEAD")
                return
            session = self._student()
            if session:
                reader = session["student_id"]
            elif teacher := self._teacher():
                reader = "teacher:" + teacher["session_id"]
            else:
                self._send_json({"detail": "Сначала войди в аккаунт."}, 401, head=method == "HEAD")
                return
            if not _RATE.allow_many([
                (f"control-file:{reader}", 60),
                (f"control-file-ip:{self._client_ip()}", 400),
            ]):
                self._send_json({"detail": "Слишком много запросов. Подожди минуту."}, 429, head=method == "HEAD")
                return
            data = control_file_copy(name, version) if version else None
            if data is None and file_path:
                data = file_path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
            if data is None or (version and hashlib.sha256(data).hexdigest() != version):
                self._send_json({"detail": "Эта версия файла недоступна."}, 404, head=method == "HEAD")
                return
            self.send_response(200)
            self._headers_sent = True
            self._status = 200
            self._security_headers()
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Disposition", content_disposition("attachment", name))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if method != "HEAD":
                self.wfile.write(data)
            return
        if path == "/teacher":
            self._send_html(WEB / "teacher.html", method)
            return
        if path in {"/favicon.svg", "/favicon.ico"}:
            icon = WEB / "favicon.svg"
            if icon.is_file():
                self._send_file(icon, "image/svg+xml", method)
                return
        if path in {"/livez"}:
            self._send_json({"ok": True}, head=method == "HEAD")
            return
        if path in {"/health", "/api/health", "/readyz"}:
            ok, detail = self._ready()
            payload = {"ok": ok, "detail": detail, "counters": snapshot()}
            payload.update(version_info())
            self._send_json(payload, 200 if ok else 503, head=method == "HEAD")
            return
        if path == "/api/version":
            self._send_json(version_info(), head=method == "HEAD")
            return
        practice_data = path in {"/api/topics", "/api/progress", "/api/problems"} or path.startswith("/api/problems/")
        if practice_data and self._practice_closed():
            self._send_json({"detail": "Сейчас открыта только контрольная."}, 403, head=method == "HEAD")
            return
        if path in {"/api/problems", "/api/topics"}:
            name = "topics" if path == "/api/topics" else "problems"
            if name == "problems" and query.get("index") == ["1"]:
                name = "search"
            compressed = accepts_gzip(self.headers.get("Accept-Encoding", ""))
            self._send_asset(catalog_bytes(name, compressed), "application/json; charset=utf-8", method, compressed)
            return
        if path == "/api/progress":
            if not _RATE.allow(f"progress:{self._client_ip()}", self._cfg().progress_limit):
                bump("http_429")
                self._send_json({"detail": "Слишком много запросов. Подожди минуту."}, 429, head=method == "HEAD")
                return
            session = self._student()
            if not session:
                self._send_json({"detail": "Сначала войди в аккаунт."}, 401, head=method == "HEAD")
                return
            self._send_json(student_progress(session["student"], student_id=session["student_id"]), head=method == "HEAD")
            return
        if path == "/api/student/drafts":
            self._student_drafts(key=query.get("key", [None])[0], head=method == "HEAD")
            return
        if path == "/api/student/attempts" or path.startswith("/api/student/attempts/"):
            self._student_history(path, method)
            return
        if path == "/api/student/me":
            session = self._student()
            if not session:
                self._send_json({"ok": False}, head=method == "HEAD")
                return
            if query.get("session_only") == ["1"]:
                self._send_json({"ok": True, "student_id": session["student_id"]}, head=method == "HEAD")
                return
            exam = live_exam(session["student_id"])
            progress = student_progress(session["student"], student_id=session["student_id"])
            self._send_json({"ok": True, "student": session["student"], "student_id": session["student_id"],
                             "drafts_recovered": session["drafts_recovered"], "exam": exam, "progress": progress},
                            head=method == "HEAD")
            return
        if path == "/api/student/account":
            # Do not reveal whether a name exists or already has a password.
            self._send_json({"ok": True}, head=method == "HEAD")
            return
        if path in {"/api/tutor/status", "/api/tutor/idea"}:
            self._tutor_get(path, query, method)
            return
        if path.startswith("/api/tutor/status/"):
            self._tutor_request_status(path, method)
            return
        if path == "/api/ans/review":
            session = self._student()
            teacher = self._teacher()
            if not session and not teacher:
                self._send_json({"detail": "Сначала войди в аккаунт."}, 401, head=method == "HEAD")
                return
            try:
                attempt_id = int((query.get("attempt_id") or ["0"])[0])
            except ValueError:
                attempt_id = 0
            if not 0 < attempt_id < 2**63:
                self._send_json({"state": "none"}, head=method == "HEAD")
                return
            if session:
                attempt = get_attempt(attempt_id)
                if not attempt or str(attempt.get("student_id") or "") != str(session["student_id"]):
                    self._send_json({"state": "none"}, head=method == "HEAD")
                    return
                review = self._mentor_status(method, session, "review", attempt_id, ans_review.read_review)
                if review is None:
                    return
                if self._tutor_blocked(session):
                    review = {"state": "none", "practice_assist": False}
                self._send_json(review, head=method == "HEAD")
                return
            attempt = get_attempt(attempt_id)
            student_id = str((attempt or {}).get("student_id") or "")
            self._send_json(ans_review.read_review(attempt_id, student_id), head=method == "HEAD")
            return
        if path == "/api/teacher/accounts":
            if not self._teacher():
                self._send_json({"detail": "Нужен вход учителя"}, 401, head=method == "HEAD")
                return
            self._send_json({"ok": True, "accounts": list_student_accounts()}, head=method == "HEAD")
            return
        if path.startswith("/api/problems/") and (
            path.endswith("/file") or "/file/" in path
        ):
            rest = path.removeprefix("/api/problems/").strip("/")
            if "/file/" in rest:
                problem_id, wanted = rest.split("/file/", 1)
            elif rest.endswith("/file"):
                problem_id, wanted = rest[: -len("/file")], ""
            else:
                problem_id, wanted = rest, ""
            problem_id = problem_id.strip("/")
            wanted = Path(wanted).name
            try:
                problem = get_problem(problem_id)
            except KeyError:
                self._send_json({"detail": "Задача не найдена"}, 404, head=method == "HEAD")
                return
            if not problem.files:
                self._send_json({"detail": "К задаче нет файла"}, 404, head=method == "HEAD")
                return
            chosen = problem.files[0]
            if wanted:
                match = next(
                    (item for item in problem.files if Path(item).name == wanted),
                    None,
                )
                if match is None:
                    self._send_json({"detail": "Файл не найден"}, 404, head=method == "HEAD")
                    return
                chosen = match
            file_path = _problem_file(chosen)
            if not file_path:
                self._send_json({"detail": "Файл не найден"}, 404, head=method == "HEAD")
                return
            data = file_path.read_bytes()
            suffix = file_path.suffix.lower()
            content_type = {
                ".png": "image/png",
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".gif": "image/gif",
                ".webp": "image/webp",
                ".svg": "image/svg+xml",
            }.get(suffix, "text/plain; charset=utf-8")
            disposition = "inline" if content_type.startswith("image/") else "attachment"
            self.send_response(200)
            self._headers_sent = True
            self._security_headers()
            self.send_header("Content-Type", content_type)
            self.send_header(
                "Content-Disposition",
                content_disposition(disposition, file_path.name),
            )
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if method != "HEAD":
                self.wfile.write(data)
            return
        if path.startswith("/api/problems/"):
            problem_id = path.removeprefix("/api/problems/").strip("/")
            try:
                session = self._student()
                restricted = session and active_assessment(session["student_id"])
                problem = get_problem(problem_id)
                card = problem.public_dict(practice_assist=not restricted)
                if not restricted and not problem.archived:
                    # The card and problem.files share the public download order.
                    # Per-test files can differ and must never be shown here.
                    for entry, relative in zip(card["files"], problem.files):
                        if preview := _file_preview(relative):
                            entry["preview"] = preview
                self._send_json(card, head=method == "HEAD")
            except KeyError:
                self._send_json({"detail": "Задача не найдена"}, 404, head=method == "HEAD")
            return
        if path == "/api/teacher/me":
            teacher = self._teacher()
            self._send_json({"ok": bool(teacher), "practice": practice_open()}, head=method == "HEAD")
            return
        if path == "/api/teacher/summary":
            if method == "HEAD":
                if not self._teacher():
                    self._send_json({"detail": "Нужен вход учителя"}, 401, head=True)
                    return
                self._send_json({"ok": True}, head=True)
                return
            if not self._teacher():
                self._send_json({"detail": "Нужен вход учителя"}, 401)
                return
            try:
                since = float((query.get("since") or ["0"])[0])
                if not 0 <= since <= 1e12:
                    raise ValueError
            except ValueError:
                self._send_json({"detail": "Некорректное начало периода."}, 400)
                return
            self._sweep_expired_controls()
            summary = summarize(since=since)
            self._send_json({**summary, "practice": practice_open(), "now": round(time.time() * 1000)})
            return
        if path == "/api/teacher/attempts":
            if not self._teacher():
                self._send_json({"detail": "Нужен вход учителя"}, 401, head=method == "HEAD")
                return
            student = (query.get("student") or [""])[0]
            student_id = (query.get("student_id") or [""])[0] or None
            problem_id = (query.get("problem_id") or [""])[0]
            self._send_json(
                list_attempts(
                    student=student,
                    problem_id=problem_id,
                    student_id=student_id,
                    include_code=query.get("brief") != ["1"],
                ),
                head=method == "HEAD",
            )
            return
        if path.startswith("/api/teacher/attempts/"):
            if not self._teacher():
                self._send_json({"detail": "Нужен вход учителя"}, 401, head=method == "HEAD")
                return
            raw_id = path.removeprefix("/api/teacher/attempts/").strip("/")
            try:
                attempt = get_attempt(int(raw_id))
            except ValueError:
                attempt = None
            self._send_attempt(attempt, "Попытка не найдена", method)
            return
        if path == "/api/teacher/latest":
            if not self._teacher():
                self._send_json({"detail": "Нужен вход учителя"}, 401, head=method == "HEAD")
                return
            student = (query.get("student") or [""])[0]
            student_id = (query.get("student_id") or [""])[0] or None
            problem_id = (query.get("problem_id") or [""])[0]
            attempt = (
                latest_attempt(student, problem_id, student_id=student_id)
                if (student or student_id) and problem_id
                else None
            )
            self._send_attempt(attempt, "Попыток нет", method)
            return
        if path == "/api/teacher/solution-views":
            if not self._teacher():
                self._send_json({"detail": "Нужен вход учителя"}, 401, head=method == "HEAD")
                return
            self._send_json(list_solution_views(300), head=method == "HEAD")
            return
        if path.startswith("/static/") or path.startswith("/vendor/"):
            # /static/ is an alias for the web root; /vendor/ maps to /web/vendor.
            rel = path.removeprefix("/static/") if path.startswith("/static/") else path.removeprefix("/")
            # Reject any traversal attempts before resolving.
            if ".." in rel.split("/"):
                self._send_json({"detail": "Страница не найдена"}, 404, head=method == "HEAD")
                return
            file_path = (WEB / rel).resolve()
            if WEB.resolve() not in file_path.parents and file_path != WEB.resolve():
                self._send_json({"detail": "Страница не найдена"}, 404, head=method == "HEAD")
                return
            if not file_path.is_file():
                self._send_json({"detail": "Страница не найдена"}, 404, head=method == "HEAD")
                return
            content_type = {
                ".css": "text/css; charset=utf-8",
                ".js": "text/javascript; charset=utf-8",
                ".html": "text/html; charset=utf-8",
                ".svg": "image/svg+xml",
                ".map": "application/json",
            }.get(file_path.suffix, "application/octet-stream")
            self._send_file(file_path, content_type, method)
            return
        self._send_json({"detail": "Страница не найдена"}, 404, head=method == "HEAD")

    def _control_report(self) -> None:
        if (self.headers.get("Transfer-Encoding") or "").strip():
            self._send_json({"detail": "Некорректный запрос"}, 400)
            return
        length = parse_content_length(self.headers.get("Content-Length"))
        if length is None:
            self._bad_request()
            return
        if length > REPORT_BODY_LIMIT:
            self._send_json({"detail": "Слишком большой запрос"}, 413)
            return
        raw = self.rfile.read(length) if length else b""
        if len(raw) != length:
            self._bad_request()
            return
        if not _RATE.allow_many([
            (f"report-ip:{self._client_ip()}", 180),
            ("report-all", 300),
        ]):
            bump("http_429")
            self._send_json({"detail": "Слишком много запросов. Подожди минуту."}, 429)
            return
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except (json.JSONDecodeError, TypeError, UnicodeDecodeError):
            self._send_json({"detail": "Некорректный запрос"}, 400)
            return
        status, body = ingest_report(self.headers.get("X-Report-Token") or "", payload)
        self._send_json(body, status)

    def _ans_review_post(self) -> None:
        if not ans_review.review_token_ok(self.headers.get("Authorization") or ""):
            self._send_json({"detail": "Некорректный запрос"}, 403)
            return
        length = parse_content_length(self.headers.get("Content-Length"))
        if length is None or length > 40_000:
            self._send_json({"detail": "Некорректный запрос"}, 400)
            return
        raw = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._send_json({"detail": "Некорректный запрос"}, 400)
            return
        status, body = ans_review.save_review(payload)
        self._send_json(body, status)

    def _ans_tutor_reply_post(self) -> None:
        if not ans_review.review_token_ok(self.headers.get("Authorization") or ""):
            self._send_json({"detail": "Некорректный запрос"}, 403)
            return
        length = parse_content_length(self.headers.get("Content-Length"))
        if length is None or length > 40_000:
            self._send_json({"detail": "Некорректный запрос"}, 400)
            return
        raw = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._send_json({"detail": "Некорректный запрос"}, 400)
            return
        status, body = save_tutor_reply(payload)
        self._send_json(body, status)

    def _route_post(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path).rstrip("/") or "/"
        # The offline program posts from a school machine, so it has no browser
        # Origin. The write-only report token is what authorises this route.
        if path == "/api/control/report":
            self._control_report()
            return
        if path == "/api/ans/review":
            self._ans_review_post()
            return
        if path == "/api/ans/tutor-reply":
            self._ans_tutor_reply_post()
            return
        if not self._origin_ok("POST"):
            self._send_json({"detail": "Некорректный запрос"}, 403)
            return
        if (self.headers.get("Transfer-Encoding") or "").strip():
            self._send_json({"detail": "Некорректный запрос"}, 400)
            return
        length = parse_content_length(self.headers.get("Content-Length"))
        if length is None:
            self._bad_request()
            return
        max_len = {
            "/api/teacher/import": 8_000_000,
            "/api/teacher/restore.json": 8_000_000,
            "/api/teacher/restore.sqlite3": 32_000_000,
            "/api/check": 96_000,
            "/api/playground": 2_000_000,
            "/api/practice-run": 2_000_000,
            "/api/debug": 2_000_000,
            "/api/teacher/login": 8_192,
            "/api/student/session": 8_192,
            "/api/student/login": 8_192,
            "/api/student/register": 8_192,
            "/api/student/claim": 8_192,
            "/api/student/drafts": 1_200_000,
            "/api/student/drafts/recover": 12_000_000,
            "/api/teacher/accounts": 8_192,
            "/api/exam": 8_192,
            "/api/control/start": 8_192,
            "/api/control/resume": 8_192,
            "/api/control/grade": PAPER_BODY_LIMIT,
            "/api/control/validate": PAPER_BODY_LIMIT,
            "/api/control/progress": PAPER_BODY_LIMIT,
            "/api/solution/view": 8_192,
            "/api/tutor/ask": 96_000,
            "/api/teacher/practice": 8_192,
        }.get(path, 8_192)
        if length > max_len:
            self._send_json({"detail": "Слишком большой запрос"}, 413)
            return
        raw = self.rfile.read(length) if length else b""
        if len(raw) != length:
            # The client closed the connection mid-body (or lied about
            # Content-Length). Parsing a truncated JSON/cookie body and
            # keeping the connection alive desynchronises the request stream.
            self._bad_request()
            return
        content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        import_formats = parse_qs(parsed.query).get("format") if path == "/api/teacher/import" else None
        if path == "/api/teacher/restore.sqlite3":
            allowed_type = content_type in {"", "application/octet-stream", "application/vnd.sqlite3"}
        elif path == "/api/teacher/restore.json":
            allowed_type = content_type in {"", "application/json", "application/gzip"}
        elif import_formats == ["csv"]:
            allowed_type = content_type == "text/csv"
        else:
            allowed_type = content_type in {"", "application/json"}
        if path not in {"/api/teacher/logout", "/api/student/logout"} and not allowed_type:
            if length:
                self._bad_request()
                return

        if path == "/api/teacher/login":
            if not _RATE.allow(f"login:{self._client_ip()}", self._cfg().login_limit):
                bump("http_429")
                self._send_json({"detail": "Слишком много попыток входа. Подожди минуту."}, 429)
                return
            try:
                payload = json.loads(raw.decode("utf-8") or "{}")
                pin = payload.get("pin", "")
            except (json.JSONDecodeError, TypeError, UnicodeDecodeError):
                self._send_json({"detail": "Некорректный запрос"}, 400)
                return
            if not isinstance(pin, str) or not _pin_ok(pin):
                self._send_json({"detail": "Неверный пин"}, 403)
                return
            session = create_teacher_session(_fingerprint(), self._cfg().session_hours)
            self._send_json(
                {"ok": True, "csrf": session["csrf"]},
                cookies=[
                    ("teacher", session["token"], True),
                    ("teacher_csrf", session["csrf"], False),
                ],
            )
            return

        if path == "/api/teacher/logout":
            token = self._cookies().get("teacher", "")
            if token:
                revoke_teacher_session(token)
            self._send_json(
                {"ok": True},
                cookies=[("teacher", "", True), ("teacher_csrf", "", False)],
                cookie_age=0,
            )
            return

        if path in {"/api/student/session", "/api/student/login", "/api/student/register", "/api/student/claim"}:
            if not _RATE.allow(f"student-auth:{self._client_ip()}", max(self._cfg().rate_limit, 40)):
                bump("http_429")
                self._send_json({"detail": "Слишком много попыток входа. Подожди минуту."}, 429)
                return
            try:
                payload = json.loads(raw.decode("utf-8") or "{}")
                raw_name = payload.get("student", "")
                raw_password = payload.get("password", "")
            except (json.JSONDecodeError, TypeError, UnicodeDecodeError):
                self._send_json({"detail": "Некорректный запрос"}, 400)
                return
            if not isinstance(raw_name, str) or not raw_name.strip():
                self._send_json({"detail": "Напиши имя, как в журнале."}, 400)
                return
            if path == "/api/student/session" and not raw_password:
                self._send_json({"detail": "Войди с паролем."}, 400)
                return
            action = {
                "/api/student/register": register_student,
                "/api/student/claim": claim_student,
            }.get(path, login_student)
            if path != "/api/student/register":
                if not _RATE.allow(f"student-login:{raw_name.casefold()}", self._cfg().login_limit):
                    bump("http_429")
                    self._send_json({"detail": "Слишком много попыток с этим именем. Подожди минуту."}, 429)
                    return
            try:
                session = action(raw_name, raw_password if isinstance(raw_password, str) else "", self._cfg().session_hours)
            except StudentAuthError as exc:
                status = 409 if exc.code in {"taken", "claim", "teacher"} else 403 if exc.code == "bad_password" else 400
                self._send_json({"detail": exc.detail, "code": exc.code}, status)
                return
            self._send_json(
                {"ok": True, "student": session["student"], "student_id": session["student_id"], "csrf": session["csrf"]},
                cookies=[
                    ("student", session["token"], True),
                    ("student_csrf", session["csrf"], False),
                ],
            )
            return

        if path in {"/api/student/drafts", "/api/student/drafts/recover"}:
            self._student_drafts(raw=raw, recover=path.endswith("/recover"))
            return
        if path == "/api/student/logout":
            token = self._cookies().get("student", "")
            everywhere = parse_qs(parsed.query).get("all") == ["1"]
            if everywhere:
                session = self._student()
                if not session or not self._csrf_ok(session["csrf_hash"]):
                    self._send_json({"detail": "Обнови страницу и повтори выход."}, 403)
                    return
            if token:
                revoke_student_session(token, everywhere=everywhere)
            self._send_json(
                {"ok": True},
                cookies=[("student", "", True), ("student_csrf", "", False)],
                cookie_age=0,
            )
            return

        if path in {"/api/teacher/import", "/api/teacher/restore.json"}:
            teacher = self._teacher()
            if not teacher:
                self._send_json({"detail": "Нужен вход учителя"}, 401)
                return
            if not self._csrf_ok(teacher["csrf_hash"]):
                self._send_json({"detail": "Нужен вход учителя"}, 403)
                return
            try:
                if path == "/api/teacher/restore.json":
                    result = restore_journal(raw, compressed=content_type == "application/gzip")
                else:
                    text = raw.decode("utf-8-sig")
                    # Send the file directly so quoting it a second time cannot
                    # push a valid file over the upload limit. Older clients
                    # still send the original {format, text} envelope.
                    if import_formats is None:
                        payload = json.loads(text)
                        if not isinstance(payload, dict):
                            raise ValueError("invalid journal")
                        kind = payload.get("format", "csv")
                        text = payload.get("text")
                        if not isinstance(text, str) or not isinstance(kind, str) or kind.lower() not in ("csv", "json"):
                            raise ValueError("invalid import")
                    elif import_formats in (["csv"], ["json"]):
                        kind = import_formats[0]
                    else:
                        raise ValueError("invalid journal format")
                    result = import_journal(text.lstrip("\ufeff"), kind)
                    if result.get("detail"):
                        raise ValueError("invalid journal")
            except JournalTooLarge:
                self._send_json({"detail": "Размер копии превышает 32 МБ. Для переноса обратитесь к администратору."}, 413)
                return
            except RestoreBusy:
                self._send_json({"detail": "Уже загружается другая копия. Дождитесь окончания загрузки."}, 409)
                return
            except JournalFileError:
                self._send_json({"detail": "В копии нет файла контрольной или он повреждён. Скачайте копию заново. Журнал не изменён."}, 400)
                return
            except JournalLoginConflict as error:
                self._send_json({
                    "detail": "Эти имена для входа уже заняты. Укажите другие имена для учеников из копии. Журнал не изменён.",
                    "conflicts": error.conflicts,
                }, 409)
                return
            except AmbiguousJournalStudent:
                self._send_json({"detail": "В файле нет ID ученика, а в журнале есть тёзки. Загрузите копию с решениями или новый экспорт. Журнал не изменён."}, 400)
                return
            except (TypeError, ValueError, OverflowError, RecursionError, csv.Error, sqlite3.IntegrityError):
                self._send_json({"detail": "Не удалось прочитать журнал. Проверь формат и содержимое файла."}, 400)
                return
            except sqlite3.Error:
                self._send_json({"detail": "Не удалось записать журнал. Попробуй ещё раз."}, 503)
                return
            self._send_json({"ok": True, **result})
            return

        if path == "/api/teacher/restore.sqlite3":
            teacher = self._teacher()
            if not teacher:
                self._send_json({"detail": "Нужен вход учителя"}, 401)
                return
            if not self._csrf_ok(teacher["csrf_hash"]):
                self._send_json({"detail": "Нужен вход учителя"}, 403)
                return
            tmp = ROOT / "data" / f"restore-{self.request_id}.sqlite3"
            try:
                tmp.write_bytes(raw)
                restore_sqlite(tmp)
            except Exception:
                traceback.print_exc()
                self._send_json({"detail": "Не удалось восстановить базу"}, 400)
                return
            finally:
                tmp.unlink(missing_ok=True)
            self._send_json({"ok": True})
            return

        if path in {"/api/teacher/export.csv", "/api/teacher/export.json", "/api/teacher/backup.sqlite3", "/api/teacher/backup.json", "/api/teacher/controls.txt"}:
            teacher = self._teacher()
            if not teacher:
                self._send_json({"detail": "Нужен вход учителя"}, 401)
                return
            if not self._csrf_ok(teacher["csrf_hash"]):
                self._send_json({"detail": "Нужен вход учителя"}, 403)
                return
            if path.endswith("controls.txt"):
                raw_since = (parse_qs(parsed.query).get("since") or ["0"])[0]
                try:
                    since = float(raw_since)
                    if not 0 <= since <= 1e12:
                        raise ValueError
                except ValueError:
                    self._send_json({"detail": "Некорректное начало периода."}, 400)
                    return
                records = latest_control_records(since=since)
                body = papers_text(records).encode("utf-8")
                self._send_bytes(body, "text/plain; charset=utf-8", "controls.txt")
                return
            if path.endswith("export.csv"):
                body = export_csv().encode("utf-8")
                self._send_bytes(body, "text/csv; charset=utf-8", "attempts.csv")
                return
            if path.endswith("export.json") or path.endswith("backup.json"):
                try:
                    payload = export_attempts(limit=None, include_code=False) if path.endswith("export.json") else export_backup_json()
                except JournalFileError:
                    self._send_json({"detail": "Не удалось создать полную копию. Есть недоступные файлы контрольной. Обратитесь к администратору."}, 409)
                    return
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                name = "backup.json" if path.endswith("backup.json") else "attempts.json"
                self._send_bytes(body, "application/json; charset=utf-8", name)
                return
            tmp = ROOT / "data" / f"backup-{self.request_id}.sqlite3"
            try:
                sqlite_backup(tmp)
                body = tmp.read_bytes()
            finally:
                tmp.unlink(missing_ok=True)
            self._send_bytes(body, "application/vnd.sqlite3", "checker.sqlite3")
            return

        if path == "/api/teacher/accounts":
            teacher = self._teacher()
            if not teacher:
                self._send_json({"detail": "Нужен вход учителя"}, 401)
                return
            if not self._csrf_ok(teacher["csrf_hash"]):
                self._send_json({"detail": "Нужен вход учителя"}, 403)
                return
            try:
                payload = json.loads(raw.decode("utf-8") or "{}")
                if not isinstance(payload, dict):
                    raise TypeError("expected an account")
                raw_name = payload.get("student", "")
                raw_password = payload.get("password", "")
            except (json.JSONDecodeError, TypeError, UnicodeDecodeError):
                self._send_json({"detail": "Некорректный запрос"}, 400)
                return
            try:
                saved = save_student_account(
                    raw_name if isinstance(raw_name, str) else "",
                    raw_password if isinstance(raw_password, str) else "",
                    action=payload.get("action", "save"),
                    student_id=payload.get("student_id", ""),
                    new_name=payload.get("new_name", ""),
                )
            except StudentAuthError as exc:
                self._send_json({"detail": exc.detail, "code": exc.code}, 400)
                return
            self._send_json({"ok": True, **saved, "accounts": list_student_accounts()})
            return

        if path == "/api/teacher/practice":
            teacher = self._teacher()
            if not teacher:
                self._send_json({"detail": "Нужен вход учителя"}, 401)
                return
            if not self._csrf_ok(teacher["csrf_hash"]):
                self._send_json({"detail": "Нужен вход учителя"}, 403)
                return
            try:
                payload = json.loads(raw.decode("utf-8") or "{}")
                open_ = payload.get("open")
            except (json.JSONDecodeError, TypeError, UnicodeDecodeError):
                self._send_json({"detail": "Некорректный запрос"}, 400)
                return
            if not isinstance(open_, bool):
                self._send_json({"detail": "Некорректный запрос"}, 400)
                return
            set_practice_open(open_)
            self._send_json({"ok": True, "practice": practice_open()})
            return

        if path in {"/api/check", "/api/exam", "/api/solution/view", "/api/tutor/ask"} and self._practice_closed():
            self._send_json({"detail": "Сейчас открыта только контрольная.", "practice_assist": False}, 403)
            return

        if path == "/api/exam":
            session = self._student()
            if not session:
                self._send_json({"detail": "Сначала войди в аккаунт."}, 401)
                return
            if not self._csrf_ok(session["csrf_hash"]):
                self._send_json({"detail": "Обнови страницу и попробуй ещё раз."}, 403)
                return
            try:
                payload = json.loads(raw.decode("utf-8") or "{}")
                action = str(payload.get("action", "")).strip()
            except (json.JSONDecodeError, TypeError, UnicodeDecodeError, AttributeError):
                self._send_json({"detail": "Некорректный запрос"}, 400)
                return
            # A class shares one address. Keep the existing start budget, and
            # leave room for eight skips and an exit for each admitted pupil.
            limit = self._cfg().exam_limit
            ip = self._client_ip()
            budgets = [
                (f"exam-student:{session['student_id']}", limit),
                (f"exam-ip:{ip}", 10 * limit),
                ("exam-all", 400),
            ]
            if action == "start":
                budgets.append((f"exam-start:{ip}", limit))
            if not _RATE.allow_many(budgets):
                bump("http_429")
                self._send_json({"detail": "Слишком много запросов. Подожди минуту."}, 429)
                return
            if action == "start":
                topic = payload.get("topic", "")
                if not isinstance(topic, str) or topic.strip() not in list_topics():
                    self._send_json({"detail": "Выбери тему"}, 400)
                    return
                self._send_json(start_exam(session["student"], topic.strip(), student_id=session["student_id"]))
                return
            if action in {"progress", "finish", "leave", "skip"}:
                status = {"progress": "live", "finish": "done", "leave": "left", "skip": "live"}[action]
                exam = update_exam(
                    session["student"],
                    status=status,
                    student_id=session["student_id"],
                    exam_id=payload.get("exam_id"),
                    skip_problem=str(payload.get("problem_id") or "") if action == "skip" else None,
                )
                if not exam:
                    self._send_json({"detail": "Экзамен не начат"}, 404)
                    return
                self._send_json(exam)
                return
            self._send_json({"detail": "Некорректный запрос"}, 400)
            return

        if path in {"/api/control/start", "/api/control/resume", "/api/control/grade", "/api/control/progress",
                    "/api/control/validate"}:
            self._control(path, raw)
            return
        if path == "/api/debug":
            self._debug(raw)
            return
        if path in {"/api/playground", "/api/teacher/control-run", "/api/practice-run"}:
            self._playground(raw, path)
            return
        if path == "/api/tutor/ask":
            self._tutor_ask(raw)
            return
        if path == "/api/solution/view":
            session = self._student()
            if not session:
                self._send_json({"detail": "Сначала войди в аккаунт."}, 401)
                return
            if not self._csrf_ok(session["csrf_hash"]):
                self._send_json({"detail": "Обнови страницу и попробуй ещё раз."}, 403)
                return
            if not _RATE.allow(f"solution:{session['student_id']}", 20):
                bump("http_429")
                self._send_json({"detail": "Слишком много запросов решения. Подожди минуту."}, 429)
                return
            try:
                payload = json.loads(raw.decode("utf-8") or "{}")
                if not isinstance(payload, dict):
                    raise TypeError("expected an object")
                problem_id = str(payload.get("problem_id") or "").strip()
                problem = get_problem(problem_id)
            except (json.JSONDecodeError, TypeError, UnicodeDecodeError):
                self._send_json({"detail": "Некорректный запрос"}, 400)
                return
            except KeyError:
                self._send_json({"detail": "Задача не найдена"}, 404)
                return
            assessment = active_assessment(session["student_id"])
            if assessment:
                after = "контрольной" if assessment == "control" else "зачёта"
                self._send_json({"detail": f"Подробные решения доступны после {after}.", "practice_assist": False}, 403)
                return
            source = solution_source(problem_id)
            failed = failed_attempt_count(
                session["student"], problem_id, student_id=session["student_id"]
            )
            if failed < SOLUTION_UNLOCK_FAILURES:
                self._send_json({"detail": f"Разбор откроется после {SOLUTION_UNLOCK_FAILURES} неудачных попыток.", "failed_attempts": failed, "unlock_after": SOLUTION_UNLOCK_FAILURES}, 403)
                return
            if not source:
                self._send_json({"detail": "Для этой задачи подробный эталон пока не подготовлен."}, 404)
                return
            try:
                payload_out = build_solution(
                    problem,
                    source,
                    failed_attempts=failed,
                    viewed=True,
                )
                if self._deny_tutor(session):
                    return
                record_solution_view(
                    session["student"],
                    problem_id,
                    student_id=session["student_id"],
                    student_session_id=session["session_id"],
                )
                payload_out["view_count"] = solution_view_count(
                    session["student"], problem_id, student_id=session["student_id"]
                )
            except Exception:
                log_event("solution_view_fail", request_id=self.request_id, problem_id=problem_id)
                self._send_json({"detail": "Не удалось открыть разбор. Попробуй ещё раз."}, 500)
                return
            if not self._deny_tutor(session):
                self._send_json(payload_out)
            return
        if path != "/api/check":
            self._send_json({"detail": "Страница не найдена"}, 404)
            return
        if not _RATE.allow(self._client_ip(), self._cfg().rate_limit):
            bump("http_429")
            self._send_json({"detail": "Слишком много попыток. Подожди минуту."}, 429)
            return
        session = self._student()
        if not session:
            self._send_json({"detail": "Сначала войди в аккаунт."}, 401)
            return
        if not self._csrf_ok(session["csrf_hash"]):
            self._send_json({"detail": "Обнови страницу и попробуй ещё раз."}, 403)
            return
        if not _RATE.allow(f"name:{session['student'].casefold()}", self._cfg().name_limit):
            bump("http_429")
            self._send_json({"detail": "Слишком много попыток с этим именем. Подожди минуту."}, 429)
            return
        try:
            payload = json.loads(raw.decode("utf-8"))
            problem_id = payload["problem_id"]
            code = payload.get("code", "")
            if not isinstance(code, str) or len(code) > 80_000:
                raise ValueError("bad code")
            submission = payload.get("submission_id")
            if "submission_id" in payload and (
                not isinstance(submission, str) or len(submission) != 32
                or any(c not in "0123456789abcdef" for c in submission)
            ):
                raise ValueError("bad submission id")
            if payload.get("exam_id") is not None and type(payload["exam_id"]) is not int:
                raise ValueError("bad exam id")
        except (KeyError, TypeError, ValueError):
            self._send_json({"detail": "Некорректный запрос"}, 400)
            return
        if not submission:
            self._check_submission(session, problem_id, code, payload, None)
            return
        key = (session["student_id"], submission)
        with _SUBMISSION_LOCK:
            busy = key in _SUBMISSIONS_RUNNING
            if not busy:
                _SUBMISSIONS_RUNNING.add(key)
        if busy:
            self._send_json({"detail": "Проверка ещё идёт. Повтори запрос через несколько секунд."}, 409)
            return
        try:
            self._check_submission(session, problem_id, code, payload, submission)
        finally:
            with _SUBMISSION_LOCK:
                _SUBMISSIONS_RUNNING.discard(key)

    def _check_submission(self, session, problem_id, code, payload, submission):
        try:
            problem = get_problem(problem_id)
            exam = live_exam(session["student_id"])
            restricted = bool(exam or active_assessment(session["student_id"]))
            exam_id = exam["id"] if exam else None
            requested_exam = payload.get("exam_id", exam_id)
            if submission and (not exam or requested_exam == exam_id):
                if self._replay_check(session, submission, problem_id, code, requested_exam):
                    return
            if requested_exam != exam_id or (exam and "exam_id" in payload and problem_id not in exam["problem_ids"]):
                self._send_json({"detail": "Зачёт изменился. Обнови страницу.", "exam_changed": True}, 409)
                return
            tries = problem_attempt_count(session["student"], problem_id, student_id=session["student_id"]) + 1
            gate = _gate()
            acquired = gate.acquire(timeout=self._cfg().grade_queue_timeout)
            if not acquired:
                bump("http_503")
                self._send_json({"detail": "Проверяльщик сейчас занят. Подожди несколько секунд.",
                                 "not_started": True, "submission_id": submission}, 503)
                return
            try:
                wall = self._cfg().grade_wall_seconds
                result = grade_solution(problem, code, deadline=time.monotonic() + wall)
            finally:
                gate.release()
            deepen_explanation(problem, result, tries)
            # The teacher can close practice or a pupil can start an assessment
            # while grading is in progress.
            restricted = restricted or self._help_restricted(session)
            if not restricted:
                add_mentor(problem, result, code)
        except KeyError:
            self._send_json({"detail": "Задача не найдена"}, 404)
            return
        except RunnerError as exc:
            bump("runner_fail")
            bump("http_503")
            log_event("runner_fail", request_id=self.request_id, problem_id=problem_id, reason=str(exc))
            self._send_json({"detail": "Проверяльщик временно недоступен. Попробуй ещё раз через минуту."}, 503)
            return
        except (json.JSONDecodeError, TypeError, ValueError, UnicodeDecodeError):
            self._send_json({"detail": "Некорректный запрос"}, 400)
            return
        except Exception:
            traceback.print_exc()
            log_event("grade_crash", request_id=self.request_id, problem_id=problem_id)
            self._send_json({"detail": "Проверяльщик не смог запустить эту программу. Попробуй ещё раз."}, 500)
            return
        try:
            payload_out = result.to_dict()
            attempt_id = record_attempt(
                student=session["student"],
                problem_id=problem_id,
                status=result.status,
                passed=result.passed,
                total=result.total,
                message=payload_out["message"],
                code=code,
                student_id=session["student_id"],
                student_session_id=session["session_id"],
                explanation=payload_out.get("explanation"),
                expected_exam_id=exam_id,
                submission_id=submission, public_result=payload_out, restricted=restricted,
            )
        except ExamChanged:
            if not submission or not self._replay_check(session, submission, problem_id, code, exam_id):
                self._send_json({"detail": "Зачёт завершён. Попытка не записана.", "exam_changed": True}, 409)
            return
        except DuplicateSubmission:
            if not self._replay_check(session, submission, problem_id, code, exam_id):
                self._send_json({"detail": "Повтори запрос через несколько секунд."}, 409)
            return
        except Exception:
            traceback.print_exc()
            bump("store_fail")
            bump("http_503")
            log_event("store_fail", request_id=self.request_id, problem_id=problem_id, status=result.status)
            self._send_json({"detail": "Решение проверено, но журнал не записался. Попробуй ещё раз."}, 503)
            return
        bump("grade_ok" if result.status == "ok" else "grade_fail")
        if attempt_id is not None:
            payload_out["attempt_id"] = attempt_id
        if exam and result.status == "ok":
            payload_out["exam"] = student_exam(session["student_id"], exam_id)
        self._send_check_result(session, problem, code, payload_out, restricted, submission)

    def _replay_check(self, session, submission, problem_id, code, exam_id):
        try:
            saved = checked_submission(session["student_id"], submission, problem_id, code, exam_id)
        except ValueError:
            self._send_json({"detail": "Отправка уже относится к другой работе. Обнови страницу.",
                             "submission_conflict": True}, 409)
            return True
        if saved is None:
            return False
        saved["tries"] = problem_attempt_count(session["student"], problem_id, student_id=session["student_id"])
        self._send_check_result(session, get_problem(problem_id), code, saved, not saved["practice_assist"], submission)
        return True

    def _send_check_result(self, session, problem, code, payload_out, restricted, submission):
        problem_id = problem.id
        tries = payload_out["tries"]
        success = payload_out["status"] == "ok"
        attempt_id = payload_out.get("attempt_id")
        payload_out["student"] = session["student"]
        if submission:
            payload_out["submission_id"] = submission
        restricted = restricted or self._help_restricted(session)
        payload_out["practice_assist"] = not restricted
        if restricted:
            # Keep grading and the teacher's journal intact. Only the student's
            # response is reduced to the verdict and the public test results.
            payload_out["hints"] = []
            payload_out["trace"] = []
            payload_out["explanation"] = {
                "kind": "ok" if success else "assessment",
                "headline": payload_out["message"],
                "how": "" if success else "Проверь свою программу и формат вывода по условию.",
                "thought": "",
                "retry": "Эта задача уже проверялась." if tries > 1 and not success else "",
            }
        elif attempt_id is not None and not payload_out.get("replayed"):
            try:
                ans_review.queue_attempt(
                    attempt_id, session["student_id"], problem, code, payload_out, tries
                )
            except Exception:
                traceback.print_exc()
        if not restricted and not success and ans_review.enabled():
            if tip := ans_review.practice_step(problem, payload_out):
                payload_out["check_tip"] = tip
        failed_count = failed_attempt_count(
            session["student"], problem_id, student_id=session["student_id"]
        )
        payload_out["failed_attempts"] = failed_count
        payload_out["solution_available"] = bool(
            not restricted and not success and failed_count >= SOLUTION_UNLOCK_FAILURES and solution_source(problem_id)
        )
        payload_out["solution_unlock_after"] = SOLUTION_UNLOCK_FAILURES
        self._send_json(payload_out)

    def _tutor_blocked(self, session: dict | None) -> str:
        if self._practice_closed():
            return "Сейчас открыта только контрольная."
        referer = (self.headers.get("Referer") or "") + " " + (self.headers.get("Origin") or "")
        if "/control" in referer:
            return "Помощник на контрольной недоступен."
        if not session:
            return ""
        assessment = active_assessment(session["student_id"])
        if assessment == "control":
            return "Помощник на контрольной недоступен."
        if assessment == "exam":
            return "Помощник на зачёте недоступен."
        return ""

    def _deny_tutor(self, session: dict, *, head: bool = False) -> bool:
        blocked = self._tutor_blocked(session)
        if not blocked:
            return False
        self._send_json({"detail": blocked, "practice_assist": False}, 403, head=head)
        return True

    def _tutor_get(self, path: str, query: dict, method: str) -> None:
        session = self._student()
        if not session:
            self._send_json({"detail": "Сначала войди в аккаунт."}, 401, head=method == "HEAD")
            return
        if self._deny_tutor(session, head=method == "HEAD"):
            return
        problem_id = str((query.get("problem_id") or [""])[0]).strip()
        try:
            problem = get_problem(problem_id)
        except KeyError:
            self._send_json({"detail": "Задача не найдена"}, 404, head=method == "HEAD")
            return
        if path == "/api/tutor/idea":
            data = {
                "ok": True,
                "problem_id": problem.id,
                "cover": "Сначала попробуй сам",
                "steps": build_idea_steps(problem),
            }
        else:
            data = tutor_status(session, problem)
        if not self._deny_tutor(session, head=method == "HEAD"):
            self._send_json(data, head=method == "HEAD")

    def _mentor_status(self, method, session, kind, item_id, read):
        """Return immediately for older clients, busy servers and finished work."""
        owner = session["student_id"]
        if (method != "GET" or self.headers.get("Prefer") != f"wait={mentor_wait.MAX_WAIT}"
                or self._tutor_blocked(session)):
            return read(item_id, owner)
        capacity = getattr(self.server, "mentor_capacity", self._cfg().http_threads // 3)
        with mentor_wait.listen((kind, item_id), owner, capacity) as event:
            data = read(item_id, owner)
            if not event or not data or data.get("state") not in {"pending", "sent"}:
                return data
            mentor_wait.wait(event, self.connection, data.get("expires_in", mentor_wait.MAX_WAIT))

        # A login can expire while the request is open. The caller also
        # rechecks assessment restrictions after reading the final reply.
        current = self._student()
        if not current or current["student_id"] != owner:
            self._send_json({"detail": "Сначала войди в аккаунт."}, 401)
            return None
        return read(item_id, owner)

    def _tutor_request_status(self, path: str, method: str) -> None:
        session = self._student()
        if not session:
            self._send_json({"detail": "Сначала войди в аккаунт."}, 401, head=method == "HEAD")
            return
        if self._deny_tutor(session, head=method == "HEAD"):
            return
        raw_id = path.rsplit("/", 1)[-1]
        try:
            request_id = int(raw_id)
        except ValueError:
            self._send_json({"detail": "Запрос не найден"}, 404, head=method == "HEAD")
            return
        payload = (self._mentor_status(method, session, "tutor", request_id, read_tutor_request)
                   if 0 < request_id < 2**63 else None)
        if payload is None:
            if not self._headers_sent:
                self._send_json({"detail": "Запрос не найден"}, 404, head=method == "HEAD")
            return
        if not self._deny_tutor(session, head=method == "HEAD"):
            self._send_json(payload, head=method == "HEAD")

    def _tutor_ask(self, raw: bytes) -> None:
        session = self._student()
        if not session:
            self._send_json({"detail": "Сначала войди в аккаунт."}, 401)
            return
        if not self._csrf_ok(session["csrf_hash"]):
            self._send_json({"detail": "Обнови страницу и попробуй ещё раз."}, 403)
            return
        if self._deny_tutor(session):
            return
        if not _RATE.allow(f"tutor:{session['student_id']}", 15):
            bump("http_429")
            self._send_json({"detail": "Слишком много вопросов помощнику. Подожди минуту."}, 429)
            return
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
            if not isinstance(payload, dict):
                raise ValueError("bad payload")
            action = payload.get("action")
            if not isinstance(action, str) or action.strip() not in ALLOWED_ACTIONS:
                raise ValueError("bad action")
            # Client free-text is discarded: the assistant answers only preset actions.
            payload.pop("question", None)
            problem_id = str(payload.get("problem_id") or "").strip()
            problem = get_problem(problem_id)
            result = ask_tutor(session, problem, payload)
        except KeyError:
            self._send_json({"detail": "Задача не найдена"}, 404)
            return
        except (json.JSONDecodeError, TypeError, ValueError, UnicodeDecodeError):
            self._send_json({"detail": "Некорректный запрос"}, 400)
            return
        except Exception:
            traceback.print_exc()
            log_event("tutor_fail", request_id=self.request_id)
            self._send_json({"detail": "Помощник сейчас не ответил. Попробуй ещё раз."}, 500)
            return
        # Never leak a reference solution even if a later change adds fields.
        result.pop("solution", None)
        result.pop("reference", None)
        result.pop("code_solution", None)
        # A slow mentor can finish after an assessment starts in another tab.
        if not self._deny_tutor(session):
            self._send_json(result)

    def _ready(self) -> tuple[bool, str]:
        try:
            init_store()
            list_summaries()
            probe_write()
            cfg = self._cfg()
            if cfg.is_production and cfg.runner_kind == "judge0":
                from checker.judge0 import Judge0Runner

                ok, detail = Judge0Runner(cfg).ready()
                if not ok:
                    return False, detail
            usage = shutil.disk_usage(str(cfg.db_path.parent))
            if usage.free < cfg.disk_free_mb * 1024 * 1024:
                return False, "Мало места на диске"
        except Exception:
            return False, "Сервис не готов"
        return True, "ok"

    def _bad_request(self) -> None:
        # A body with an invalid Content-Length leaves unread bytes on the
        # socket; serving another request on this HTTP/1.1 connection would
        # read them as the next request line. Tell the client to reconnect.
        self.close_connection = True
        self._send_json({"detail": "Некорректный запрос"}, 400, close=True)

    def _student_drafts(self, *, key=None, head=False, raw=None, recover=False) -> None:
        session = self._student()
        if not session:
            self._send_json({"detail": "Сначала войди в аккаунт."}, 401, head=head)
            return
        if not practice_open() or (raw is not None and not self._csrf_ok(session["csrf_hash"])):
            self._send_json({"detail": "Синхронизация пока недоступна."}, 403, head=head)
            return
        owner = session["student_id"]
        operation = "recover" if recover else "write" if raw is not None else "read"
        if not _RATE.allow(f"draft-{operation}:{owner}", 10 if recover else 240):
            self._send_json({"detail": "Повтори чуть позже."}, 429, head=head)
            return
        try:
            if raw is None:
                result, status = {"drafts": read_drafts(session, key),
                                  "drafts_recovered": session["drafts_recovered"]}, 200
            elif recover:
                result, status = recover_drafts(session, json.loads(raw.decode("utf-8"))), 200
            else:
                result, status = save_draft(session, json.loads(raw.decode("utf-8")))
        except PermissionError:
            self._send_json({"detail": "Нет доступа к этим черновикам."}, 403, head=head)
            return
        except DraftLimit:
            self._send_json({"detail": "Не хватает места для черновика в аккаунте."}, 413, head=head)
            return
        except (ValueError, KeyError, TypeError, RecursionError):
            self._send_json({"detail": "Некорректный черновик."}, 400, head=head)
            return
        self._send_json({"student_id": owner, **result}, status, head=head)

    def _student_history(self, path: str, method: str) -> None:
        head = method == "HEAD"
        session = self._student()
        if not session:
            self._send_json({"detail": "Сначала войди в аккаунт."}, 401, head=head)
            return
        owner = session["student_id"]
        if not practice_open() or active_assessment(owner):
            self._send_json({"detail": "История решений временно закрыта."}, 403, head=head)
            return
        if path == "/api/student/attempts":
            result = student_attempts(owner)
        else:
            key = path.removeprefix("/api/student/attempts/")
            attempt_id = int(key) if len(key) <= 19 and key.isascii() and key.isdecimal() else 0
            result = student_program(owner, attempt_id) if 0 < attempt_id < 2**63 else None
            if result is None:
                self._send_json({"detail": "Попытка не найдена."}, 404, head=head)
                return
        self._send_json({"student_id": owner, **result}, head=head)

    def _send_attempt(self, attempt: dict | None, missing: str, method: str) -> None:
        if not attempt:
            self._send_json({"detail": missing}, 404, head=method == "HEAD")
            return
        if method != "HEAD":
            attempt = dict(attempt)
            notes = teacher_discussions(attempt["id"]).get(attempt["id"])
            if notes:
                attempt["discussion"] = notes
            if attempt.get("problem_id") == "control":
                attempt["code"] = annotate_review(str(attempt.get("code") or ""))
            else:
                # Resolve the original ID, including archived tasks and aliases.
                # An imported journal can refer to a task missing from this bank.
                try:
                    problem = get_problem(attempt["problem_id"])
                except KeyError:
                    attempt["problem"] = None
                else:
                    attempt["problem"] = problem.public_dict(practice_assist=False)
        self._send_json(attempt, head=method == "HEAD")

    def _send_json(
        self,
        payload: dict | list,
        status: int = 200,
        cookie: tuple[str, str] | None = None,
        cookies: list[tuple[str, str, bool]] | None = None,
        cookie_age: int | None = None,
        head: bool = False,
        close: bool = False,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._headers_sent = True
        self._status = status
        self._security_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if close:
            self.send_header("Connection", "close")
        age = cookie_age if cookie_age is not None else 60 * 60 * self._cfg().session_hours
        items = list(cookies or [])
        if cookie is not None:
            items.append((cookie[0], cookie[1], True))
        for name, value, httponly in items:
            self._set_cookie(name, value, age, httponly=httponly)
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def _send_bytes(self, body: bytes, content_type: str, filename: str) -> None:
        self.send_response(200)
        self._headers_sent = True
        self._status = 200
        self._security_headers()
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Disposition", content_disposition("attachment", filename))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, path: Path, method: str = "GET") -> None:
        html = path.read_text(encoding="utf-8")
        html = html.replace("<!--APP_VERSION-->", escape(version_line()))
        data = html.encode("utf-8")
        self.send_response(200)
        self._headers_sent = True
        self._status = 200
        self._security_headers()
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if method != "HEAD":
            self.wfile.write(data)

    def _send_file(self, path: Path, content_type: str, method: str = "GET") -> None:
        if path.suffix not in {".js", ".css", ".svg", ".woff2"}:
            self._send_asset(path.read_bytes(), content_type, method)
            return
        meta = path.stat()
        compressed = path.suffix != ".woff2" and accepts_gzip(self.headers.get("Accept-Encoding", ""))
        data, etag = static_bytes(path, meta.st_mtime_ns, meta.st_size, compressed)
        self._send_asset(data, content_type, method, compressed, etag)

    def _send_asset(self, data: bytes, content_type: str, method: str,
                    compressed: bool = False, etag: str = "") -> None:
        unchanged = etag and self.headers.get("If-None-Match") == etag
        self._status = 304 if unchanged else 200
        self.send_response(self._status)
        self._headers_sent = True
        self._security_headers(revalidate=bool(etag))
        self.send_header("Vary", "Accept-Encoding")
        if etag:
            self.send_header("ETag", etag)
        if unchanged:
            self.end_headers()
            return
        if compressed:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if method != "HEAD":
            self.wfile.write(data)


def main() -> None:
    reset_config()
    cfg = get_config()
    if cfg.is_production:
        cfg.require_teacher_secret()
        cfg.require_runner()
    init_store()
    server = BoundedThreadingHTTPServer((cfg.host, cfg.port), Handler, cfg.http_threads)
    if ans_review.enabled():
        mentor_retry.start()
    print(f"Проверяльщик: http://{cfg.host}:{cfg.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
