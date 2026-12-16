from __future__ import annotations

import csv
import hashlib
import io
import json
import random
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from checker.auth import hash_token, new_token
from checker.config import get_config, reset_config
from checker.migrations import (
    CURRENT_SCHEMA_VERSION,
    _normalise_name,
    migrate,
)
from checker.problems import all_problems
from checker.runner import set_runner

_LOCK = threading.Lock()
_READY_FOR = ""
_CONN: sqlite3.Connection | None = None
_CONN_PATH = ""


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
    global _READY_FOR
    with _LOCK:
        marker = str(db_path())
        if _READY_FOR == marker:
            return
        conn = _connect()
        migrate(conn)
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


def _student_for_login(conn: sqlite3.Connection, name: str) -> str:
    """A name alone always starts a new identity.

    An existing history is opened from a new browser only with the personal
    code. The browser that is already signed in keeps its cookie, and the
    teacher can read the code from the cabinet if the pupil lost it.
    """
    display, _normalised = _normalise_name(name)
    return _insert_student(conn, display, _normalised)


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
) -> int:
    init_store()
    stamp = float(ts) if ts else time.time()
    name = clean_student_name(student)
    with _LOCK:
        conn = _connect()
        sid = student_id or _get_or_create_student(conn, name)
        exam_id = None
        if sid:
            exam = conn.execute(
                "SELECT id FROM exams WHERE student_id = ? AND status = 'live' ORDER BY updated DESC LIMIT 1",
                (sid,),
            ).fetchone()
            if exam:
                exam_id = int(exam["id"])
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
        conn.commit()
        return int(cursor.lastrowid)


def _attempt_exists(conn: sqlite3.Connection, student: str, problem_id: str, status: str, ts: float) -> bool:
    row = conn.execute(
        """
        SELECT id FROM attempts
        WHERE student = ? AND problem_id = ? AND status = ? AND abs(ts - ?) < 1.5
        LIMIT 1
        """,
        (student, problem_id, status, ts),
    ).fetchone()
    return row is not None


