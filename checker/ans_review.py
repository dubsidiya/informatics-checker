"""Send failed practice attempts to the review assistant and keep its replies.

The checker posts the statement, the child's code and the check result to a
webhook. The assistant posts its review back to /api/ans/review, and the
student page reads it from /api/ans/review?attempt_id=...
Disabled unless ANS_WEBHOOK_URL, ANS_WEBHOOK_SECRET and ANS_REVIEW_TOKEN are set.

Every failed practice attempt is sent to the review assistant. A repeat of
an already reviewed code and the familiar mistakes are not answered with an
old saved review or a prepared local text: the child waits for the assistant.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
from typing import Any

from checker import mentor_retry, mentor_wait
from checker.mentor_safety import exposes_answer, safe_hint
from checker.problems import get_problem
from checker.store import _LOCK, _connect, init_store

MAX_REVIEW = 6000
_RETRY_DELAYS = (0, 20, 60, 180)


def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def enabled() -> bool:
    return bool(_env("ANS_WEBHOOK_URL") and _env("ANS_WEBHOOK_SECRET") and _env("ANS_REVIEW_TOKEN"))


def review_token_ok(header: str) -> bool:
    expected = _env("ANS_REVIEW_TOKEN")
    if not expected or not header.startswith("Bearer "):
        return False
    return secrets.compare_digest(header[7:].strip(), expected)


def ensure_table() -> None:
    init_store()
    with _LOCK:
        conn = _connect()
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ans_reviews (
                attempt_id INTEGER PRIMARY KEY,
                student_id TEXT NOT NULL,
                problem_id TEXT NOT NULL,
                state TEXT NOT NULL DEFAULT 'pending',
                review TEXT NOT NULL DEFAULT '',
                created REAL NOT NULL,
                updated REAL NOT NULL
            )
            """
        )
        conn.commit()


