from __future__ import annotations

import csv
import hashlib
import io
import json
import random
import re
import secrets
import sqlite3
import threading
import time
from collections import Counter, deque
from pathlib import Path
from typing import Any

from checker.auth import hash_pin, hash_token, new_token, verify_pin
from checker.config import get_config, reset_config
from checker.discussion import DiscussionIndex
from checker.migrations import (
    CURRENT_SCHEMA_VERSION,
    _normalise_name,
    migrate,
)
from checker.problems import archived_summaries, canonical_id, distinct_problems, equivalent_ids
from checker.runner import set_runner

_LOCK = threading.Lock()
_READY_FOR = ""
_CONN: sqlite3.Connection | None = None
_CONN_PATH = ""
_DISCUSSIONS = DiscussionIndex()


def db_path() -> Path:
    return get_config().db_path


def _connect() -> sqlite3.Connection:
    global _CONN, _CONN_PATH
    path = str(db_path())
    if _CONN is not None and _CONN_PATH == path:
        return _CONN
    if _CONN is not None:
        try:
            _CONN.close()
        except sqlite3.Error:
            pass
        _CONN = None
        _CONN_PATH = ""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
    except sqlite3.Error:
        pass
    _CONN = conn
    _CONN_PATH = path
    return conn


def init_store() -> None:
    global _READY_FOR, _DISCUSSIONS
    with _LOCK:
        marker = str(db_path())
        if _READY_FOR == marker:
            return
        conn = _connect()
        migrate(conn)
        # Optional tables extend v9 without changing any existing table. A
        # rollback can still serve the same journal. A later upgrade must
        # match both owner and token before using a pre-rollback snapshot.
        with conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS control_variants (
                    student_id TEXT PRIMARY KEY REFERENCES control_sittings(student_id) ON DELETE CASCADE,
                    token TEXT NOT NULL, bank_json TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS control_files (
                    name TEXT NOT NULL, version TEXT NOT NULL, data BLOB NOT NULL,
                    PRIMARY KEY (name, version)
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS check_submissions (
                    attempt_id INTEGER PRIMARY KEY REFERENCES attempts(id) ON DELETE CASCADE,
                    student_id TEXT NOT NULL, submission_id TEXT NOT NULL,
                    restricted INTEGER NOT NULL, result_json TEXT,
                    UNIQUE(student_id, submission_id)
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_recent_check_results
                ON check_submissions(attempt_id) WHERE result_json IS NOT NULL
            """)
            # One short-lived webhook body per unanswered request. No webhook URL,
            # auth headers or bot credentials are persisted here.
            conn.execute("""
                CREATE TABLE IF NOT EXISTS mentor_retries (
                    kind TEXT NOT NULL, item_id INTEGER NOT NULL,
                    due REAL NOT NULL, expires REAL NOT NULL, body BLOB NOT NULL,
                    PRIMARY KEY (kind, item_id)
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_mentor_due ON mentor_retries(due)")
            # Private workspace, independent of submitted attempts and their grades.
            # A null code is a reset with a revision, so stale devices cannot revive it.
            conn.execute("""
                CREATE TABLE IF NOT EXISTS student_drafts (
                    student_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
                    slot TEXT NOT NULL, copy INTEGER NOT NULL DEFAULT 0,
                    revision TEXT NOT NULL, code TEXT, size INTEGER NOT NULL, updated REAL NOT NULL,
                    PRIMARY KEY (student_id, slot, copy)
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS draft_recoveries (
                    student_id TEXT PRIMARY KEY REFERENCES students(id) ON DELETE CASCADE,
                    completed_at REAL NOT NULL
                )
            """)
        _DISCUSSIONS = DiscussionIndex()
        _READY_FOR = marker


def reset_ready() -> None:
    global _READY_FOR, _CONN, _CONN_PATH
    with _LOCK:
        if _CONN is not None:
            try:
                _CONN.close()
            except sqlite3.Error:
                pass
            _CONN = None
            _CONN_PATH = ""
        _READY_FOR = ""
    set_runner(None)
    reset_config()


def clean_student_name(raw: object) -> str:
    display, _ = _normalise_name(raw)
    return display


def _insert_student(conn: sqlite3.Connection, display: str, normalised: str) -> str:
    sid = secrets.token_hex(16)
    conn.execute(
        """
        INSERT INTO students (id, display_name, normalized_name, created_at, legacy)
        VALUES (?, ?, ?, ?, 0)
        """,
        (sid, display, normalised, time.time()),
    )
    return sid


def _get_or_create_student(conn: sqlite3.Connection, name: str) -> str:
    display, normalised = _normalise_name(name)
    row = conn.execute(
        """
        SELECT id FROM students
        WHERE normalized_name = ?
        ORDER BY legacy ASC, created_at ASC
        LIMIT 1
        """,
        (normalised,),
    ).fetchone()
    if row:
        return str(row["id"])
    return _insert_student(conn, display, normalised)


def _live_session_exists(conn: sqlite3.Connection, student_id: str) -> bool:
    now = time.time()
    row = conn.execute(
        """
        SELECT 1 FROM student_sessions
        WHERE student_id = ? AND revoked_at IS NULL AND expires_at > ?
        LIMIT 1
        """,
        (student_id, now),
    ).fetchone()
    return row is not None


def _student_for_login(conn: sqlite3.Connection, name: str) -> str:
    """Give each live session its own identity when two pupils share a name.

    A returning pupil whose previous session has expired reuses that identity.
    A second pupil who logs in while the first session is still live gets a
    new row, so their progress does not overwrite the first.
    """
    display, normalised = _normalise_name(name)
    rows = conn.execute(
        """
        SELECT id FROM students
        WHERE normalized_name = ?
        ORDER BY created_at ASC, id ASC
        """,
        (normalised,),
    ).fetchall()
    ids = [str(row["id"]) for row in rows]
    if any(_live_session_exists(conn, sid) for sid in ids):
        return _insert_student(conn, display, normalised)
    if not ids:
        return _insert_student(conn, display, normalised)
    qmarks = ",".join("?" * len(ids))
    recent = conn.execute(
        f"""
        SELECT student_id FROM attempts
        WHERE student_id IN ({qmarks})
        ORDER BY ts DESC LIMIT 1
        """,
        ids,
    ).fetchone()
    if recent and recent["student_id"]:
        return str(recent["student_id"])
    return ids[-1]


def _dump_explanation(value: object) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, str):
        text = value.strip()
        return text[:200_000] if text else None
    try:
        return json.dumps(value, ensure_ascii=False)[:200_000]
    except (TypeError, ValueError):
        return None


def _load_explanation(raw: object) -> dict[str, Any] | None:
    if not raw:
        return None
    if isinstance(raw, dict):
        return raw
    try:
        data = json.loads(str(raw))
    except (TypeError, json.JSONDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _attempt_payload(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["explanation"] = _load_explanation(item.pop("explanation_json", None))
    return item


def _student_display_labels(conn: sqlite3.Connection) -> dict[str, str]:
    rows = conn.execute(
        """
        SELECT id, display_name, created_at
        FROM students
        ORDER BY created_at ASC, id ASC
        """
    ).fetchall()
    counts: dict[str, int] = {}
    indexes: dict[str, int] = {}
    for row in rows:
        key = str(row["display_name"]).casefold()
        counts[key] = counts.get(key, 0) + 1
        indexes[str(row["id"])] = counts[key]
    labels: dict[str, str] = {}
    for row in rows:
        sid = str(row["id"])
        name = str(row["display_name"])
        if counts.get(name.casefold(), 0) <= 1:
            labels[sid] = name
        else:
            labels[sid] = f"{name} · {indexes[sid]}"
    return labels


class DuplicateSubmission(Exception):
    """Another writer has already committed the attempt for this submission."""


class ExamChanged(Exception):
    """The pupil left or completed this sitting while the runner was busy."""


def checked_submission(student_id: str, submission_id: str, problem_id: str, code: str,
                       exam_id: int | None) -> dict[str, Any] | None:
    """Return only this pupil's recorded public verdict. Never re-run their code."""
    init_store()
    with _LOCK:
        conn = _connect()
        row = conn.execute("""
            SELECT s.attempt_id, s.restricted, s.result_json, a.problem_id, a.code, a.exam_id,
                   a.status, a.passed, a.total, a.message, a.explanation_json
            FROM check_submissions s JOIN attempts a ON a.id=s.attempt_id AND a.student_id=s.student_id
            WHERE s.student_id=? AND s.submission_id=?
        """, (student_id, submission_id)).fetchone()
        if not row:
            return None
        if (row["problem_id"], row["code"], row["exam_id"]) != (problem_id, code, exam_id):
            raise ValueError("submission mismatch")
        # Once the bounded detail cache expires, the journal is still authoritative.
        result = json.loads(row["result_json"]) if row["result_json"] else {
            "status": row["status"], "passed": row["passed"], "total": row["total"],
            "message": row["message"], "explanation": _load_explanation(row["explanation_json"]),
            "tests": [], "hints": [], "trace": [], "first_fail_index": None, "syntax": None,
        }
        result.update(attempt_id=row["attempt_id"], practice_assist=not row["restricted"], replayed=True)
        if exam_id is not None:
            exam = conn.execute("SELECT * FROM exams WHERE id=? AND student_id=?", (exam_id, student_id)).fetchone()
            if not exam or exam["status"] not in {"live", "done"}:
                raise ValueError("exam changed")
            if result["status"] == "ok":
                result["exam"] = _exam_progress(conn, exam)
        return result


def record_attempt(
    student: str,
    problem_id: str,
    status: str,
    passed: int,
    total: int,
    message: str,
    code: str,
    ts: float | None = None,
    student_id: str | None = None,
    student_session_id: str | None = None,
    explanation: dict[str, Any] | str | None = None,
    expected_exam_id: int | None = None,
    submission_id: str | None = None,
    public_result: dict[str, Any] | None = None,
    restricted: bool = False,
) -> int:
    init_store()
    details = None
    if submission_id and public_result:
        text = json.dumps(public_result, ensure_ascii=False, separators=(",", ":"))
        if len(text.encode("utf-8")) <= 65536:
            details = text
    with _LOCK, _connect() as conn:
        exam = None
        if expected_exam_id is not None:
            # Check under the same write transaction as the journal insert.
            # A late result must never become a practice attempt or a retake.
            conn.execute("BEGIN IMMEDIATE")
            exam = conn.execute(
                "SELECT * FROM exams WHERE id=? AND student_id=? AND status='live'",
                (expected_exam_id, student_id),
            ).fetchone()
            if not exam:
                raise ExamChanged
        attempt_id = _insert_attempt(
            conn, student, problem_id, status, passed, total, message, code, ts=ts,
            student_id=student_id, student_session_id=student_session_id, explanation=explanation,
            exam_id=expected_exam_id,
        )
        if submission_id:
            inserted = conn.execute("""
                INSERT INTO check_submissions(attempt_id, student_id, submission_id, restricted, result_json)
                VALUES(?,?,?,?,?) ON CONFLICT(student_id, submission_id) DO NOTHING
            """, (attempt_id, student_id, submission_id, int(restricted), details))
            if not inserted.rowcount:
                # Roll back the attempt itself if a second process won the race.
                raise DuplicateSubmission
            conn.execute("""
                UPDATE check_submissions SET result_json=NULL
                WHERE result_json IS NOT NULL AND attempt_id <= ?
            """, (attempt_id - 256,))
        if exam and status == "ok":
            _save_exam_progress(conn, _exam_progress(conn, exam), "live")
        return attempt_id


def _insert_attempt(
    conn: sqlite3.Connection,
    student: str,
    problem_id: str,
    status: str,
    passed: int,
    total: int,
    message: str,
    code: str,
    *,
    ts: float | None = None,
    student_id: str | None = None,
    student_session_id: str | None = None,
    explanation: dict[str, Any] | str | None = None,
    exam_id: int | None = None,
) -> int:
    """Insert into the caller's transaction while the store lock is held."""
    stamp = float(ts) if ts else time.time()
    name = clean_student_name(student)
    sid = student_id or _get_or_create_student(conn, name)
    row = conn.execute(
        "SELECT COALESCE(MAX(attempt_no), 0) AS n FROM attempts WHERE student_id = ? AND problem_id = ?",
        (sid, problem_id),
    ).fetchone()
    attempt_no = int(row["n"] if row else 0) + 1
    cursor = conn.execute(
        """
        INSERT INTO attempts (
            ts, student, problem_id, status, passed, total, message, code,
            student_id, student_session_id, attempt_no, exam_id, explanation_json
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            stamp,
            name,
            problem_id,
            status,
            passed,
            total,
            message,
            code,
            sid,
            student_session_id,
            attempt_no,
            exam_id,
            _dump_explanation(explanation),
        ),
    )
    return int(cursor.lastrowid)


def list_attempts(
    student: str = "",
    problem_id: str = "",
    limit: int = 120,
    student_id: str | None = None,
    include_code: bool = False,
) -> list[dict[str, Any]]:
    init_store()
    where: list[str] = []
    args: list[object] = []
    if student_id:
        where.append("student_id = ?")
        args.append(student_id)
    elif student:
        where.append("student = ?")
        args.append(student)
    if problem_id:
        ids = equivalent_ids(problem_id)
        where.append(f"problem_id IN ({','.join('?' for _ in ids)})")
        args.extend(ids)
    fields = "id, ts, student, problem_id, status, passed, total, message, student_id, explanation_json"
    if include_code:
        fields += ", code"
    sql = f"SELECT {fields} FROM attempts"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY ts DESC, id DESC LIMIT ?"
    args.append(max(1, min(limit, 500)))
    with _LOCK:
        conn = _connect()
        rows = conn.execute(sql, args).fetchall()
    return [_attempt_payload(row) for row in rows]


def student_attempts(student_id: str) -> dict[str, Any]:
    """Keep all versions selectable without loading programs or teacher notes."""
    init_store()
    with _LOCK:
        rows = _connect().execute(
            """SELECT id, ts, problem_id, status, passed, total, exam_id IS NOT NULL AS exam
               FROM attempts WHERE student_id = ? ORDER BY ts DESC, id DESC""",
            (student_id,),
        ).fetchall()
    return {
        "attempts": [dict(row) for row in rows],
        "archived": archived_summaries(row["problem_id"] for row in rows),
    }


def student_program(student_id: str, attempt_id: int) -> dict[str, Any] | None:
    init_store()
    with _LOCK:
        row = _connect().execute(
            "SELECT problem_id, code FROM attempts WHERE student_id = ? AND id = ?",
            (student_id, attempt_id),
        ).fetchone()
    if not row:
        return None
    if row["problem_id"] == "control":
        from checker.control import student_programs

        return {"programs": student_programs(row["code"])}
    return {"code": row["code"] or ""}


def get_attempt(attempt_id: int) -> dict[str, Any] | None:
    init_store()
    with _LOCK:
        conn = _connect()
        row = conn.execute(
            """
            SELECT id, ts, student, problem_id, status, passed, total, message, code,
                   student_id, explanation_json
            FROM attempts WHERE id = ?
            """,
            (attempt_id,),
        ).fetchone()
    return _attempt_payload(row) if row else None


def latest_attempt(
    student: str,
    problem_id: str,
    student_id: str | None = None,
) -> dict[str, Any] | None:
    init_store()
    with _LOCK:
        conn = _connect()
        if student_id:
            row = conn.execute(
                """
                SELECT id, ts, student, problem_id, status, passed, total, message, code,
                       student_id, explanation_json
                FROM attempts
                WHERE student_id = ? AND problem_id = ?
                ORDER BY ts DESC, id DESC LIMIT 1
                """,
                (student_id, problem_id),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT id, ts, student, problem_id, status, passed, total, message, code,
                       student_id, explanation_json
                FROM attempts
                WHERE student = ? AND problem_id = ?
                ORDER BY ts DESC, id DESC LIMIT 1
                """,
                (student, problem_id),
            ).fetchone()
    return _attempt_payload(row) if row else None


def previous_attempt_before(
    student_id: str,
    problem_id: str,
    before_attempt_id: int,
) -> dict[str, Any] | None:
    """Return the latest earlier attempt on the same problem, if any."""
    if not student_id or not problem_id or not before_attempt_id:
        return None
    init_store()
    with _LOCK:
        conn = _connect()
        row = conn.execute(
            """
            SELECT id, ts, student, problem_id, status, passed, total, message, code,
                   student_id, explanation_json, attempt_no
            FROM attempts
            WHERE student_id = ? AND problem_id = ? AND id < ?
            ORDER BY id DESC LIMIT 1
            """,
            (student_id, problem_id, int(before_attempt_id)),
        ).fetchone()
    if not row:
        return None
    item = _attempt_payload(row)
    item["attempt_no"] = int(row["attempt_no"] or 0)
    return item


def student_progress(student: str, student_id: str | None = None) -> dict[str, Any]:
    name = clean_student_name(student)
    if name == "без имени" and student_id is None:
        return {"student": "", "solved": [], "attempts": 0, "problems": {}}
    init_store()
    with _LOCK:
        conn = _connect()
        if student_id is not None:
            rows = conn.execute(
                "SELECT problem_id, status FROM attempts WHERE student_id = ?",
                (student_id,),
            ).fetchall()
            name_row = conn.execute("SELECT display_name FROM students WHERE id = ?", (student_id,)).fetchone()
            name = name_row["display_name"] if name_row else name
            view_rows = conn.execute(
                "SELECT problem_id, COUNT(*) AS n FROM solution_views WHERE student_id = ? GROUP BY problem_id",
                (student_id,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT problem_id, status FROM attempts WHERE student = ?", (name,)).fetchall()
            view_rows = conn.execute(
                "SELECT problem_id, COUNT(*) AS n FROM solution_views WHERE student = ? GROUP BY problem_id",
                (name,),
            ).fetchall()
    problems: dict[str, dict[str, Any]] = {}
    for row in rows:
        cell = problems.setdefault(canonical_id(row["problem_id"]), {"attempts": 0, "fails": 0, "solved": False})
        cell["attempts"] += 1
        if row["status"] == "ok":
            cell["solved"] = True
        else:
            cell["fails"] += 1
    solved = sorted(pid for pid, cell in problems.items() if cell["solved"])
    views = {}
    for row in view_rows:
        pid = canonical_id(row["problem_id"])
        views[pid] = views.get(pid, 0) + int(row["n"])
    return {"student": name, "solved": solved, "attempts": len(rows), "problems": problems, "solution_views": views}


def _problem_count(student: str, problem_id: str, student_id: str | None, *,
                   views: bool = False, failures: bool = False) -> int:
    name = clean_student_name(student)
    if (name == "без имени" and student_id is None) or not problem_id:
        return 0
    ids = equivalent_ids(problem_id)
    table = "solution_views" if views else "attempts"
    field = "student_id" if student_id is not None else "student"
    condition = " AND status != 'ok'" if failures else ""
    init_store()
    with _LOCK:
        row = _connect().execute(
            f"SELECT COUNT(*) FROM {table} WHERE {field} = ? "
            f"AND problem_id IN ({','.join('?' for _ in ids)}){condition}",
            (student_id if student_id is not None else name, *ids),
        ).fetchone()
    return int(row[0])


def problem_attempt_count(student: str, problem_id: str, student_id: str | None = None) -> int:
    return _problem_count(student, problem_id, student_id)


def failed_attempt_count(student: str, problem_id: str, student_id: str | None = None) -> int:
    return _problem_count(student, problem_id, student_id, failures=True)


def record_solution_view(
    student: str,
    problem_id: str,
    *,
    student_id: str | None = None,
    student_session_id: str | None = None,
    ts: float | None = None,
) -> int:
    init_store()
    stamp = float(ts) if ts else time.time()
    name = clean_student_name(student)
    with _LOCK:
        conn = _connect()
        sid = student_id or _get_or_create_student(conn, name)
        cursor = conn.execute(
            """
            INSERT INTO solution_views
                (ts, student, problem_id, student_id, student_session_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            (stamp, name, problem_id, sid, student_session_id),
        )
        conn.commit()
        return int(cursor.lastrowid)


def solution_view_count(student: str, problem_id: str, student_id: str | None = None) -> int:
    return _problem_count(student, problem_id, student_id, views=True)


def list_solution_views(limit: int = 200) -> list[dict[str, Any]]:
    init_store()
    with _LOCK:
        conn = _connect()
        rows = conn.execute(
            "SELECT id, ts, student, problem_id, student_id FROM solution_views ORDER BY ts DESC LIMIT ?",
            (max(1, min(int(limit), 1000)),),
        ).fetchall()
    return [dict(row) for row in rows]


def export_attempts(limit: int | None = None, include_code: bool = False) -> list[dict[str, Any]]:
    init_store()
    fields = ("a.id, a.ts, a.student, a.problem_id, a.status, a.passed, a.total, a.message, "
              "a.student_id, s.created_at AS student_created_at")
    if include_code:
        fields += ", a.code"
    sql = (f"SELECT {fields} FROM attempts a LEFT JOIN students s ON s.id = a.student_id "
           "ORDER BY a.ts DESC, a.id DESC")
    args: list[object] = []
    if limit is not None:
        sql += " LIMIT ?"
        args.append(max(1, min(limit, 200_000)))
    with _LOCK:
        conn = _connect()
        rows = conn.execute(sql, args).fetchall()
    return [dict(row) for row in rows]


def export_csv(limit: int | None = None) -> str:
    rows = export_attempts(limit, include_code=False)
    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.writer(buf, delimiter=";", lineterminator="\n")
    # Keep the original display columns first. Local time rounded to seconds
    # and display names alone cannot identify a submission on another computer.
    writer.writerow(["время", "ученик", "задача", "статус", "пройдено", "всего", "сообщение",
                     "student_id", "student_created_at", "ts"])
    for row in rows:
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(row["ts"]))
        writer.writerow(
            [
                stamp,
                row["student"],
                row["problem_id"],
                row["status"],
                row["passed"],
                row["total"],
                row["message"],
                row["student_id"],
                row["student_created_at"],
                row["ts"],
            ]
        )
    return buf.getvalue()


class JournalFileError(ValueError):
    """A submitted paper cannot be transferred with its original input data."""


def _paper_files(attempts: list) -> set[tuple[str, str]]:
    """Files referenced by submitted control questions, excluding unfinished papers."""
    from checker.control import review_rows

    refs = set()
    for attempt in attempts:
        if not isinstance(attempt, dict) or str(attempt.get("problem_id")).strip() != "control":
            continue
        for row in review_rows(str(attempt.get("code") or "")):
            grading = row.get("grading")
            question = grading.get("question") if isinstance(grading, dict) else None
            if isinstance(question, dict) and "file_version" in question:
                name, version = question.get("file"), question.get("file_version")
                if (not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}\.txt", name)
                        or not isinstance(version, str) or not re.fullmatch("[0-9a-f]{64}", version)):
                    raise JournalFileError("invalid control file reference")
                refs.add((name, version))
    return refs


def _check_file_data(data: bytes | None, version: str) -> None:
    if (not isinstance(data, bytes) or len(data) > 1_500_000 or not re.fullmatch(rb"[0-9\n -]+", data)
            or hashlib.sha256(data).hexdigest() != version):
        raise JournalFileError("missing or damaged control file")


def export_backup_json() -> dict[str, Any]:
    init_store()
    with _LOCK:
        conn = _connect()
        attempts = [dict(row) for row in conn.execute("SELECT * FROM attempts ORDER BY id").fetchall()]
        solution_views = [dict(row) for row in conn.execute("SELECT * FROM solution_views ORDER BY id").fetchall()]
        exams = [dict(row) for row in conn.execute("SELECT * FROM exams ORDER BY id").fetchall()]
        students = [dict(row) for row in conn.execute("SELECT id, display_name, normalized_name, created_at, legacy, password_hash FROM students ORDER BY created_at").fetchall()]
    # Files are immutable. Parse the large reviews outside the journal lock.
    files = []
    for name, version in sorted(_paper_files(attempts)):
        data = control_file_copy(name, version)
        _check_file_data(data, version)
        files.append({"name": name, "version": version, "text": data.decode("ascii")})
    return {
        "format": "informatics-checker-backup",
        "version": CURRENT_SCHEMA_VERSION,
        "attempts": attempts,
        "control_files": files,
        "solution_views": solution_views,
        "exams": exams,
        "students": students,
    }


def teacher_discussions(through: int) -> dict[int, list[dict]]:
    """Fetch only unseen programs in short batches. Leave grading free to write."""
    init_store()
    index = _DISCUSSIONS

    def read_batch(after, end):
        with _LOCK:
            if index is not _DISCUSSIONS:
                return []
            return _connect().execute("""
                SELECT id, ts, student_id, problem_id, status, code FROM attempts
                WHERE id > ? AND id <= ? ORDER BY id LIMIT 32
            """, (after, end)).fetchall()

    return index.notes(through, read_batch)


def summarize(*, since: float = 0.0) -> dict[str, Any]:
    init_store()
    with _LOCK:
        conn = _connect()
        rows = conn.execute(
            """
            SELECT id, ts, student, problem_id, status, passed, total, message, student_id
            FROM attempts
            WHERE ts >= ?
            ORDER BY ts ASC, id ASC
            """,
            (since,),
        ).fetchall()
        labels = _student_display_labels(conn)
        total_attempts = len(rows)
        # The activity feed is capped. Count the whole selected period for the grid.
        view_rows = conn.execute(
            """SELECT student_id, student, problem_id, COUNT(*) AS n FROM solution_views
               WHERE ts >= ? GROUP BY student_id, student, problem_id""",
            (since,),
        ).fetchall()
        recent_views = conn.execute(
            """SELECT id, ts, student, problem_id, student_id FROM solution_views
               WHERE ts >= ? ORDER BY ts DESC, id DESC LIMIT 200""",
            (since,),
        ).fetchall()
    notes = teacher_discussions(max((row["id"] for row in rows), default=0))
    discussions = []
    view_counts = Counter()
    for row in view_rows:
        key = row["student_id"] or f"name:{row['student']}"
        view_counts[key, canonical_id(row["problem_id"])] += row["n"]
    students: dict[str, dict[str, Any]] = {}
    for row in rows:
        sid = str(row["student_id"] or "")
        key = sid or f"name:{row['student']}"
        name = labels.get(sid) or row["student"]
        bucket = students.setdefault(
            key,
            {
                "id": sid,
                "name": name,
                "display_name": row["student"],
                "attempts": 0,
                "solved": 0,
                "last_ts": 0.0,
                "problems": {},
            },
        )
        bucket["attempts"] += 1
        bucket["last_ts"] = row["ts"]
        pid = canonical_id(row["problem_id"])
        cell = bucket["problems"].setdefault(
            pid,
            {
                "problem_id": pid,
                "solution_views": view_counts[key, pid],
                "attempts": 0,
                "failures": 0,
                "status": row["status"],
                "passed": row["passed"],
                "total": row["total"],
                "ts": row["ts"],
                "attempt_id": row["id"],
                "best_attempt_id": row["id"],
                "best_status": row["status"],
                "best_passed": row["passed"],
                "best_total": row["total"],
            },
        )
        if row["id"] in notes:
            cell["discussion_id"] = row["id"]
            discussions.append({
                "id": row["id"], "student": name, "student_id": sid, "ts": row["ts"], "problem_id": pid,
                "label": notes[row["id"]][0]["label"],
            })
        cell["attempts"] += 1
        cell["failures"] += int(row["status"] != "ok")
        cell["status"] = row["status"]
        cell["passed"] = row["passed"]
        cell["total"] = row["total"]
        cell["ts"] = row["ts"]
        cell["attempt_id"] = row["id"]
        if row["status"] == "ok":
            cell["best_status"] = "ok"
            cell["best_attempt_id"] = row["id"]
            cell["best_passed"] = row["passed"]
            cell["best_total"] = row["total"]
        elif cell.get("best_status") != "ok":
            cell["best_status"] = row["status"]
            cell["best_attempt_id"] = row["id"]
            cell["best_passed"] = row["passed"]
            cell["best_total"] = row["total"]

    roster = []
    for bucket in students.values():
        bucket["solved"] = sum(1 for cell in bucket["problems"].values() if cell.get("best_status") == "ok")
        roster.append(bucket)
    roster.sort(key=lambda item: (-item["solved"], -item["attempts"], item["name"].lower()))
    stuck: list[dict[str, Any]] = []
    for bucket in roster:
        for cell in bucket["problems"].values():
            if cell.get("best_status") == "ok":
                continue
            if int(cell.get("attempts") or 0) < 3:
                continue
            stuck.append(
                {
                    "student": bucket["name"],
                    "student_id": bucket.get("id") or "",
                    "problem_id": cell["problem_id"],
                    "attempts": cell["attempts"],
                    "passed": cell.get("best_passed", cell.get("passed", 0)),
                    "total": cell.get("best_total", cell.get("total", 0)),
                    "ts": cell.get("ts", 0),
                }
            )
    stuck.sort(key=lambda item: (-item["attempts"], -item["ts"]))
    catalog = distinct_problems()
    by_problem = {item.id: item for item in catalog}
    topic_stats: dict[str, dict[str, Any]] = {}
    task_stats: dict[str, dict[str, Any]] = {}
    for item in catalog:
        topic_stats.setdefault(item.topic, {
            "topic": item.topic,
            "tasks": 0,
            "attempted": 0,
            "solved": 0,
            "attempts": 0,
        })["tasks"] += 1
    for bucket in roster:
        for problem_id, cell in bucket["problems"].items():
            problem = by_problem.get(problem_id)
            if not problem:
                continue
            stat = topic_stats[problem.topic]
            task = task_stats.setdefault(problem_id, {
                "problem_id": problem_id,
                "title": problem.title,
                "topic": problem.topic,
                "level": problem.level,
                "attempts": 0,
                "fails": 0,
                "solved": 0,
            })
            task["attempts"] += cell["attempts"]
            task["fails"] += cell["failures"]
            stat["attempted"] += 1
            stat["attempts"] += cell["attempts"]
            if cell.get("best_status") == "ok":
                stat["solved"] += 1
                task["solved"] += 1
    for stat in topic_stats.values():
        stat["success_rate"] = round(stat["solved"] / stat["attempted"] * 100) if stat["attempted"] else 0
    hard_tasks = list(task_stats.values())
    for task in hard_tasks:
        # "solved" counts pupils. The rate counts submissions, including retries.
        task["successful_attempts"] = task["attempts"] - task["fails"]
        task["success_rate"] = int(100 * task["successful_attempts"] / task["attempts"] + 0.5)
    hard_tasks.sort(key=lambda item: (-item["fails"], item["success_rate"], -item["attempts"]))
    now = time.time()
    inactive = [
        {"name": item["name"], "student_id": item.get("id") or "", "last_ts": item["last_ts"]}
        for item in roster
        if not item["last_ts"] or now - item["last_ts"] > 45 * 60
    ]
    recent = [
        {
            "id": row["id"],
            "ts": row["ts"],
            "student_id": row["student_id"] or "",
            "student": labels.get(row["student_id"], row["student"]),
            "problem_id": canonical_id(row["problem_id"]),
            "status": row["status"],
            "passed": row["passed"],
            "total": row["total"],
            "message": row["message"],
        }
        for row in reversed(rows[-40:])
    ]
    return {
        "students": roster,
        "total_attempts": total_attempts,
        "total_students": len(roster),
        "stuck": stuck[:40],
        "topics": sorted(topic_stats.values(), key=lambda item: (-item["attempts"], item["topic"])),
        "hard_tasks": hard_tasks[:40],
        "archived_problems": archived_summaries(pid for student in roster for pid in student["problems"]),
        "inactive": inactive[:40],
        "exams": exam_board(),
        "solution_views": [
            dict(row, student=labels.get(row["student_id"], row["student"]), problem_id=canonical_id(row["problem_id"]))
            for row in recent_views
        ],
        "controls": control_report(since=since),
        "discussions": discussions[::-1],
        "recent": recent,
    }


def _control_items(code: str) -> list[dict[str, Any]]:
    """Per-task marks for the class table. Answers and code stay out of the summary."""
    try:
        review = json.loads(code or "[]")
    except json.JSONDecodeError:
        return []
    if not isinstance(review, list):
        return []
    items: list[dict[str, Any]] = []
    for row in review:
        if not isinstance(row, dict):
            continue
        items.append({
            "topic": str(row.get("topic") or "")[:80],
            "title": str(row.get("title") or "")[:160],
            "ok": bool(row.get("ok")),
        })
    return items


def latest_control_records(*, since: float = 0.0) -> list[dict[str, Any]]:
    """Fetch one review per pupil. Legacy attempts without an ID use their name."""
    init_store()
    with _LOCK:
        conn = _connect()
        labels = _student_display_labels(conn)
        rows = conn.execute(
            """
            WITH ranked AS (
                SELECT id, COUNT(*) OVER pupil AS attempts,
                       ROW_NUMBER() OVER (pupil ORDER BY ts DESC, id DESC) AS position
                FROM attempts
                WHERE problem_id = 'control' AND ts >= ?
                WINDOW pupil AS (PARTITION BY COALESCE(NULLIF(student_id, ''), 'name:' || student))
            )
            SELECT a.id, a.ts, a.student, a.student_id, a.status, a.passed,
                   a.total, a.message, a.code, ranked.attempts
            FROM ranked JOIN attempts a ON a.id = ranked.id
            WHERE ranked.position = 1
            ORDER BY a.ts DESC, a.id DESC
            """,
            (since,),
        ).fetchall()
    return [dict(row, student=labels.get(row["student_id"], row["student"])) for row in rows]


def control_report(*, since: float = 0.0) -> dict[str, Any]:
    """Latest control result per pupil in the period, plus all papers still in progress."""
    records = latest_control_records(since=since)
    init_store()
    with _LOCK:
        conn = _connect()
        labels = _student_display_labels(conn)
        live_rows = conn.execute(
            """
            SELECT students.display_name AS student, students.id AS student_id,
                   control_sittings.started, control_sittings.deadline
            FROM control_sittings
            JOIN students ON students.id = control_sittings.student_id
            WHERE control_sittings.finished_at IS NULL
            ORDER BY control_sittings.started DESC
            """
        ).fetchall()
    latest = []
    for row in records:
        passed = int(row["passed"] or 0)
        total = int(row["total"] or 0)
        latest.append({
            "student": row["student"],
            "student_id": row["student_id"] or "",
            "id": int(row["id"]),
            "ts": row["ts"],
            "status": row["status"],
            "passed": passed,
            "total": total,
            "percent": (passed * 100 // total) if total else 0,
            "message": row["message"],
            "attempts": int(row["attempts"]),
            "items": _control_items(str(row.get("code") or "")),
        })
    return {
        "latest": latest,
        "live": [
            {"student": labels.get(row["student_id"], row["student"]), "student_id": row["student_id"],
             "started": row["started"], "deadline": row["deadline"]}
            for row in live_rows
        ],
    }


def _exam_row(row: sqlite3.Row) -> dict[str, Any]:
    try:
        ids = json.loads(row["problem_ids"] or "[]")
    except json.JSONDecodeError:
        ids = []
    if not isinstance(ids, list):
        ids = []
    skipped_raw = row["skipped_ids"] if "skipped_ids" in row.keys() else "[]"
    try:
        skipped = json.loads(skipped_raw or "[]")
    except json.JSONDecodeError:
        skipped = []
    if not isinstance(skipped, list):
        skipped = []
    return {
        "id": row["id"],
        "ts": row["ts"],
        "student": row["student"],
        "topic": row["topic"],
        "status": row["status"],
        "solved": row["solved"],
        "total": row["total"],
        "skipped": row["skipped"],
        "problem_ids": [str(item) for item in ids][:40],
        "skipped_ids": [str(item) for item in skipped][:40],
        "updated": row["updated"],
    }


def exam_board() -> dict[str, Any]:
    init_store()
    now = time.time()
    with _LOCK:
        conn = _connect()
        labels = _student_display_labels(conn)
        live_rows = conn.execute(
            """
            SELECT id, ts, student, student_id, topic, status, solved, total, skipped, problem_ids, skipped_ids, updated
            FROM exams
            WHERE status = 'live' AND updated >= ?
            ORDER BY updated DESC
            LIMIT 80
            """,
            (now - 3 * 3600,),
        ).fetchall()
        recent_rows = conn.execute(
            """
            SELECT id, ts, student, student_id, topic, status, solved, total, skipped, problem_ids, skipped_ids, updated
            FROM exams
            WHERE status IN ('done', 'left')
            ORDER BY updated DESC
            LIMIT 40
            """
        ).fetchall()

    def entry(row: sqlite3.Row) -> dict[str, Any]:
        sid = row["student_id"] or ""
        return dict(_exam_row(row), student_id=sid, student=labels.get(sid, row["student"]))

    return {"live": [entry(row) for row in live_rows], "recent": [entry(row) for row in recent_rows]}


def pick_exam_ids(topic: str, student_id: str, seed: str) -> list[str]:
    pool = [item for item in distinct_problems() if item.topic == topic]
    if not pool:
        return []

    def order(item) -> str:
        return hashlib.sha256(f"{seed}:{student_id}:{item.id}".encode("utf-8")).hexdigest()

    buckets = {"старт": [], "средне": [], "сложно": []}
    for item in sorted(pool, key=order):
        buckets.get(item.level, buckets["средне"]).append(item)
    picked = []

    def take(level: str, count: int) -> None:
        bucket = buckets[level]
        while count > 0 and bucket:
            picked.append(bucket.pop(0))
            count -= 1

    take("старт", 3)
    take("средне", 3)
    take("сложно", 2)
    rest = [item for item in sorted(pool, key=order) if item not in picked]
    for item in rest:
        if len(picked) >= 8:
            break
        picked.append(item)
    return [item.id for item in picked[:8]]


def _exam_progress(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    exam = _exam_row(row)
    solved = {item[0] for item in conn.execute(
        "SELECT DISTINCT problem_id FROM attempts WHERE exam_id = ? AND student_id = ? AND status = 'ok'",
        (row["id"], row["student_id"]),
    )}
    ids = exam["problem_ids"]
    exam["archived_problems"] = archived_summaries(ids)
    exam["solved_ids"] = [pid for pid in ids if pid in solved]
    exam["skipped_ids"] = [pid for pid in ids if pid in exam["skipped_ids"] and pid not in solved]
    exam.update(solved=len(exam["solved_ids"]), skipped=len(exam["skipped_ids"]), total=len(ids))
    return exam


def start_exam(student: str, topic: str, problem_ids: list[str] | None = None, student_id: str | None = None) -> dict[str, Any]:
    name = clean_student_name(student)
    topic_name = " ".join(str(topic or "").split())[:80] or "тема"
    now = time.time()
    init_store()
    with _LOCK, _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        sid = student_id or _get_or_create_student(conn, name)
        live = conn.execute(
            """
            SELECT id, ts, student, topic, status, solved, total, skipped, problem_ids, skipped_ids, updated, student_id
            FROM exams WHERE student_id = ? AND status = 'live' ORDER BY updated DESC LIMIT 1
            """,
            (sid,),
        ).fetchone()
        # A stale practice tab may be showing a different topic. Only an
        # explicit exit may discard a sitting already in progress.
        if live:
            return _exam_progress(conn, live)
        seed = hashlib.sha256(f"{sid}:{topic_name}:{now}:{random.random()}".encode("utf-8")).hexdigest()
        ids = pick_exam_ids(topic_name, sid, seed)
        payload = json.dumps(ids, ensure_ascii=False)
        cursor = conn.execute(
            """
            INSERT INTO exams (
                ts, student, topic, status, solved, total, skipped, problem_ids, updated,
                student_id, exam_seed, skipped_ids
            )
            VALUES (?, ?, ?, 'live', 0, ?, 0, ?, ?, ?, ?, '[]')
            """,
            (now, name, topic_name, len(ids), payload, now, sid, seed),
        )
        exam_id = int(cursor.lastrowid)
    return {
        "id": exam_id,
        "student": name,
        "topic": topic_name,
        "status": "live",
        "solved": 0,
        "solved_ids": [],
        "total": len(ids),
        "skipped": 0,
        "problem_ids": ids,
        "skipped_ids": [],
    }


def _save_exam_progress(conn: sqlite3.Connection, exam: dict[str, Any], status: str) -> None:
    now = time.time()
    if status == "live" and exam["total"] and exam["solved"] == exam["total"]:
        status = "done"
    exam.update(status=status, updated=now)
    conn.execute(
        """
        UPDATE exams
        SET solved = ?, skipped = ?, total = ?, status = ?, updated = ?, skipped_ids = ?, finished_at = ?
        WHERE id = ?
        """,
        (exam["solved"], exam["skipped"], exam["total"], status, now,
         json.dumps(exam["skipped_ids"]), now if status != "live" else None, exam["id"]),
    )


def update_exam(
    student: str,
    *,
    solved: int | None = None,
    skipped: int | None = None,
    total: int | None = None,
    status: str | None = None,
    student_id: str | None = None,
    skip_problem: str | None = None,
    exam_id: int | None = None,
) -> dict[str, Any] | None:
    name = clean_student_name(student)
    if name == "без имени" and student_id is None:
        return None
    init_store()
    with _LOCK, _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if student_id is not None:
            row = conn.execute(
                """
                SELECT id, ts, student, topic, status, solved, total, skipped, problem_ids, skipped_ids, updated, student_id
                FROM exams
                WHERE student_id = ? AND status = 'live'
                ORDER BY updated DESC
                LIMIT 1
                """,
                (student_id,),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT id, ts, student, topic, status, solved, total, skipped, problem_ids, skipped_ids, updated, student_id
                FROM exams
                WHERE student = ? AND status = 'live'
                ORDER BY updated DESC
                LIMIT 1
                """,
                (name,),
            ).fetchone()
        if not row or (exam_id is not None and row["id"] != exam_id):
            return None
        exam = _exam_progress(conn, row)
        if (skip_problem in exam["problem_ids"] and skip_problem not in exam["solved_ids"]
                and skip_problem not in exam["skipped_ids"]):
            exam["skipped_ids"].append(skip_problem)
            exam["skipped"] += 1
        new_status = status if status in {"live", "done", "left"} else row["status"]
        _save_exam_progress(conn, exam, new_status)
        return exam


def student_exam(student_id: str, exam_id: int) -> dict[str, Any] | None:
    """Read this pupil's exact sitting without touching its activity timestamp."""
    init_store()
    with _LOCK:
        conn = _connect()
        row = conn.execute("SELECT * FROM exams WHERE id=? AND student_id=?", (exam_id, student_id)).fetchone()
        return _exam_progress(conn, row) if row else None


def live_exam(student_id: str) -> dict[str, Any] | None:
    init_store()
    with _LOCK:
        conn = _connect()
        row = conn.execute(
            """
            SELECT id, ts, student, topic, status, solved, total, skipped, problem_ids, skipped_ids, updated, student_id
            FROM exams
            WHERE student_id = ? AND status = 'live'
            ORDER BY updated DESC LIMIT 1
            """,
            (student_id,),
        ).fetchone()
        if not row:
            return None
        return _exam_progress(conn, row)


PASSWORD_MIN = 4
PASSWORD_MAX = 72


class StudentAuthError(ValueError):
    def __init__(self, code: str, detail: str):
        self.code = code
        self.detail = detail
        super().__init__(detail)


def clean_student_password(raw: object) -> str:
    if not isinstance(raw, str):
        raise StudentAuthError("password", "Пароль от 4 до 72 символов.")
    password = raw.strip()
    if not (PASSWORD_MIN <= len(password) <= PASSWORD_MAX):
        raise StudentAuthError("password", "Пароль от 4 до 72 символов.")
    return password


def _student_row(conn: sqlite3.Connection, name: str) -> sqlite3.Row | None:
    _, normalised = _normalise_name(name)
    return conn.execute(
        """
        SELECT id, display_name, password_hash FROM students
        WHERE normalized_name = ?
        ORDER BY legacy ASC, created_at ASC
        LIMIT 1
        """,
        (normalised,),
    ).fetchone()


def _issue_student_session(conn: sqlite3.Connection, sid: str, display: str, hours: int) -> dict[str, Any]:
    token = new_token()
    csrf = new_token()
    session_id = new_token()
    now = time.time()
    # Allow a phone, home and classroom browsers to stay signed in. Password
    # changes and an explicit sign-out everywhere still revoke every session.
    conn.execute("""
        UPDATE student_sessions SET revoked_at = ? WHERE id IN (
            SELECT id FROM student_sessions WHERE student_id = ?
            AND revoked_at IS NULL AND expires_at > ?
            ORDER BY created_at DESC, rowid DESC LIMIT -1 OFFSET 3
        )
    """, (now, sid, now))
    conn.execute(
        """
        INSERT INTO student_sessions (id, student_id, token_hash, csrf_hash, created_at, expires_at, revoked_at)
        VALUES (?, ?, ?, ?, ?, ?, NULL)
        """,
        (session_id, sid, hash_token(token), hash_token(csrf), now, now + hours * 3600),
    )
    return {"token": token, "csrf": csrf, "student_id": sid, "student": display, "session_id": session_id}


def create_student_session(name: str, hours: int = 12) -> dict[str, Any]:
    clean = clean_student_name(name)
    if clean == "без имени":
        raise ValueError("name")
    init_store()
    with _LOCK:
        conn = _connect()
        sid = _student_for_login(conn, clean)
        token = new_token()
        csrf = new_token()
        session_id = new_token()
        now = time.time()
        conn.execute(
            """
            INSERT INTO student_sessions (id, student_id, token_hash, csrf_hash, created_at, expires_at, revoked_at)
            VALUES (?, ?, ?, ?, ?, ?, NULL)
            """,
            (session_id, sid, hash_token(token), hash_token(csrf), now, now + hours * 3600),
        )
        conn.commit()
    return {"token": token, "csrf": csrf, "student_id": sid, "student": clean, "session_id": session_id}


def lookup_student_account(name: str) -> dict[str, Any] | None:
    clean = clean_student_name(name)
    if clean == "без имени":
        return None
    init_store()
    with _LOCK:
        row = _student_row(_connect(), clean)
    if not row:
        return None
    return {
        "student": row["display_name"],
        "has_password": bool(row["password_hash"]),
    }


def register_student(name: str, password: str, hours: int = 12) -> dict[str, Any]:
    clean = clean_student_name(name)
    if clean == "без имени":
        raise StudentAuthError("name", "Напиши имя, как в журнале.")
    secret = clean_student_password(password)
    init_store()
    with _LOCK:
        conn = _connect()
        if _student_row(conn, clean):
            raise StudentAuthError("taken", "Такое имя уже занято. Войди со своим паролем.")
        sid = secrets.token_hex(16)
        _, normalised = _normalise_name(clean)
        conn.execute(
            """
            INSERT INTO students (id, display_name, normalized_name, created_at, legacy, password_hash)
            VALUES (?, ?, ?, ?, 0, ?)
            """,
            (sid, clean, normalised, time.time(), hash_pin(secret)),
        )
        session = _issue_student_session(conn, sid, clean, hours)
        conn.commit()
    return session


def login_student(name: str, password: str, hours: int = 12) -> dict[str, Any]:
    clean = clean_student_name(name)
    if clean == "без имени":
        raise StudentAuthError("name", "Напиши имя, как в журнале.")
    secret = clean_student_password(password)
    init_store()
    with _LOCK:
        conn = _connect()
        # A merge may bring a second account with the same login, even with
        # the same password. Never authenticate against an arbitrary first row.
        rows = conn.execute(
            """SELECT id, display_name, password_hash FROM students
               WHERE normalized_name = ?
               ORDER BY (COALESCE(password_hash, '') != '') DESC LIMIT 2""",
            (_normalise_name(clean)[1],),
        ).fetchall()
        if not rows:
            raise StudentAuthError("missing", "Нет такого аккаунта. Сначала зарегистрируйся.")
        if len(rows) > 1 and rows[1]["password_hash"]:
            raise StudentAuthError("teacher", "Есть тёзки с паролями. Попроси учителя задать отдельное имя для входа.")
        row = rows[0]
        encoded = row["password_hash"] or ""
        if not encoded:
            raise StudentAuthError("teacher", "У этого имени ещё нет пароля. Попроси учителя задать пароль.")
        if not verify_pin(secret, encoded):
            raise StudentAuthError("bad_password", "Неверный пароль.")
        session = _issue_student_session(conn, str(row["id"]), str(row["display_name"]), hours)
        conn.commit()
    return session


def claim_student(name: str, password: str, hours: int = 12) -> dict[str, Any]:
    clean = clean_student_name(name)
    if clean == "без имени":
        raise StudentAuthError("name", "Напиши имя, как в журнале.")
    raise StudentAuthError(
        "teacher",
        "Пароль для этого имени задаёт учитель. Попроси учителя выдать пароль.",
    )


def _update_student_login(conn: sqlite3.Connection, sid: str, display: str, encoded: str) -> None:
    conn.execute(
        "UPDATE students SET display_name = ?, normalized_name = ?, password_hash = ? WHERE id = ?",
        (display, _normalise_name(display)[1], encoded, sid),
    )
    # Older journal clients use the stored display name.
    for table in ("attempts", "exams", "solution_views"):
        conn.execute(f"UPDATE {table} SET student = ? WHERE student_id = ? AND student != ?", (display, sid, display))


def save_student_account(
    name: str, password: str, *, action: str = "save", student_id: str = "", new_name: str = "",
) -> dict[str, Any]:
    # Older clients submit only a name and a password. They can still update
    # a unique account but must never choose between pupils with the same name.
    if (
        action not in ("save", "create", "reset")
        or not isinstance(student_id, str)
        or not isinstance(new_name, str)
        or (action == "reset") != bool(student_id)
        or (new_name and action != "reset")
    ):
        raise StudentAuthError("action", "Проверьте выбранный аккаунт и обновите список.")
    clean = clean_student_name(name)
    if clean == "без имени" or (new_name and clean_student_name(new_name) == "без имени"):
        raise StudentAuthError("name", "Напиши имя ученика.")
    if len(new_name) > 80:
        raise StudentAuthError("name", "Новое имя должно быть не длиннее 80 символов.")
    secret = clean_student_password(password)
    encoded = hash_pin(secret)
    now = time.time()
    _, normalised = _normalise_name(clean)
    init_store()
    with _LOCK, _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        matches = conn.execute(
            "SELECT id, display_name FROM students WHERE normalized_name = ?", (normalised,)
        ).fetchall()
        if matches and action == "create":
            raise StudentAuthError("taken", "Имя уже занято. Для смены пароля выберите ученика в списке.")
        if action == "reset":
            row = next((r for r in matches if r["id"] == student_id), None)
            if not row:
                raise StudentAuthError("changed", "Аккаунт изменился. Обновите список и выберите ученика снова.")
        else:
            row = matches[0] if matches else None
        if len(matches) > 1 and not new_name:
            raise StudentAuthError("ambiguous", "Есть тёзки. Выберите строку ученика и задайте отдельное имя для входа.")
        if row:
            sid = str(row["id"])
            display, login = _normalise_name(new_name or row["display_name"])
            if new_name and conn.execute(
                "SELECT 1 FROM students WHERE normalized_name = ? AND id != ?", (login, sid)
            ).fetchone():
                raise StudentAuthError("taken", "Это имя уже занято. Укажите другое имя для входа.")
            _update_student_login(conn, sid, display, encoded)
            conn.execute(
                "UPDATE student_sessions SET revoked_at = ? WHERE student_id = ? AND revoked_at IS NULL",
                (now, sid),
            )
            created = False
        else:
            sid = secrets.token_hex(16)
            conn.execute(
                """
                INSERT INTO students (id, display_name, normalized_name, created_at, legacy, password_hash)
                VALUES (?, ?, ?, ?, 0, ?)
                """,
                (sid, clean, normalised, now, encoded),
            )
            created = True
            display = clean
    return {"student": display, "student_id": sid, "created": created, "has_password": True}


def list_student_accounts() -> list[dict[str, Any]]:
    init_store()
    with _LOCK:
        conn = _connect()
        labels = _student_display_labels(conn)
        rows = conn.execute(
            """
            SELECT
                st.id,
                st.display_name AS name,
                st.created_at,
                st.password_hash IS NOT NULL AND st.password_hash != '' AS has_password,
                COUNT(a.id) AS attempts,
                MAX(a.ts) AS last_ts
            FROM students st
            LEFT JOIN attempts a ON a.student_id = st.id
            GROUP BY st.id
            ORDER BY st.display_name COLLATE NOCASE, st.created_at, st.id
            """
        ).fetchall()
    return [
        {
            "student_id": row["id"],
            "name": row["name"],
            "label": labels[row["id"]],
            "duplicate": labels[row["id"]] != row["name"],
            "created_at": row["created_at"],
            "has_password": bool(row["has_password"]),
            "attempts": int(row["attempts"] or 0),
            "last_ts": row["last_ts"],
        }
        for row in rows
    ]


def get_student_session(token: str) -> dict[str, Any] | None:
    if not token:
        return None
    init_store()
    now = time.time()
    with _LOCK:
        conn = _connect()
        row = conn.execute(
            """
            SELECT s.id, s.student_id, s.csrf_hash, s.expires_at, s.revoked_at, st.display_name,
                   EXISTS (SELECT 1 FROM draft_recoveries d WHERE d.student_id=s.student_id) AS recovered
            FROM student_sessions s
            JOIN students st ON st.id = s.student_id
            WHERE s.token_hash = ?
            """,
            (hash_token(token),),
        ).fetchone()
    if not row or row["revoked_at"] is not None or row["expires_at"] < now:
        return None
    return {
        "session_id": row["id"],
        "student_id": row["student_id"],
        "student": row["display_name"],
        "csrf_hash": row["csrf_hash"],
        "drafts_recovered": bool(row["recovered"]),
    }


def revoke_student_session(token: str, *, everywhere: bool = False) -> None:
    init_store()
    with _LOCK:
        conn = _connect()
        if everywhere:
            conn.execute("""
                UPDATE student_sessions SET revoked_at = ? WHERE revoked_at IS NULL AND student_id IN (
                    SELECT student_id FROM student_sessions
                    WHERE token_hash = ? AND revoked_at IS NULL AND expires_at > ?
                )""", (time.time(), hash_token(token), time.time()))
        else:
            conn.execute(
                "UPDATE student_sessions SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
                (time.time(), hash_token(token)),
            )
        conn.commit()


def create_teacher_session(fingerprint: str, hours: int = 12) -> dict[str, Any]:
    token = new_token()
    csrf = new_token()
    session_id = new_token()
    now = time.time()
    init_store()
    with _LOCK:
        conn = _connect()
        conn.execute(
            """
            INSERT INTO teacher_sessions (
                id, token_hash, csrf_hash, credential_fingerprint, created_at, expires_at, revoked_at
            )
            VALUES (?, ?, ?, ?, ?, ?, NULL)
            """,
            (session_id, hash_token(token), hash_token(csrf), fingerprint, now, now + hours * 3600),
        )
        conn.commit()
    return {"token": token, "csrf": csrf, "session_id": session_id}


def get_teacher_session(token: str, fingerprint: str) -> dict[str, Any] | None:
    if not token:
        return None
    init_store()
    now = time.time()
    with _LOCK:
        conn = _connect()
        row = conn.execute(
            """
            SELECT id, csrf_hash, credential_fingerprint, expires_at, revoked_at
            FROM teacher_sessions WHERE token_hash = ?
            """,
            (hash_token(token),),
        ).fetchone()
    if not row or row["revoked_at"] is not None or row["expires_at"] < now:
        return None
    if fingerprint and row["credential_fingerprint"] != fingerprint:
        return None
    return {"session_id": row["id"], "csrf_hash": row["csrf_hash"]}


def revoke_teacher_session(token: str) -> None:
    init_store()
    with _LOCK:
        conn = _connect()
        conn.execute(
            "UPDATE teacher_sessions SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
            (time.time(), hash_token(token)),
        )
        conn.commit()


def revoke_all_teacher_sessions() -> None:
    init_store()
    with _LOCK:
        conn = _connect()
        conn.execute("UPDATE teacher_sessions SET revoked_at = ? WHERE revoked_at IS NULL", (time.time(),))
        conn.commit()


def revoke_all_student_sessions() -> None:
    init_store()
    with _LOCK:
        conn = _connect()
        conn.execute("UPDATE student_sessions SET revoked_at = ? WHERE revoked_at IS NULL", (time.time(),))
        conn.commit()


def revoke_restored_sessions() -> None:
    revoke_all_teacher_sessions()
    revoke_all_student_sessions()


def probe_write() -> bool:
    init_store()
    with _LOCK:
        conn = _connect()
        conn.execute("CREATE TABLE IF NOT EXISTS readiness_probe (k INTEGER PRIMARY KEY, v REAL)")
        conn.execute("INSERT OR REPLACE INTO readiness_probe (k, v) VALUES (1, ?)", (time.time(),))
        conn.commit()
    return True


def _parse_ts(value: object) -> float | None:
    if isinstance(value, (int, float)) and value > 0:
        return float(value)
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%d.%m.%Y %H:%M:%S"):
        try:
            return time.mktime(time.strptime(text[:19], fmt))
        except ValueError:
            continue
    try:
        return float(text)
    except ValueError:
        return None


def _backup_stamp(value: object) -> float:
    stamp = _parse_ts(value)
    if stamp is None or not 0 < stamp < 253402300800:
        raise ValueError("invalid backup timestamp")
    return stamp


class AmbiguousJournalStudent(ValueError):
    """An old journal without IDs cannot safely assign work to a namesake."""


class JournalLoginConflict(ValueError):
    """Keep both password-protected accounts reachable after merging classes."""

    def __init__(self, conflicts: list[dict[str, str]]):
        super().__init__("duplicate student login")
        self.conflicts = conflicts


def _journal_owner(conn: sqlite3.Connection, item: dict, student: str, *, flat: bool = False) -> tuple[str, str]:
    sid = item.get("student_id")
    if sid is None or sid == "":
        _, normalized = _normalise_name(student)
        rows = conn.execute(
            "SELECT id, display_name FROM students WHERE normalized_name = ? LIMIT 2", (normalized,)
        ).fetchall()
        if len(rows) > 1:
            raise AmbiguousJournalStudent()
        if rows:
            return rows[0]["id"], rows[0]["display_name"]
        return _insert_student(conn, student, normalized), student
    if not isinstance(sid, str) or not sid.strip() or sid.strip() != sid or len(sid) > 128:
        raise ValueError("invalid student id")
    row = conn.execute("SELECT display_name FROM students WHERE id = ?", (sid,)).fetchone()
    if row:
        # Re-importing an old file must not undo the teacher's local rename.
        return sid, row["display_name"]
    if not flat:
        raise ValueError("unknown backup student")
    created = _backup_stamp(item.get("student_created_at") or time.time())
    conn.execute(
        "INSERT INTO students (id, display_name, normalized_name, created_at) VALUES (?, ?, ?, ?)",
        (sid, student, _normalise_name(student)[1], created),
    )
    return sid, student


def _restore_exams(conn: sqlite3.Connection, exams: list) -> tuple[dict[tuple[str, int], int], int]:
    # Source row IDs can already belong to a different exam on this machine.
    links: dict[tuple[str, int], int] = {}
    added = 0
    for item in exams:
        if not isinstance(item, dict):
            raise ValueError("invalid exam")
        student = clean_student_name(item.get("student") or "")
        if student == "без имени":
            raise ValueError("missing exam owner")
        sid, student = _journal_owner(conn, item, student)
        stamp = _backup_stamp(item.get("ts"))
        topic = str(item.get("topic") or "")[:80]
        seed = str(item.get("exam_seed") or item.get("seed") or "")
        match = conn.execute(
            """SELECT id FROM exams WHERE student_id = ? AND ts = ? AND topic = ?
               AND COALESCE(exam_seed, '') = ? LIMIT 1""", (sid, stamp, topic, seed),
        ).fetchone()
        if match:
            target_id = match["id"]
        else:
            ids = item.get("problem_ids") or []
            skipped_ids = item.get("skipped_ids") or []
            result = conn.execute(
                """
                INSERT INTO exams (
                    ts, student, topic, status, solved, total, skipped, problem_ids, updated,
                    student_id, exam_seed, skipped_ids, finished_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    stamp, student, topic,
                    "left" if item.get("status") == "live" else str(item.get("status") or "left")[:20],
                    int(item.get("solved") or 0), int(item.get("total") or 0), int(item.get("skipped") or 0),
                    ids if isinstance(ids, str) else json.dumps(ids, ensure_ascii=False),
                    _backup_stamp(item.get("updated") or stamp), sid, seed,
                    skipped_ids if isinstance(skipped_ids, str) else json.dumps(skipped_ids, ensure_ascii=False),
                    item.get("finished_at"),
                ),
            )
            target_id = result.lastrowid
            added += 1
        if item.get("id") is not None:
            links[sid, int(item["id"])] = int(target_id)
    return links, added


def restore_backup_json(payload: dict[str, Any]) -> dict[str, Any]:
    global _DISCUSSIONS
    if not isinstance(payload, dict) or payload.get("format") != "informatics-checker-backup":
        raise ValueError("bad backup")
    version = int(payload.get("version") or 0)
    if version > CURRENT_SCHEMA_VERSION:
        raise ValueError("backup newer than schema")
    attempts = payload.get("attempts", [])
    solution_views = payload.get("solution_views", [])
    exams = payload.get("exams", [])
    students = payload.get("students", [])
    files = payload.get("control_files", [])
    if (
        not isinstance(attempts, list)
        or not isinstance(solution_views, list)
        or not isinstance(exams, list)
        or not isinstance(students, list)
        or not isinstance(files, list)
        or not any(name in payload for name in ("students", "attempts", "exams", "solution_views"))
    ):
        raise ValueError("bad backup")
    file_refs = _paper_files(attempts)
    verified = []
    for entry in files:
        if not isinstance(entry, dict):
            raise JournalFileError("invalid control file")
        name, version, text = entry.get("name"), entry.get("version"), entry.get("text")
        if (not isinstance(name, str) or not isinstance(version, str) or (name, version) not in file_refs
                or not isinstance(text, str) or not text.isascii()):
            raise JournalFileError("invalid control file")
        data = text.encode("ascii")
        _check_file_data(data, version)
        file_refs.remove((name, version))
        verified.append((name, version, data))
    if file_refs:
        raise JournalFileError("incomplete set of control files")
    init_store()
    inserted = 0
    enriched = 0
    skipped = 0
    candidates: dict[tuple, dict[str, deque]] = {}
    remaining_views: dict[tuple, int] = {}
    with _LOCK, _connect() as conn:
        conflicts = []
        student_ids = set()
        for item in students:
            if not isinstance(item, dict):
                raise ValueError("invalid backup student")
            sid = str(item.get("id") or "")
            display = clean_student_name(item.get("display_name") or item.get("name") or "")
            if not sid or sid in student_ids or display == "без имени":
                raise ValueError("missing backup student")
            student_ids.add(sid)
            _, normalised = _normalise_name(display)
            created = _backup_stamp(item.get("created_at") or item.get("created") or time.time())
            legacy = int(item.get("legacy") or 0)
            password_hash = item.get("password_hash")
            if password_hash is not None:
                password_hash = str(password_hash).strip() or None
            local = conn.execute("SELECT password_hash FROM students WHERE id = ?", (sid,)).fetchone()
            if local and (local["password_hash"] or not password_hash):
                continue
            if password_hash and conn.execute(
                """SELECT 1 FROM students WHERE normalized_name = ? AND id != ?
                   AND COALESCE(password_hash, '') != '' LIMIT 1""", (normalised, sid),
            ).fetchone():
                conflicts.append({"id": sid, "name": display})
                continue
            if local:
                # A previous CSV/JSON upload may have created this passwordless identity.
                _update_student_login(conn, sid, display, password_hash)
            else:
                conn.execute(
                    """INSERT INTO students (id, display_name, normalized_name, created_at, legacy, password_hash)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (sid, display, normalised, created, 1 if legacy else 0, password_hash),
                )
        if conflicts:
            raise JournalLoginConflict(conflicts)
        conn.executemany(
            """INSERT INTO control_files (name, version, data) VALUES (?, ?, ?)
               ON CONFLICT(name, version) DO UPDATE SET data = excluded.data
               WHERE control_files.data != excluded.data""", verified,
        )
        exam_links, exams_added = _restore_exams(conn, exams)
        for item in attempts:
            if not isinstance(item, dict):
                raise ValueError("invalid backup attempt")
            student = clean_student_name(item.get("student") or "")
            problem_id = str(item.get("problem_id") or "").strip()[:80]
            status = str(item.get("status") or "").strip()[:20]
            if student == "без имени" or not problem_id or status not in {"ok", "fail", "syntax"}:
                raise ValueError("incomplete backup attempt")
            stamp = _backup_stamp(item.get("ts"))
            passed = int(item.get("passed") or 0)
            total = int(item.get("total") or 0)
            sid, student = _journal_owner(conn, item, student)
            code = str(item.get("code") or "")
            explanation = _dump_explanation(item.get("explanation_json") or item.get("explanation"))
            exam_id = exam_links.get((sid, int(item["exam_id"]))) if item.get("exam_id") is not None else None
            # A flat export has no code, exam links or explanations. Fill those
            # slots once when its full backup arrives. Prefer exact code matches
            # and never replace a program already present on this computer.
            # Only rows present before this import are eligible, and each can
            # be used once. An empty program can itself be a real submission.
            key = (sid, problem_id, status, stamp, passed, total)
            if key not in candidates:
                candidates[key] = {}
                for row in conn.execute(
                    """SELECT id, code, exam_id, explanation_json IS NULL AS unexplained
                       FROM attempts WHERE student_id = ? AND problem_id = ? AND status = ? AND ts = ?
                       AND passed = ? AND total = ? ORDER BY id""", key,
                ):
                    candidates[key].setdefault(row["code"], deque()).append(row)
            matches = candidates[key].get(code) or candidates[key].get("")
            if matches:
                existing = matches.popleft()
                if ((not existing["code"] and code) or (existing["unexplained"] and explanation)
                        or (existing["exam_id"] is None and exam_id is not None)):
                    conn.execute(
                        """UPDATE attempts SET code = CASE WHEN code = '' THEN ? ELSE code END,
                           explanation_json = COALESCE(explanation_json, ?), exam_id = COALESCE(exam_id, ?)
                           WHERE id = ?""",
                        (code, explanation, exam_id, existing["id"]),
                    )
                    enriched += 1
                else:
                    skipped += 1
                continue
            row = conn.execute(
                "SELECT COALESCE(MAX(attempt_no), 0) AS n FROM attempts WHERE student_id = ? AND problem_id = ?",
                (sid, problem_id),
            ).fetchone()
            attempt_no = int(row["n"] if row else 0) + 1
            conn.execute(
                """
                INSERT INTO attempts (
                    ts, student, problem_id, status, passed, total, message, code,
                    student_id, attempt_no, explanation_json, exam_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    stamp,
                    student,
                    problem_id,
                    status,
                    passed,
                    total,
                    str(item.get("message") or status)[:400],
                    code,
                    sid,
                    attempt_no,
                    explanation,
                    exam_id,
                ),
            )
            inserted += 1
        for item in solution_views:
            if not isinstance(item, dict):
                raise ValueError("invalid backup view")
            student = clean_student_name(item.get("student") or "")
            problem_id = str(item.get("problem_id") or "").strip()[:80]
            if student == "без имени" or not problem_id:
                raise ValueError("incomplete backup view")
            stamp = _backup_stamp(item.get("ts"))
            sid, student = _journal_owner(conn, item, student)
            view_key = (sid, problem_id, stamp)
            if view_key not in remaining_views:
                remaining_views[view_key] = conn.execute(
                    "SELECT COUNT(*) FROM solution_views WHERE student_id = ? AND problem_id = ? AND ts = ?",
                    view_key,
                ).fetchone()[0]
            if remaining_views[view_key]:
                remaining_views[view_key] -= 1
                skipped += 1
                continue
            conn.execute(
                """
                INSERT INTO solution_views
                    (ts, student, problem_id, student_id, student_session_id)
                VALUES (?, ?, ?, ?, NULL)
                """,
                (stamp, student, problem_id, sid),
            )
            inserted += 1
        # No session may outlive a successful restore. A failed one changes nothing.
        _DISCUSSIONS = DiscussionIndex()
        now = time.time()
        conn.execute("UPDATE teacher_sessions SET revoked_at = ? WHERE revoked_at IS NULL", (now,))
        conn.execute("UPDATE student_sessions SET revoked_at = ? WHERE revoked_at IS NULL", (now,))
    return {"inserted": inserted, "enriched": enriched, "skipped": skipped,
            "exams_added": exams_added, "restored": True}


def import_journal(text: str, kind: str = "csv") -> dict[str, Any]:
    raw = text or ""
    if len(raw) > 8_000_000:
        return {"inserted": 0, "skipped": 0, "detail": "file too large"}
    rows: list[dict[str, Any]] = []
    mode = (kind or "csv").lower()
    if mode == "json":
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return {"inserted": 0, "skipped": 0, "detail": "bad json"}
        if isinstance(payload, dict) and payload.get("format") == "informatics-checker-backup":
            return restore_backup_json(payload)
        if isinstance(payload, dict) and isinstance(payload.get("students"), list) and "attempts" not in payload:
            return {"inserted": 0, "skipped": 0, "detail": "need attempt list"}
        items = payload if isinstance(payload, list) else payload.get("attempts") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            return {"inserted": 0, "skipped": 0, "detail": "need attempt list"}
        for item in items:
            if isinstance(item, dict):
                rows.append(item)
    else:
        sample = raw.lstrip("\ufeff")
        reader = csv.DictReader(io.StringIO(sample), delimiter=";")
        headings = set(reader.fieldnames or ())
        if not ({"student", "problem_id", "status"} <= headings or {"ученик", "задача", "статус"} <= headings):
            return {"inserted": 0, "skipped": 0, "detail": "empty csv"}
        for item in reader:
            rows.append(item)

    inserted = 0
    skipped = 0
    init_store()
    remaining: dict[tuple, int] = {}
    # Our flat exports are newest first. Restore chronological order, also
    # preserving submission order when two timestamps are identical.
    if rows and "student_created_at" in rows[0]:
        rows.reverse()
    with _LOCK, _connect() as conn:
        for item in rows:
            student = clean_student_name(item.get("student") or item.get("ученик") or "")
            problem_id = str(item.get("problem_id") or item.get("задача") or "").strip()[:80]
            status = str(item.get("status") or item.get("статус") or "").strip()[:20]
            if student == "без имени" or not problem_id or status not in {"ok", "fail", "syntax"}:
                skipped += 1
                continue
            try:
                passed = int(item.get("passed") if item.get("passed") is not None else item.get("пройдено") or 0)
                total = int(item.get("total") if item.get("total") is not None else item.get("всего") or 0)
            except (TypeError, ValueError):
                skipped += 1
                continue
            message = str(item.get("message") or item.get("сообщение") or status)[:400]
            code = str(item.get("code") or "")
            stamp = _parse_ts(item.get("ts") or item.get("время"))
            if stamp is None or not 0 < stamp < 253402300800:
                skipped += 1
                continue
            sid, student = _journal_owner(conn, item, student, flat=True)
            # Old CSV files have only the local wall clock, rounded to seconds.
            # New CSV and JSON files retain the exact timestamp and owner.
            rounded = mode == "csv" and not item.get("ts")
            fields = (sid, problem_id, status, passed, total, stamp)
            key = (*fields, rounded)
            if key not in remaining:
                where = "ts >= ? AND ts < ?" if rounded else "ts = ?"
                remaining[key] = conn.execute(
                    f"""SELECT COUNT(*) FROM attempts WHERE student_id = ? AND problem_id = ?
                        AND status = ? AND passed = ? AND total = ? AND {where}""",
                    (*fields, stamp + 1) if rounded else fields,
                ).fetchone()[0]
            if remaining[key]:
                remaining[key] -= 1
                skipped += 1
                continue
            _insert_attempt(
                conn, student, problem_id, status, passed, total, message, code, ts=stamp, student_id=sid,
                explanation=item.get("explanation_json") or item.get("explanation"),
            )
            inserted += 1
    return {"inserted": inserted, "skipped": skipped}


def active_assessment(student_id: str) -> str:
    """Check both modes without loading a pupil's drafts or recomputing progress."""
    init_store()
    with _LOCK:
        row = _connect().execute(
            """SELECT CASE
                WHEN EXISTS (SELECT 1 FROM control_sittings WHERE student_id = ? AND finished_at IS NULL)
                    THEN 'control'
                WHEN EXISTS (SELECT 1 FROM exams WHERE student_id = ? AND status = 'live')
                    THEN 'exam'
                ELSE '' END""",
            (student_id, student_id),
        ).fetchone()
    return row[0]


def control_editor_open(student_id: str, token: str) -> bool:
    """Authorize a run or debugger step without loading the student's drafts."""
    init_store()
    with _LOCK:
        return _connect().execute(
            """SELECT 1 FROM control_sittings
               WHERE student_id = ? AND token = ? AND finished_at IS NULL AND deadline > ?""",
            (student_id, token, time.time()),
        ).fetchone() is not None


def control_bank_row(student_id: str, token: str) -> dict | None:
    """Fetch the definition for autosave/validation without loading large drafts."""
    init_store()
    with _LOCK:
        row = _connect().execute(
            "SELECT bank_json FROM control_variants WHERE student_id = ? AND token = ?",
            (student_id, token),
        ).fetchone()
    return dict(row) if row else None


def control_file_copy(name: str, version: str) -> bytes | None:
    init_store()
    with _LOCK:
        row = _connect().execute(
            "SELECT data FROM control_files WHERE name = ? AND version = ?", (name, version),
        ).fetchone()
    return row[0] if row else None


def get_control_sitting(student_id: str) -> dict[str, Any] | None:
    init_store()
    with _LOCK:
        conn = _connect()
        row = conn.execute(
            """
            SELECT s.*, v.bank_json FROM control_sittings s
            LEFT JOIN control_variants v USING(student_id, token) WHERE s.student_id = ?
            """,
            (student_id,),
        ).fetchone()
    if not row:
        return None
    return dict(row)


def student_display_name(student_id: str) -> str:
    if not student_id:
        return ""
    init_store()
    with _LOCK:
        conn = _connect()
        row = conn.execute("SELECT display_name FROM students WHERE id = ?", (student_id,)).fetchone()
    return str(row["display_name"]) if row else ""


def list_expired_control_sittings(grace_seconds: float) -> list[dict[str, Any]]:
    """Unfinished papers whose deadline and grace period have both passed."""
    init_store()
    cutoff = time.time() - float(grace_seconds)
    with _LOCK:
        conn = _connect()
        rows = conn.execute(
            """
            SELECT s.*, v.bank_json FROM control_sittings s
            LEFT JOIN control_variants v USING(student_id, token)
            WHERE finished_at IS NULL AND deadline < ?
            """,
            (cutoff,),
        ).fetchall()
    return [dict(row) for row in rows]


def save_control_sitting(
    student_id: str, token: str, started: float, deadline: float, client_key: str = "",
    *, previous_token: str | None = None, bank: dict, files: dict,
) -> bool:
    """Replace only the finished paper that was current when restart was requested."""
    init_store()
    snapshot = json.dumps(bank, ensure_ascii=False, separators=(",", ":"))
    with _LOCK, _connect() as conn:
        cursor = conn.execute(
            """
            INSERT INTO control_sittings (
                student_id, token, started, deadline, finished_at, result_json, progress_json, client_key
            )
            VALUES (?, ?, ?, ?, NULL, NULL, NULL, ?)
            ON CONFLICT(student_id) DO UPDATE SET
                token = excluded.token,
                started = excluded.started,
                deadline = excluded.deadline,
                finished_at = NULL,
                result_json = NULL,
                progress_json = NULL,
                client_key = excluded.client_key
            WHERE control_sittings.finished_at IS NOT NULL AND control_sittings.token = ?
            """,
            (student_id, token, float(started), float(deadline), client_key, previous_token),
        )
        if not cursor.rowcount:
            return False
        conn.execute(
            """INSERT INTO control_variants (student_id, token, bank_json) VALUES (?, ?, ?)
               ON CONFLICT(student_id) DO UPDATE SET token = excluded.token, bank_json = excluded.bank_json""",
            (student_id, token, snapshot),
        )
        for (name, version), data in files.items():
            conn.execute(
                "INSERT OR IGNORE INTO control_files (name, version, data) VALUES (?, ?, ?)",
                (name, version, data),
            )
        return True


def save_control_progress(
    student_id: str, token: str, progress: dict[str, Any], bank: dict | None = None,
) -> tuple[str, dict | None]:
    """Only save current, unexpired drafts. A delayed request may not erase newer edits."""
    from checker.control import clean_progress, merge_progress, progress_is_stale

    init_store()
    with _LOCK, _connect() as conn:
        row = conn.execute(
            "SELECT finished_at, deadline, progress_json FROM control_sittings WHERE student_id = ? AND token = ?",
            (student_id, token),
        ).fetchone()
        if not row:
            return "missing", None
        if row["finished_at"] is not None:
            return "finished", None
        now = time.time()
        if row["deadline"] < now:
            return "expired", None
        raw = row["progress_json"]
        try:
            previous = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            return "unreadable", None
        if not isinstance(previous, dict):
            return "unreadable", None
        if "editedAt" in progress:
            progress = merge_progress(clean_progress(previous, bank), progress)
        elif progress_is_stale(previous, progress):
            return "stale", None
        cursor = conn.execute(
            """
            UPDATE control_sittings
            SET progress_json = ?
            WHERE student_id = ? AND token = ? AND finished_at IS NULL AND deadline >= ?
              AND progress_json IS ?
            """,
            (json.dumps(progress, ensure_ascii=False), student_id, token, now, raw),
        )
        return ("saved", progress) if cursor.rowcount else ("stale", None)


def finish_control_sitting(
    student_id: str, token: str, result: dict[str, Any], *,
    name: str, session_id: str | None, review: str, progress: dict[str, Any],
    expected_progress_json: str | None,
) -> dict[str, Any] | None:
    """Commit once, or return the already graded sitting with its matching draft."""
    from checker.control import ControlDraftChanged, ControlError

    init_store()
    payload = json.dumps(result, ensure_ascii=False)
    with _LOCK, _connect() as conn:
        stamp = time.time()
        cursor = conn.execute(
            """
            UPDATE control_sittings
            SET finished_at = ?, result_json = ?, progress_json = ?
            WHERE student_id = ? AND token = ? AND finished_at IS NULL
              AND progress_json IS ?
            """,
            (stamp, payload, json.dumps(progress, ensure_ascii=False), student_id, token, expected_progress_json),
        )
        if cursor.rowcount:
            _insert_attempt(
                conn, name, "control", "ok" if result["passed"] else "fail",
                result["score"], result["total"],
                f"{'Сдал' if result['passed'] else 'Не сдал'}: {result['score']} из {result['total']}, {result['percent']}%",
                review, ts=stamp, student_id=student_id, student_session_id=session_id,
            )
            return None
        row = conn.execute(
            "SELECT finished_at, result_json, progress_json FROM control_sittings WHERE student_id = ? AND token = ?",
            (student_id, token),
        ).fetchone()
        if row and row["result_json"]:
            return dict(row)
        if row and row["finished_at"] is None:
            raise ControlDraftChanged("Есть более свежий черновик. Обнови страницу и проверь ответы перед сдачей.")
        raise ControlError("Эта контрольная уже другая. Обнови страницу.")


def ensure_tutor_requests() -> None:
    init_store()
    with _LOCK:
        conn = _connect()
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tutor_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student TEXT NOT NULL,
                student_id TEXT NOT NULL,
                problem_id TEXT NOT NULL,
                action TEXT NOT NULL,
                state TEXT NOT NULL,
                reply TEXT NOT NULL DEFAULT '',
                source TEXT NOT NULL DEFAULT 'ans',
                hint_level INTEGER NOT NULL DEFAULT 1,
                failed_attempts INTEGER NOT NULL DEFAULT 0,
                sees_json TEXT NOT NULL DEFAULT '[]',
                fallback_reply TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def create_tutor_request(
    *,
    student: str,
    student_id: str,
    problem_id: str,
    action: str,
    hint_level: int,
    failed_attempts: int,
    sees: list,
    fallback_reply: str,
) -> int:
    """Insert a fresh pending tutor request. Never reuses an earlier row."""
    ensure_tutor_requests()
    now = _tutor_now()
    with _LOCK:
        conn = _connect()
        cursor = conn.execute(
            """
            INSERT INTO tutor_requests (
                student, student_id, problem_id, action, state, reply, source,
                hint_level, failed_attempts, sees_json, fallback_reply, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'pending', '', 'ans', ?, ?, ?, ?, ?, ?)
            """,
            (
                student,
                student_id,
                problem_id,
                action,
                int(hint_level or 1),
                int(failed_attempts or 0),
                json.dumps(list(sees or []), ensure_ascii=False),
                fallback_reply or "",
                now,
                now,
            ),
        )
        conn.commit()
        return int(cursor.lastrowid)


def get_tutor_request(request_id: int, student_id: str) -> dict[str, Any] | None:
    ensure_tutor_requests()
    with _LOCK:
        conn = _connect()
        row = conn.execute(
            "SELECT * FROM tutor_requests WHERE id = ? AND student_id = ?",
            (int(request_id), str(student_id or "")),
        ).fetchone()
    return _tutor_row(row)


def get_tutor_request_by_id(request_id: int) -> dict[str, Any] | None:
    ensure_tutor_requests()
    with _LOCK:
        conn = _connect()
        row = conn.execute(
            "SELECT * FROM tutor_requests WHERE id = ?",
            (int(request_id),),
        ).fetchone()
    return _tutor_row(row)


def complete_tutor_request(request_id: int, reply: str, source: str) -> bool:
    ensure_tutor_requests()
    now = _tutor_now()
    with _LOCK, _connect() as conn:
        cursor = conn.execute(
            """
            UPDATE tutor_requests
            SET state = 'done', reply = ?, source = ?, updated_at = ?
            WHERE id = ? AND state = 'pending'
            """,
            (reply or "", source or "ans", now, int(request_id)),
        )
        conn.execute("DELETE FROM mentor_retries WHERE kind='tutor' AND item_id=?", (request_id,))
        return cursor.rowcount > 0


def fallback_tutor_request(request_id: int) -> dict[str, Any] | None:
    """Finish a pending request with the stored local reply."""
    row = get_tutor_request_by_id(request_id)
    if not row:
        return None
    if row["state"] == "pending":
        complete_tutor_request(request_id, row.get("fallback_reply") or "", "local")
        row = get_tutor_request_by_id(request_id)
    return row


def _tutor_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _tutor_row(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    data = dict(row)
    try:
        data["sees"] = json.loads(data.get("sees_json") or "[]")
    except json.JSONDecodeError:
        data["sees"] = []
    if not isinstance(data["sees"], list):
        data["sees"] = []
    return data