def _solution_view_exists(conn: sqlite3.Connection, student: str, problem_id: str, ts: float) -> bool:
    row = conn.execute(
        """
        SELECT id FROM solution_views
        WHERE student = ? AND problem_id = ? AND abs(ts - ?) < 1.5
        LIMIT 1
        """,
        (student, problem_id, ts),
    ).fetchone()
    return row is not None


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
        where.append("problem_id = ?")
        args.append(problem_id)
    fields = "id, ts, student, problem_id, status, passed, total, message, student_id, explanation_json"
    if include_code:
        fields += ", code"
    sql = f"SELECT {fields} FROM attempts"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY ts DESC LIMIT ?"
    args.append(max(1, min(limit, 500)))
    with _LOCK:
        conn = _connect()
        rows = conn.execute(sql, args).fetchall()
    return [_attempt_payload(row) for row in rows]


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
                ORDER BY ts DESC LIMIT 1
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
                ORDER BY ts DESC LIMIT 1
                """,
                (student, problem_id),
            ).fetchone()
    return _attempt_payload(row) if row else None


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
        cell = problems.setdefault(row["problem_id"], {"attempts": 0, "fails": 0, "solved": False})
        cell["attempts"] += 1
        if row["status"] == "ok":
            cell["solved"] = True
        else:
            cell["fails"] += 1
    solved = sorted(pid for pid, cell in problems.items() if cell["solved"])
    views = {str(row["problem_id"]): int(row["n"]) for row in view_rows}
    return {"student": name, "solved": solved, "attempts": len(rows), "problems": problems, "solution_views": views}


def problem_attempt_count(student: str, problem_id: str, student_id: str | None = None) -> int:
    name = clean_student_name(student)
    if (name == "без имени" and student_id is None) or not problem_id:
        return 0
    init_store()
    with _LOCK:
        conn = _connect()
        if student_id is not None:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM attempts WHERE student_id = ? AND problem_id = ?",
                (student_id, problem_id),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM attempts WHERE student = ? AND problem_id = ?",
                (name, problem_id),
            ).fetchone()
    return int(row["n"] if row else 0)


def failed_attempt_count(student: str, problem_id: str, student_id: str | None = None) -> int:
    """Count unsuccessful checks for one student/task, excluding successes."""
    name = clean_student_name(student)
    if (name == "без имени" and student_id is None) or not problem_id:
        return 0
    init_store()
    with _LOCK:
        conn = _connect()
        if student_id is not None:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM attempts WHERE student_id = ? AND problem_id = ? AND status != 'ok'",
                (student_id, problem_id),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM attempts WHERE student = ? AND problem_id = ? AND status != 'ok'",
                (name, problem_id),
            ).fetchone()
    return int(row["n"] if row else 0)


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
    name = clean_student_name(student)
    if (name == "без имени" and student_id is None) or not problem_id:
        return 0
    init_store()
    with _LOCK:
        conn = _connect()
        if student_id is not None:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM solution_views WHERE student_id = ? AND problem_id = ?",
                (student_id, problem_id),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM solution_views WHERE student = ? AND problem_id = ?",
                (name, problem_id),
            ).fetchone()
    return int(row["n"] if row else 0)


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
    fields = "id, ts, student, problem_id, status, passed, total, message"
    if include_code:
        fields += ", code"
    sql = f"SELECT {fields} FROM attempts ORDER BY ts DESC"
    args: list[object] = []
    if limit is not None:
        sql += " LIMIT ?"
        args.append(max(1, min(limit, 200_000)))
    with _LOCK:
        conn = _connect()
        rows = conn.execute(sql, args).fetchall()
    return [dict(row) for row in rows]


def export_csv(limit: int | None = 4000) -> str:
    rows = export_attempts(limit, include_code=False)
    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.writer(buf, delimiter=";", lineterminator="\n")
    writer.writerow(["время", "ученик", "задача", "статус", "пройдено", "всего", "сообщение"])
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
            ]
        )
    return buf.getvalue()


def export_backup_json() -> dict[str, Any]:
    init_store()
    with _LOCK:
        conn = _connect()
        attempts = [dict(row) for row in conn.execute("SELECT * FROM attempts ORDER BY id").fetchall()]
        solution_views = [dict(row) for row in conn.execute("SELECT * FROM solution_views ORDER BY id").fetchall()]
        exams = [dict(row) for row in conn.execute("SELECT * FROM exams ORDER BY id").fetchall()]
        students = [dict(row) for row in conn.execute(
            "SELECT id, display_name, normalized_name, created_at, legacy, recovery_code FROM students ORDER BY created_at"
        ).fetchall()]
    return {
        "format": "informatics-checker-backup",
        "version": CURRENT_SCHEMA_VERSION,
        "attempts": attempts,
        "solution_views": solution_views,
        "exams": exams,
        "students": students,
    }


def summarize() -> dict[str, Any]:
    init_store()
    with _LOCK:
        conn = _connect()
        rows = conn.execute(
            """
            SELECT id, ts, student, problem_id, status, passed, total, message, student_id
            FROM attempts
            ORDER BY ts ASC
            """
        ).fetchall()
        labels = _student_display_labels(conn)
        codes = {
            str(item["id"]): _format_code(str(item["recovery_code"] or ""))
            for item in conn.execute("SELECT id, recovery_code FROM students")
        }
        total_attempts = len(rows)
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
                "recovery_code": codes.get(sid, ""),
                "attempts": 0,
                "solved": 0,
                "last_ts": 0.0,
                "problems": {},
            },
        )
        bucket["attempts"] += 1
        bucket["last_ts"] = row["ts"]
        cell = bucket["problems"].setdefault(
            row["problem_id"],
            {
                "problem_id": row["problem_id"],
                "attempts": 0,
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
        cell["attempts"] += 1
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
    catalog = all_problems()
    by_problem = {item.id: item for item in catalog}
    topic_stats: dict[str, dict[str, Any]] = {}
    for item in catalog:
        topic_stats[item.topic] = {
            "topic": item.topic,
            "tasks": 0,
            "attempted": 0,
            "solved": 0,
            "attempts": 0,
        }
    for bucket in roster:
        for problem_id, cell in bucket["problems"].items():
            problem = by_problem.get(problem_id)
            if not problem:
                continue
            stat = topic_stats.setdefault(problem.topic, {
                "topic": problem.topic, "tasks": 0, "attempted": 0, "solved": 0, "attempts": 0,
            })
            stat["attempted"] += 1
            stat["attempts"] += int(cell.get("attempts") or 0)
            if cell.get("best_status") == "ok":
                stat["solved"] += 1
    for stat in topic_stats.values():
        stat["tasks"] = sum(1 for item in catalog if item.topic == stat["topic"])
        stat["unsolved"] = stat["attempted"] - stat["solved"]
        stat["success_rate"] = round(stat["solved"] / stat["attempted"] * 100) if stat["attempted"] else 0
    hard_tasks: list[dict[str, Any]] = []
    for problem_id, problem in by_problem.items():
        attempts = 0
        fails = 0
        solved = 0
        stuck_students = 0
        for bucket in roster:
            cell = bucket["problems"].get(problem_id)
            if not cell:
                continue
            attempts += int(cell.get("attempts") or 0)
            if cell.get("best_status") == "ok":
                solved += 1
            else:
                fails += int(cell.get("attempts") or 0)
                stuck_students += 1
        if attempts:
            hard_tasks.append({
                "problem_id": problem_id,
                "title": problem.title,
                "topic": problem.topic,
                "level": problem.level,
                "attempts": attempts,
                "fails": fails,
                "solved": solved,
                "stuck_students": stuck_students,
                "success_rate": round(solved / max(1, solved + fails) * 100),
            })
    hard_tasks.sort(key=lambda item: (-item["fails"], item["success_rate"], -item["attempts"]))
    now = time.time()
    inactive = [
        {"name": item["name"], "student_id": item.get("id") or "", "last_ts": item["last_ts"]}
        for item in roster
        if not item["last_ts"] or now - item["last_ts"] > 45 * 60
    ]
    return {
        "students": roster,
        "total_attempts": total_attempts,
        "total_students": len(roster),
        "stuck": stuck[:40],
        "topics": sorted(topic_stats.values(), key=lambda item: (-item["attempts"], item["topic"])),
        "weak_topics": sorted(
            (item for item in topic_stats.values() if item.get("unsolved")),
            key=lambda item: (-item["unsolved"], item["success_rate"], item["topic"]),
        )[:12],
        "hard_tasks": hard_tasks[:40],
        "inactive": inactive[:40],
        "exams": exam_board(),
        "solution_views": list_solution_views(200),
        "controls": control_report(),
    }


def student_trend(student_id: str) -> dict[str, Any]:
    """One student's progress over time and the topics or tasks that fail most."""
    student_id = (student_id or "").strip()
    if not student_id:
        return {"ok": False}
    init_store()
    catalog = {item.id: item for item in all_problems()}
    with _LOCK:
        conn = _connect()
        student = conn.execute(
            "SELECT id, display_name FROM students WHERE id = ?",
            (student_id,),
        ).fetchone()
        if student is None:
            return {"ok": False}
        rows = conn.execute(
            """
            SELECT ts, problem_id, status
            FROM attempts
            WHERE student_id = ?
            ORDER BY ts ASC
            """,
            (student_id,),
        ).fetchall()
    solved: set[str] = set()
    days: dict[str, dict[str, Any]] = {}
    topic_fails: dict[str, int] = {}
    task_fails: dict[str, int] = {}
    for row in rows:
        day = time.strftime("%Y-%m-%d", time.localtime(row["ts"]))
        bucket = days.setdefault(day, {"date": day, "attempts": 0, "passed": 0, "solved": 0})
        bucket["attempts"] += 1
        problem_id = str(row["problem_id"] or "")
        if row["status"] == "ok":
            bucket["passed"] += 1
            solved.add(problem_id)
        else:
            problem = catalog.get(problem_id)
            topic = problem.topic if problem else "Другое"
            topic_fails[topic] = topic_fails.get(topic, 0) + 1
            task_fails[problem_id] = task_fails.get(problem_id, 0) + 1
        bucket["solved"] = len(solved)
    topics = [
        {"topic": topic, "fails": fails}
        for topic, fails in sorted(topic_fails.items(), key=lambda item: (-item[1], item[0]))
    ][:8]
    tasks = []
    for problem_id, fails in sorted(task_fails.items(), key=lambda item: (-item[1], item[0]))[:8]:
        problem = catalog.get(problem_id)
        tasks.append({
            "problem_id": problem_id,
            "title": problem.title if problem else problem_id,
            "topic": problem.topic if problem else "",
            "fails": fails,
        })
    return {
        "ok": True,
        "student_id": student_id,
        "name": student["display_name"],
        "attempts": len(rows),
        "solved": len(solved),
        "days": list(days.values()),
        "topics": topics,
        "tasks": tasks,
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


def latest_control_records() -> list[dict[str, Any]]:
    """Newest finished paper for each student name, including the stored review."""
    init_store()
    with _LOCK:
        conn = _connect()
        rows = conn.execute(
            """
            SELECT id, ts, student, status, passed, total, message, code
            FROM attempts
            WHERE problem_id = 'control'
            ORDER BY ts DESC
            """
        ).fetchall()
    latest: dict[str, dict[str, Any]] = {}
    counts: dict[str, int] = {}
    order: list[str] = []
    for row in rows:
        name = str(row["student"])
        counts[name] = counts.get(name, 0) + 1
        if name in latest:
            continue
        latest[name] = dict(row)
        order.append(name)
    records = []
    for name in order:
        item = latest[name]
        item["attempts"] = counts[name]
        records.append(item)
    return records


def control_report() -> dict[str, Any]:
    """Latest control result for each student name, plus papers still in progress."""
    records = latest_control_records()
    init_store()
    with _LOCK:
        conn = _connect()
        live_rows = conn.execute(
            """
            SELECT students.display_name AS student, control_sittings.started, control_sittings.deadline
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
            {"student": row["student"], "started": row["started"], "deadline": row["deadline"]}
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
        live_rows = conn.execute(
            """
            SELECT id, ts, student, topic, status, solved, total, skipped, problem_ids, skipped_ids, updated
            FROM exams
            WHERE status = 'live' AND updated >= ?
            ORDER BY updated DESC
            LIMIT 80
            """,
            (now - 3 * 3600,),
        ).fetchall()
        recent_rows = conn.execute(
            """
            SELECT id, ts, student, topic, status, solved, total, skipped, problem_ids, skipped_ids, updated
            FROM exams
            WHERE status IN ('done', 'left')
            ORDER BY updated DESC
            LIMIT 40
            """
        ).fetchall()
    return {
        "live": [_exam_row(row) for row in live_rows],
        "recent": [_exam_row(row) for row in recent_rows],
    }


def pick_exam_ids(topic: str, student_id: str, seed: str) -> list[str]:
    pool = [item for item in all_problems() if item.topic == topic]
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


def _exam_counts(conn: sqlite3.Connection, exam: sqlite3.Row) -> tuple[int, int, int]:
    ids = json.loads(exam["problem_ids"] or "[]")
    skipped = json.loads(exam["skipped_ids"] or "[]") if "skipped_ids" in exam.keys() else []
    ids = [str(item) for item in ids]
    skipped = [str(item) for item in skipped]
    solved = 0
    if exam["student_id"] is not None and ids:
        rows = conn.execute(
            """
            SELECT DISTINCT problem_id FROM attempts
            WHERE student_id = ? AND status = 'ok' AND ts >= ? AND problem_id IN ({})
            """.format(",".join("?" * len(ids))),
            [exam["student_id"], exam["ts"], *ids],
        ).fetchall()
        solved = len(rows)
    return solved, len(set(skipped) & set(ids)), len(ids)


def start_exam(student: str, topic: str, problem_ids: list[str] | None = None, student_id: str | None = None) -> dict[str, Any]:
    name = clean_student_name(student)
    topic_name = " ".join(str(topic or "").split())[:80] or "тема"
    now = time.time()
    init_store()
    with _LOCK:
        conn = _connect()
        sid = student_id or _get_or_create_student(conn, name)
        live = conn.execute(
            """
            SELECT id, ts, student, topic, status, solved, total, skipped, problem_ids, skipped_ids, updated, student_id
            FROM exams WHERE student_id = ? AND status = 'live' ORDER BY updated DESC LIMIT 1
            """,
            (sid,),
        ).fetchone()
        if live and live["topic"] == topic_name:
            solved, skipped_n, total = _exam_counts(conn, live)
            conn.execute(
                "UPDATE exams SET solved = ?, skipped = ?, total = ?, updated = ? WHERE id = ?",
                (solved, skipped_n, total, now, live["id"]),
            )
            conn.commit()
            fresh = conn.execute(
                "SELECT id, ts, student, topic, status, solved, total, skipped, problem_ids, skipped_ids, updated FROM exams WHERE id = ?",
                (live["id"],),
            ).fetchone()
            return _exam_row(fresh)
        conn.execute(
            "UPDATE exams SET status = 'left', updated = ?, finished_at = ? WHERE student_id = ? AND status = 'live'",
            (now, now, sid),
        )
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
        conn.commit()
        exam_id = int(cursor.lastrowid)
    return {
        "id": exam_id,
        "student": name,
        "topic": topic_name,
        "status": "live",
        "solved": 0,
        "total": len(ids),
        "skipped": 0,
        "problem_ids": ids,
        "skipped_ids": [],
    }


def update_exam(
    student: str,
    *,
    solved: int | None = None,
    skipped: int | None = None,
    total: int | None = None,
    status: str | None = None,
    student_id: str | None = None,
    skip_problem: str | None = None,
) -> dict[str, Any] | None:
    name = clean_student_name(student)
    if name == "без имени" and student_id is None:
        return None
    init_store()
    now = time.time()
    with _LOCK:
        conn = _connect()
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
        if not row:
            return None
        skipped_ids = json.loads(row["skipped_ids"] or "[]")
        ids = [str(item) for item in json.loads(row["problem_ids"] or "[]")]
        if skip_problem and skip_problem in ids and skip_problem not in skipped_ids:
            skipped_ids.append(skip_problem)
        new_status = status if status in {"live", "done", "left"} else row["status"]
        solved_n, skipped_n, total_n = _exam_counts(conn, row)
        skipped_n = len(set(skipped_ids) & set(ids))
        if new_status == "live" and total_n and solved_n >= total_n:
            new_status = "done"
        finished_at = now if new_status in {"done", "left"} else None
        conn.execute(
            """
            UPDATE exams
            SET solved = ?, skipped = ?, total = ?, status = ?, updated = ?, skipped_ids = ?, finished_at = COALESCE(?, finished_at)
            WHERE id = ?
            """,
            (solved_n, skipped_n, total_n, new_status, now, json.dumps(skipped_ids, ensure_ascii=False), finished_at, row["id"]),
        )
        conn.commit()
        fresh = conn.execute(
            "SELECT id, ts, student, topic, status, solved, total, skipped, problem_ids, skipped_ids, updated FROM exams WHERE id = ?",
            (row["id"],),
        ).fetchone()
    return _exam_row(fresh) if fresh else None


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
        solved_n, skipped_n, total_n = _exam_counts(conn, row)
        conn.execute(
            "UPDATE exams SET solved = ?, skipped = ?, total = ?, updated = ? WHERE id = ?",
            (solved_n, skipped_n, total_n, time.time(), row["id"]),
        )
        conn.commit()
        fresh = conn.execute(
            "SELECT id, ts, student, topic, status, solved, total, skipped, problem_ids, skipped_ids, updated FROM exams WHERE id = ?",
            (row["id"],),
        ).fetchone()
    return _exam_row(fresh) if fresh else None


_CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def _normalise_code(raw: object) -> str:
    return "".join(char for char in str(raw or "").upper() if char in _CODE_ALPHABET)


def _format_code(code: str) -> str:
    if len(code) == 8:
        return f"{code[:4]}-{code[4:]}"
    return code


def _fresh_code(conn: sqlite3.Connection, table: str, column: str, length: int) -> str:
    for _ in range(40):
        code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(length))
        taken = conn.execute(
            f"SELECT 1 FROM {table} WHERE {column} = ?",
            (code,),
        ).fetchone()
        if not taken:
            return code
    raise RuntimeError("code")


def ensure_recovery_code(conn: sqlite3.Connection, student_id: str) -> str:
    row = conn.execute(
        "SELECT recovery_code FROM students WHERE id = ?",
        (student_id,),
    ).fetchone()
    if row and row["recovery_code"]:
        return str(row["recovery_code"])
    code = _fresh_code(conn, "students", "recovery_code", 8)
    conn.execute(
        "UPDATE students SET recovery_code = ? WHERE id = ?",
        (code, student_id),
    )
    return code


def create_student_session(name: str, hours: int = 12, recovery_code: str | None = None) -> dict[str, Any]:
    clean = clean_student_name(name)
    if clean == "без имени":
        raise ValueError("name")
    supplied = str(recovery_code or "").strip()
    code = _normalise_code(supplied) if supplied else ""
    if supplied and len(code) != 8:
        raise ValueError("code")
    token = new_token()
    csrf = new_token()
    session_id = new_token()
    now = time.time()
    init_store()
    with _LOCK:
        conn = _connect()
        if code:
            _, normalised = _normalise_name(clean)
            row = conn.execute(
                "SELECT id, normalized_name FROM students WHERE recovery_code = ?",
                (code,),
            ).fetchone()
            if not row or str(row["normalized_name"]) != normalised:
                raise ValueError("code")
            sid = str(row["id"])
        else:
            sid = _student_for_login(conn, clean)
        personal = ensure_recovery_code(conn, sid)
        conn.execute(
            """
            INSERT INTO student_sessions (id, student_id, token_hash, csrf_hash, created_at, expires_at, revoked_at)
            VALUES (?, ?, ?, ?, ?, ?, NULL)
            """,
            (session_id, sid, hash_token(token), hash_token(csrf), now, now + hours * 3600),
        )
        conn.commit()
    return {
        "token": token,
        "csrf": csrf,
        "student_id": sid,
        "student": clean,
        "session_id": session_id,
        "recovery_code": _format_code(personal),
    }


def student_resume(student_id: str) -> dict[str, Any]:
    """The code, class and assigned control for a student who is already signed in."""
    if not student_id:
        return {}
    init_store()
    with _LOCK:
        conn = _connect()
        code = ensure_recovery_code(conn, student_id)
        conn.commit()
        class_row = conn.execute(
            """
            SELECT classes.id, classes.name, classes.join_code
            FROM class_members
            JOIN classes ON classes.id = class_members.class_id
            WHERE class_members.student_id = ?
            ORDER BY classes.created_at DESC
            LIMIT 1
            """,
            (student_id,),
        ).fetchone()
        assigned = None
        if class_row:
            paper = conn.execute(
                """
                SELECT id, title, topic, level, problem_ids, created_at
                FROM teacher_controls
                WHERE class_id = ?
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (class_row["id"],),
            ).fetchone()
            if paper:
                assigned = _control_public(paper)
    group = None
    if class_row:
        group = {"id": class_row["id"], "name": class_row["name"]}
    return {
        "recovery_code": _format_code(code),
        "class": group,
        "assigned": assigned,
    }


def _control_public(row: sqlite3.Row) -> dict[str, Any]:
    try:
        ids = json.loads(row["problem_ids"] or "[]")
    except json.JSONDecodeError:
        ids = []
    if not isinstance(ids, list):
        ids = []
    return {
        "id": row["id"],
        "title": row["title"],
        "topic": row["topic"],
        "level": row["level"],
        "problem_ids": [str(item) for item in ids],
        "created_at": row["created_at"],
    }


def create_class(name: str) -> dict[str, Any]:
    display = clean_student_name(name)
    if display == "без имени":
        raise ValueError("name")
    init_store()
    now = time.time()
    class_id = secrets.token_hex(8)
    with _LOCK:
        conn = _connect()
        join = _fresh_code(conn, "classes", "join_code", 6)
        conn.execute(
            "INSERT INTO classes (id, name, join_code, created_at) VALUES (?, ?, ?, ?)",
            (class_id, display, join, now),
        )
        conn.commit()
    return {"id": class_id, "name": display, "join_code": join, "members": []}


def list_classes() -> list[dict[str, Any]]:
    init_store()
    with _LOCK:
        conn = _connect()
        classes = conn.execute(
            "SELECT id, name, join_code, created_at FROM classes ORDER BY created_at DESC"
        ).fetchall()
        result = []
        for item in classes:
            members = conn.execute(
                """
                SELECT students.id, students.display_name
                FROM class_members
                JOIN students ON students.id = class_members.student_id
                WHERE class_members.class_id = ?
                ORDER BY students.display_name
                """,
                (item["id"],),
            ).fetchall()
            paper = conn.execute(
                """
                SELECT id, title, topic, level, problem_ids, created_at
                FROM teacher_controls WHERE class_id = ?
                ORDER BY created_at DESC LIMIT 1
                """,
                (item["id"],),
            ).fetchone()
            result.append(
                {
                    "id": item["id"],
                    "name": item["name"],
                    "join_code": item["join_code"],
                    "created_at": item["created_at"],
                    "members": [{"id": row["id"], "name": row["display_name"]} for row in members],
                    "control": _control_public(paper) if paper else None,
                }
            )
    return result


def join_class(student_id: str, code: str) -> dict[str, Any]:
    cleaned = _normalise_code(code)
    if len(cleaned) < 4:
        raise ValueError("code")
    init_store()
    with _LOCK:
        conn = _connect()
        row = conn.execute(
            "SELECT id, name, join_code FROM classes WHERE join_code = ?",
            (cleaned,),
        ).fetchone()
        if not row:
            raise ValueError("code")
        conn.execute("DELETE FROM class_members WHERE student_id = ?", (student_id,))
        conn.execute(
            "INSERT INTO class_members (class_id, student_id) VALUES (?, ?)",
            (row["id"], student_id),
        )
        conn.commit()
    return {"id": row["id"], "name": row["name"]}


def build_class_control(class_id: str, topic: str, level: str, size: int) -> dict[str, Any]:
    topic_name = " ".join(str(topic or "").split())[:80]
    level_name = " ".join(str(level or "").split())[:40]
    if not topic_name and not level_name:
        raise ValueError("filter")
    pool = [
        item
        for item in all_problems()
        if item.id.startswith("ege")
        and (not topic_name or item.topic == topic_name)
        and (not level_name or item.level == level_name)
    ]
    if not pool:
        raise ValueError("empty")
    count = max(1, min(int(size or 6), 8, len(pool)))
    chosen = random.SystemRandom().sample(pool, count)
    title_topic = topic_name or "все темы"
    title_level = level_name or "все уровни"
    title = f"Контрольная · {title_topic} · {title_level}"
    paper_id = secrets.token_hex(8)
    now = time.time()
    ids = [item.id for item in chosen]
    init_store()
    with _LOCK:
        conn = _connect()
        exists = conn.execute("SELECT 1 FROM classes WHERE id = ?", (class_id,)).fetchone()
        if not exists:
            raise ValueError("class")
        conn.execute(
            """
            INSERT INTO teacher_controls (id, class_id, title, topic, level, problem_ids, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (paper_id, class_id, title, topic_name, level_name, json.dumps(ids, ensure_ascii=False), now),
        )
        conn.commit()
    return {
        "id": paper_id,
        "class_id": class_id,
        "title": title,
        "topic": topic_name,
        "level": level_name,
        "problem_ids": ids,
        "created_at": now,
        "tasks": [{"id": item.id, "title": item.title, "topic": item.topic, "level": item.level} for item in chosen],
    }


def get_student_session(token: str) -> dict[str, Any] | None:
    if not token:
        return None
    init_store()
    now = time.time()
    with _LOCK:
        conn = _connect()
        row = conn.execute(
            """
            SELECT s.id, s.student_id, s.csrf_hash, s.expires_at, s.revoked_at, st.display_name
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
    }


def revoke_student_session(token: str) -> None:
    init_store()
    with _LOCK:
        conn = _connect()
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


def restore_backup_json(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict) or payload.get("format") != "informatics-checker-backup":
        raise ValueError("bad backup")
    version = int(payload.get("version") or 0)
    if version > CURRENT_SCHEMA_VERSION:
        raise ValueError("backup newer than schema")
    attempts = payload.get("attempts") or []
    solution_views = payload.get("solution_views") or []
    exams = payload.get("exams") or []
    students = payload.get("students") or []
    if (
        not isinstance(attempts, list)
        or not isinstance(solution_views, list)
        or not isinstance(exams, list)
        or not isinstance(students, list)
    ):
        raise ValueError("bad backup")
    init_store()
    inserted = 0
    skipped = 0
    with _LOCK:
        conn = _connect()
        for item in students:
            if not isinstance(item, dict):
                skipped += 1
                continue
            sid = str(item.get("id") or "")
            display = clean_student_name(item.get("display_name") or item.get("name") or "")
            if not sid or display == "без имени":
                skipped += 1
                continue
            _, normalised = _normalise_name(display)
            created = float(item.get("created_at") or item.get("created") or time.time())
            legacy = int(item.get("legacy") or 0)
            conn.execute(
                """
                INSERT OR IGNORE INTO students (id, display_name, normalized_name, created_at, legacy)
                VALUES (?, ?, ?, ?, ?)
                """,
                (sid, display, normalised, created, 1 if legacy else 0),
            )
            saved_code = _normalise_code(item.get("recovery_code"))
            if len(saved_code) == 8:
                taken = conn.execute(
                    "SELECT id FROM students WHERE recovery_code = ? AND id != ?",
                    (saved_code, sid),
                ).fetchone()
                if not taken:
                    conn.execute(
                        "UPDATE students SET recovery_code = ? WHERE id = ? AND (recovery_code IS NULL OR recovery_code = '')",
                        (saved_code, sid),
                    )
        for item in attempts:
            if not isinstance(item, dict):
                skipped += 1
                continue
            student = clean_student_name(item.get("student") or "")
            problem_id = str(item.get("problem_id") or "").strip()[:80]
            status = str(item.get("status") or "").strip()[:20]
            if student == "без имени" or not problem_id or status not in {"ok", "fail", "syntax"}:
                skipped += 1
                continue
            stamp = _parse_ts(item.get("ts")) or time.time()
            if _attempt_exists(conn, student, problem_id, status, stamp):
                skipped += 1
                continue
            try:
                passed = int(item.get("passed") or 0)
                total = int(item.get("total") or 0)
            except (TypeError, ValueError):
                skipped += 1
                continue
            sid = str(item.get("student_id") or "") or _get_or_create_student(conn, student)
            row = conn.execute(
                "SELECT COALESCE(MAX(attempt_no), 0) AS n FROM attempts WHERE student_id = ? AND problem_id = ?",
                (sid, problem_id),
            ).fetchone()
            attempt_no = int(row["n"] if row else 0) + 1
            conn.execute(
                """
                INSERT INTO attempts (
                    ts, student, problem_id, status, passed, total, message, code,
                    student_id, attempt_no, explanation_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    stamp,
                    student,
                    problem_id,
                    status,
                    passed,
                    total,
                    str(item.get("message") or status)[:400],
                    str(item.get("code") or "")[:80_000],
                    sid,
                    attempt_no,
                    _dump_explanation(item.get("explanation_json") or item.get("explanation")),
                ),
            )
            inserted += 1
        for item in solution_views:
            if not isinstance(item, dict):
                skipped += 1
                continue
            student = clean_student_name(item.get("student") or "")
            problem_id = str(item.get("problem_id") or "").strip()[:80]
            if student == "без имени" or not problem_id:
                skipped += 1
                continue
            stamp = _parse_ts(item.get("ts")) or time.time()
            if _solution_view_exists(conn, student, problem_id, stamp):
                skipped += 1
                continue
            sid = str(item.get("student_id") or "") or _get_or_create_student(conn, student)
            conn.execute(
                """
                INSERT INTO solution_views
                    (ts, student, problem_id, student_id, student_session_id)
                VALUES (?, ?, ?, ?, NULL)
                """,
                (stamp, student, problem_id, sid),
            )
            inserted += 1
        for item in exams:
            if not isinstance(item, dict):
                continue
            student = clean_student_name(item.get("student") or "")
            if student == "без имени":
                continue
            sid = str(item.get("student_id") or "") or _get_or_create_student(conn, student)
            conn.execute(
                """
                INSERT INTO exams (
                    ts, student, topic, status, solved, total, skipped, problem_ids, updated,
                    student_id, exam_seed, skipped_ids, finished_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    float(item.get("ts") or time.time()),
                    student,
                    str(item.get("topic") or "")[:80],
                    "left" if item.get("status") == "live" else str(item.get("status") or "left")[:20],
                    int(item.get("solved") or 0),
                    int(item.get("total") or 0),
                    int(item.get("skipped") or 0),
                    json.dumps(item.get("problem_ids") or [], ensure_ascii=False)
                    if not isinstance(item.get("problem_ids"), str)
                    else item.get("problem_ids"),
                    float(item.get("updated") or time.time()),
                    sid,
                    str(item.get("exam_seed") or item.get("seed") or ""),
                    json.dumps(item.get("skipped_ids") or [], ensure_ascii=False)
                    if not isinstance(item.get("skipped_ids"), str)
                    else item.get("skipped_ids") or "[]",
                    item.get("finished_at"),
                ),
            )
        conn.commit()
    revoke_restored_sessions()
    return {"inserted": inserted, "skipped": skipped}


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
        items = payload if isinstance(payload, list) else payload.get("attempts") if isinstance(payload, dict) else []
        if not isinstance(items, list):
            return {"inserted": 0, "skipped": 0, "detail": "need attempt list"}
        for item in items:
            if isinstance(item, dict):
                rows.append(item)
    else:
        sample = raw.lstrip("\ufeff")
        reader = csv.DictReader(io.StringIO(sample), delimiter=";")
        if not reader.fieldnames:
            return {"inserted": 0, "skipped": 0, "detail": "empty csv"}
        for item in reader:
            rows.append(item)

    inserted = 0
    skipped = 0
    init_store()
    with _LOCK:
        conn = _connect()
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
            code = str(item.get("code") or "")[:80_000]
            stamp = _parse_ts(item.get("ts") or item.get("время")) or time.time()
            if _attempt_exists(conn, student, problem_id, status, stamp):
                skipped += 1
                continue
            sid = _get_or_create_student(conn, student)
            row = conn.execute(
                "SELECT COALESCE(MAX(attempt_no), 0) AS n FROM attempts WHERE student_id = ? AND problem_id = ?",
                (sid, problem_id),
            ).fetchone()
            attempt_no = int(row["n"] if row else 0) + 1
            conn.execute(
                """
                INSERT INTO attempts (
                    ts, student, problem_id, status, passed, total, message, code,
                    student_id, attempt_no, explanation_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    stamp,
                    student,
                    problem_id,
                    status,
                    passed,
                    total,
                    message,
                    code,
                    sid,
                    attempt_no,
                    _dump_explanation(item.get("explanation_json") or item.get("explanation")),
                ),
            )
            inserted += 1
        conn.commit()
    return {"inserted": inserted, "skipped": skipped}


def get_control_sitting(student_id: str) -> dict[str, Any] | None:
    init_store()
    with _LOCK:
        conn = _connect()
        row = conn.execute(
            """
            SELECT student_id, token, started, deadline, finished_at, result_json, progress_json, client_key
            FROM control_sittings WHERE student_id = ?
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


def get_control_sitting_by_client(client_key: str) -> dict[str, Any] | None:
    if not client_key:
        return None
    init_store()
    with _LOCK:
        conn = _connect()
        row = conn.execute(
            """
            SELECT student_id, token, started, deadline, finished_at, result_json, progress_json, client_key
            FROM control_sittings
            WHERE client_key = ?
            ORDER BY (finished_at IS NULL) DESC, started DESC
            LIMIT 1
            """,
            (client_key,),
        ).fetchone()
    if not row:
        return None
    return dict(row)


def list_expired_control_sittings(grace_seconds: float) -> list[dict[str, Any]]:
    """Unfinished papers whose deadline and grace period have both passed."""
    init_store()
    cutoff = time.time() - float(grace_seconds)
    with _LOCK:
        conn = _connect()
        rows = conn.execute(
            """
            SELECT student_id, token, started, deadline, finished_at, result_json, progress_json, client_key
            FROM control_sittings
            WHERE finished_at IS NULL AND deadline < ?
            """,
            (cutoff,),
        ).fetchall()
    return [dict(row) for row in rows]


def save_control_sitting(student_id: str, token: str, started: float, deadline: float, client_key: str = "") -> None:
    init_store()
    with _LOCK:
        conn = _connect()
        conn.execute(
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
            """,
            (student_id, token, float(started), float(deadline), client_key),
        )
        conn.commit()


def save_control_progress(student_id: str, token: str, progress: dict[str, Any]) -> str:
    """Save a draft only before the deadline. Returns saved, expired, finished, or missing."""
    init_store()
    with _LOCK:
        conn = _connect()
        cursor = conn.execute(
            """
            UPDATE control_sittings
            SET progress_json = ?
            WHERE student_id = ? AND token = ? AND finished_at IS NULL AND deadline >= ?
            """,
            (json.dumps(progress, ensure_ascii=False), student_id, token, time.time()),
        )
        if cursor.rowcount:
            conn.commit()
            return "saved"
        row = conn.execute(
            "SELECT finished_at, deadline FROM control_sittings WHERE student_id = ? AND token = ?",
            (student_id, token),
        ).fetchone()
        conn.commit()
    if not row:
        return "missing"
    if row["finished_at"]:
        return "finished"
    return "expired"


def finish_control_sitting(student_id: str, token: str, result: dict[str, Any]) -> dict[str, Any] | None:
    """Save the first finish. A second finish returns the result already stored."""
    init_store()
    payload = json.dumps(result, ensure_ascii=False)
    with _LOCK:
        conn = _connect()
        cursor = conn.execute(
            """
            UPDATE control_sittings
            SET finished_at = ?, result_json = ?
            WHERE student_id = ? AND token = ? AND finished_at IS NULL
            """,
            (time.time(), payload, student_id, token),
        )
        if cursor.rowcount:
            conn.commit()
            return None
        row = conn.execute(
            "SELECT token, result_json FROM control_sittings WHERE student_id = ? AND token = ?",
            (student_id, token),
        ).fetchone()
        conn.commit()
    if row and row["result_json"]:
        return json.loads(row["result_json"])
    return None