def normalize_code(code: str) -> str:
    """Strip trailing spaces per line and normalise newlines for repeat detection."""
    text = (code or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    while lines and not lines[-1]:
        lines.pop()
    while lines and not lines[0]:
        lines.pop(0)
    return "\n".join(lines)


def _examples(problem: Any) -> list[dict[str, str]]:
    out = []
    for ex in getattr(problem, "examples", []) or []:
        out.append({
            "input": str(getattr(ex, "stdin", getattr(ex, "input", "")) or ""),
            "output": str(getattr(ex, "stdout", getattr(ex, "output", "")) or ""),
        })
    return out[:5]


def review_hint_level(attempt_no: int) -> int:
    """Mentor depth from the attempt number: 1–2 → 1, 3–4 → 2, 5+ → 3."""
    number = max(1, int(attempt_no or 1))
    if number <= 2:
        return 1
    if number <= 4:
        return 2
    return 3


def _brief_change(previous_code: str, current_code: str) -> str:
    before = normalize_code(previous_code)
    after = normalize_code(current_code)
    if before == after:
        return "код не изменился"
    before_lines = before.splitlines()
    after_lines = after.splitlines()
    changed = 0
    for left, right in zip(before_lines, after_lines):
        if left != right:
            changed += 1
    changed += abs(len(before_lines) - len(after_lines))
    return (
        f"код изменён: было {len(before_lines)} стр., стало {len(after_lines)} стр., "
        f"отличий около {changed}"
    )


def previous_attempt_summary(student_id: str, problem_id: str, attempt_id: int, current_code: str) -> dict | None:
    from checker.store import previous_attempt_before

    previous = previous_attempt_before(student_id, problem_id, attempt_id)
    if not previous:
        return None
    explanation = previous.get("explanation") or {}
    reason = (
        str(explanation.get("headline") or "").strip()
        or str(previous.get("message") or "").strip()
        or str(previous.get("status") or "")
    )
    return {
        "attempt_no": int(previous.get("attempt_no") or 0),
        "status": previous.get("status"),
        "verdict": previous.get("status"),
        "failure_reason": reason[:240],
        "change_summary": _brief_change(str(previous.get("code") or ""), current_code),
    }


def practice_step(problem: Any, result: dict) -> str:
    """Choose one public step for the pupil and the pending @ans review."""
    if result.get("status") == "ok" or result.get("practice_assist") is False:
        return ""
    exp = result.get("explanation") or {}
    kind = exp.get("kind")
    if exp.get("action") == "ip_help" or kind in {"syntax", "runtime"}:
        # A failed run cannot tell us whether the algorithm is correct.
        candidates = [exp.get("why"), exp.get("how")]
    elif getattr(problem, "guide", None) and kind in {"logic", "format"}:
        # Only the published EGE bank has reviewed guides. The checker may
        # also replay an older result without its detailed test records.
        tests = result.get("tests") or []
        if tests and next((t.get("verdict") for t in tests if t.get("verdict") != "OK"), None) != "WA":
            return ""
        if kind == "format":
            parts = [exp.get("why"), exp.get("how")]
            detail = " ".join(dict.fromkeys(part for part in parts if part))
            line = exp.get("line")
            if line and detail:
                detail = f"Строка {line}. {detail}"
            candidates = [detail, problem.output_format]
        else:
            candidates = [problem.self_check, problem.pitfall, problem.guide.start]
    else:
        return ""
    for candidate in candidates:
        tip = (candidate or "").strip().replace("`", "")
        if tip and len(tip) <= 260 and "скрытый ответ" not in tip and not exposes_answer(tip, problem):
            return tip
    return ""


def build_payload(
    attempt_id: int,
    problem: Any,
    code: str,
    result_dict: dict,
    attempt_no: int,
    student_id: str = "",
) -> dict:
    tests = []
    for t in result_dict.get("tests") or []:
        tests.append({k: t.get(k) for k in ("verdict", "hidden", "stdin", "expected", "got", "error", "error_type", "error_line") if k in t})
    explanation = result_dict.get("explanation") or {}
    payload = {
        "attempt_id": attempt_id,
        "attempt_no": attempt_no,
        "hint_level": review_hint_level(attempt_no),
        "problem_id": problem.id,
        "title": problem.title,
        "topic": getattr(problem, "topic", ""),
        "statement": problem.statement,
        "input_format": getattr(problem, "input_format", ""),
        "output_format": getattr(problem, "output_format", ""),
        "examples": _examples(problem),
        "files": list(getattr(problem, "files", []) or []),
        "code": code[:40000],
        "status": result_dict.get("status"),
        "message": result_dict.get("message"),
        "passed": result_dict.get("passed"),
        "total": result_dict.get("total"),
        "tests": tests[:12],
        "checker_explanation": {k: explanation.get(k) for k in ("headline", "what", "why", "how", "mentor") if explanation.get(k)},
    }
    step = practice_step(problem, result_dict)
    if step and step != explanation.get("why"):
        payload["checker_explanation"]["next_step"] = step
    previous = previous_attempt_summary(student_id, problem.id, attempt_id, code) if student_id else None
    if previous:
        payload["previous_attempt"] = previous
    return payload


def _is_sum_two_subtraction(problem_id: str, code: str, result_dict: dict) -> bool:
    if problem_id != "sum-two" or result_dict.get("status") != "fail":
        return False
    explanation = result_dict.get("explanation") or {}
    headline = str(explanation.get("headline") or "")
    if "Вычитание вместо сложения" in headline:
        return True
    src = code or ""
    return " - " in src and "+" not in src.replace("++", "")


def _is_join_missing_dot(code: str, result_dict: dict) -> bool:
    if result_dict.get("status") != "syntax":
        return False
    explanation = result_dict.get("explanation") or {}
    why = str(explanation.get("why") or "")
    how = str(explanation.get("how") or "")
    if "точка" in why and "join" in why.lower():
        return True
    if "точка" in how and "join" in how.lower():
        return True
    compact = (code or "").replace(" ", "")
    if ".join(" in compact:
        return False
    return bool(re.search(r"''*join\(", compact) or re.search(r"'join\(", compact))


def familiar_kind(problem_id: str, code: str, result_dict: dict) -> str | None:
    """Return a stable id for mistakes the checker already explains well."""
    if _is_sum_two_subtraction(problem_id, code, result_dict):
        return "sum_two_sub"
    if _is_join_missing_dot(code, result_dict):
        return "join_dot"
    return None


def familiar_review_text(kind: str, result_dict: dict | None = None) -> str:
    """Local mentor text: cause on «ты», no ready-made replacement line."""
    if kind == "sum_two_sub":
        return (
            "В условии нужно найти сумму двух чисел. В твоей программе сейчас "
            "используется вычитание, поэтому получается другое значение.\n\n"
            "Посмотри на знак в выражении, которое ты печатаешь: он должен "
            "соответствовать сложению из условия."
        )
    if kind == "join_dot":
        line = None
        explanation = (result_dict or {}).get("explanation") or {}
        how = str(explanation.get("how") or "")
        match = re.search(r"Строка\s+(\d+)", how)
        if match:
            line = match.group(1)
        where = f"На строке {line} " if line else ""
        return (
            f"{where}Python не понял программу: перед join не хватает точки. "
            "Метод join вызывают у строки-разделителя, а точка как раз связывает "
            "объект и метод.\n\n"
            "Найди в коде место с join и проверь, есть ли точка сразу перед этим словом."
        )
    return ""


_SELF_CHECK_LABEL = re.compile(r"\s*Вопрос для самопроверки\s*:.*\Z", re.DOTALL | re.IGNORECASE)


def strip_self_check(review: str) -> str:
    """Drop the closing self-check question: Влад счёл его лишним."""
    text = (review or "").strip()
    text = _SELF_CHECK_LABEL.sub("", text).strip()
    # A trailing question sentence (e.g. a hypothetical «Если бы в условии…?»).
    parts = re.split(r"(?<=[.!?])\s+", text)
    while len(parts) > 1 and parts[-1].rstrip().endswith("?"):
        parts.pop()
    return " ".join(parts).strip() or (review or "").strip()



def _safe_review(problem_id: str, text: str) -> str:
    try:
        problem = get_problem(problem_id)
    except KeyError:
        return ""
    # Joining sentences can turn a standalone result into inline prose.
    # Check before that transformation and again after shortening the reply.
    raw = text.strip()[:MAX_REVIEW]
    cleaned = strip_self_check(text)[:MAX_REVIEW]
    if exposes_answer(raw, problem) or (raw != cleaned and exposes_answer(cleaned, problem)):
        return safe_hint(problem)
    return cleaned


def find_cached_review(problem_id: str, code: str) -> str | None:
    """Reuse a finished review for the same problem and normalised code."""
    ensure_table()
    norm = normalize_code(code)
    if not norm:
        return None
    with _LOCK:
        conn = _connect()
        rows = conn.execute(
            """
            SELECT a.code, ar.review
            FROM attempts a
            JOIN ans_reviews ar ON ar.attempt_id = a.id
            WHERE a.problem_id = ?
              AND a.status != 'ok'
              AND ar.state = 'done'
              AND length(ar.review) > 0
            ORDER BY a.id DESC
            LIMIT 300
            """,
            (problem_id,),
        ).fetchall()
    for row in rows:
        if normalize_code(str(row[0] or "")) == norm:
            cached = _safe_review(problem_id, str(row[1] or ""))
            return cached or None
    return None


def _save_done_review(attempt_id: int, student_id: str, problem_id: str, review: str) -> None:
    ensure_table()
    now = time.time()
    text = strip_self_check(review or "")[:MAX_REVIEW]
    with _LOCK:
        conn = _connect()
        conn.execute(
            """
            INSERT INTO ans_reviews (attempt_id, student_id, problem_id, state, review, created, updated)
            VALUES (?, ?, ?, 'done', ?, ?, ?)
            ON CONFLICT(attempt_id) DO UPDATE SET
                review = excluded.review,
                state = 'done',
                updated = excluded.updated
            """,
            (attempt_id, student_id or "", problem_id, text, now, now),
        )
        conn.commit()


def queue_attempt(
    attempt_id: int,
    student_id: str,
    problem: Any,
    code: str,
    result_dict: dict,
    attempt_no: int,
) -> dict | None:
    """Queue a webhook review for every failed practice attempt.

    Returns None. The child page polls /api/ans/review until the assistant
    posts the review. Repeats and familiar mistakes are not answered locally.
    """
    if result_dict.get("status") == "ok":
        return None
    try:
        ensure_table()
        # Повтор того же кода и знакомые ошибки тоже уходят наставнику.

        if not enabled():
            return None

        now = time.time()
        with _LOCK:
            conn = _connect()
            inserted = conn.execute(
                "INSERT OR IGNORE INTO ans_reviews (attempt_id, student_id, problem_id, state, created, updated) VALUES (?, ?, ?, 'pending', ?, ?)",
                (attempt_id, student_id or "", problem.id, now, now),
            )
            conn.commit()
            if not inserted.rowcount:
                return None
        payload = build_payload(attempt_id, problem, code, result_dict, attempt_no, student_id=student_id)
        threading.Thread(target=_deliver, args=(attempt_id, payload), daemon=True).start()
    except Exception as exc:  # never break the check itself
        print(f"ans_review queue failed: {exc!r}", flush=True)
    return None


def _deliver(attempt_id: int, payload: dict) -> None:
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    for delay in _RETRY_DELAYS:
        if delay:
            time.sleep(delay)
            with _LOCK:
                if not _connect().execute(
                    "SELECT 1 FROM ans_reviews WHERE attempt_id=? AND state='pending'", (attempt_id,)
                ).fetchone():
                    return
        if mentor_retry.post("review", attempt_id, body):
            with _LOCK, _connect() as conn:
                conn.execute(
                    "UPDATE ans_reviews SET state='sent', updated=? WHERE attempt_id=? AND state='pending'",
                    (time.time(), attempt_id),
                )
                row = conn.execute("SELECT created FROM ans_reviews WHERE attempt_id=?", (attempt_id,)).fetchone()
                if row:
                    mentor_retry.schedule(conn, "review", attempt_id, body, row[0] + mentor_retry.REVIEW_LIFETIME)
            return
    _set_state(attempt_id, "undelivered")


def _set_state(attempt_id: int, state: str) -> None:
    try:
        with _LOCK:
            conn = _connect()
            conn.execute(
                "UPDATE ans_reviews SET state = ?, updated = ? WHERE attempt_id = ? AND state != 'done'",
                (state, time.time(), attempt_id),
            )
            conn.commit()
    except Exception:
        pass


def save_review(payload: object) -> tuple[int, dict]:
    if not isinstance(payload, dict):
        return 400, {"detail": "Некорректный запрос"}
    attempt_id = payload.get("attempt_id")
    review = payload.get("review")
    if type(attempt_id) is not int or not 0 < attempt_id < 2**63 or not isinstance(review, str) or not review.strip():
        return 400, {"detail": "Некорректный запрос"}
    ensure_table()
    with _LOCK, _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT problem_id, state, review FROM ans_reviews WHERE attempt_id=?", (attempt_id,)
        ).fetchone()
        if row is None:
            return 404, {"detail": "Попытка не найдена"}
        # A late duplicate must not change a review the student has read.
        # A blocked answer, however, can still be replaced by a useful reply.
        if row["state"] == "done" and row["review"]:
            previous = _safe_review(row["problem_id"], row["review"])
            if previous and previous != safe_hint(get_problem(row["problem_id"])):
                return 200, {"ok": True}
        review = _safe_review(row[0], review)
        if not review:
            return 404, {"detail": "Задача не найдена"}
        conn.execute(
            "UPDATE ans_reviews SET review = ?, state = 'done', updated = ? WHERE attempt_id = ?",
            (review, time.time(), attempt_id),
        )
        conn.execute("DELETE FROM mentor_retries WHERE kind='review' AND item_id=?", (attempt_id,))
    mentor_wait.notify(("review", attempt_id))
    return 200, {"ok": True}


def read_review(attempt_id: int, student_id: str) -> dict:
    ensure_table()
    with _LOCK:
        conn = _connect()
        row = conn.execute(
            "SELECT state, review, student_id, problem_id FROM ans_reviews WHERE attempt_id = ?", (attempt_id,)
        ).fetchone()
    if row is None or str(row[2]) != str(student_id or ""):
        return {"state": "none"}
    if row[0] == "done" and row[1]:
        review = _safe_review(row[3], str(row[1]))
        return {"state": "done", "review": review} if review else {"state": "none"}
    return {"state": row[0]}
