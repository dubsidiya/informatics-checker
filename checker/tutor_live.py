"""Live @ans answers for questions about the student's code and review."""
from __future__ import annotations

import json
import os
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

from checker import mentor_wait
from checker.ans_review import _env
from checker.config import get_config
from checker.mentor_safety import exposes_answer, safe_hint
from checker.models import Problem
from checker.problems import get_problem
from checker.store import (
    complete_tutor_request,
    create_tutor_request,
    fallback_tutor_request,
    get_tutor_request,
    get_tutor_request_by_id,
)
from checker.tutor import ANTI_SPOILER, hint_title, sanitize_reply
from checker.tutor_guide import idea_steps

ACTION_LABELS = {
    "start": "С чего начать?",
    "read": "Разбери условие",
    "idea": "Дай идею",
    "explain_error": "Объясни ошибку",
    "selection": "Разбери выделенные строки",
    "hint": "Дай подсказку",
    "why_fail": "Почему не проходит?",
    "next_step": "Следующий шаг",
    "explain_review": "Поясни разбор проще",
    "ask_error": "Уточнить по этой ошибке",
    "ask_review": "Спросить по разбору",
}


def webhook_configured() -> bool:
    return bool(_env("ANS_WEBHOOK_URL"))


def tutor_timeout_seconds() -> float:
    raw = (os.environ.get("ANS_TUTOR_TIMEOUT_SECONDS") or "55").strip()
    try:
        value = float(raw)
    except ValueError:
        value = 55.0
    return max(0.0, value)


def start_live_ask(
    session: dict,
    problem: Problem,
    *,
    action: str,
    action_prompt: str,
    code: str,
    selection: str,
    latest: dict | None,
    review: str,
    hint_level: int,
    failed_attempts: int,
    sees: list[str],
    fallback_reply: str,
) -> dict[str, Any]:
    request_id = create_tutor_request(
        student=session["student"],
        student_id=session["student_id"],
        problem_id=problem.id,
        action=action,
        hint_level=hint_level,
        failed_attempts=failed_attempts,
        sees=sees,
        fallback_reply=fallback_reply,
    )
    payload = build_tutor_payload(
        request_id,
        problem,
        action=action,
        action_prompt=action_prompt,
        code=code,
        selection=selection,
        latest=latest or {},
        review=review,
        hint_level=hint_level,
        failed_attempts=failed_attempts,
    )
    threading.Thread(target=_deliver, args=(request_id, payload), daemon=True).start()
    return {
        "ok": True,
        "state": "pending",
        "request_id": request_id,
        "source": "ans",
        "hint_level": hint_level,
        "hint_title": hint_title(hint_level),
        "anti_spoiler": ANTI_SPOILER,
        "failed_attempts": failed_attempts,
        "sees": sees,
        "sees_line": "Вижу: " + " · ".join(sees),
    }


def build_tutor_payload(
    request_id: int,
    problem: Problem,
    *,
    action: str,
    action_prompt: str,
    code: str,
    selection: str,
    latest: dict,
    review: str,
    hint_level: int,
    failed_attempts: int,
) -> dict[str, Any]:
    origin = (get_config().public_origin or "").rstrip("/")
    examples = []
    for example in problem.examples or []:
        examples.append({"stdin": example.stdin or "", "stdout": example.stdout or ""})
    return {
        "kind": "tutor_ask",
        "request_id": request_id,
        "callback_url": f"{origin}/api/ans/tutor-reply",
        "problem_id": problem.id,
        "problem_title": problem.title,
        "topic": problem.topic or "",
        "statement": problem.statement or "",
        "input_format": problem.input_format or "",
        "output_format": problem.output_format or "",
        "examples": examples[:5],
        "action": action,
        "action_label": ACTION_LABELS.get(action, action),
        "action_prompt": action_prompt,
        "hint_level": hint_level,
        "failed_attempts": failed_attempts,
        "code": (code or "")[:40000],
        "selection": selection or "",
        "latest_status": str((latest or {}).get("status") or ""),
        "latest_message": str((latest or {}).get("message") or ""),
        "latest_review": review or "",
        "fast_path": problem.fast_path or "",
        "study_steps": idea_steps(problem) if problem.guide else [],
        "mistake_hints": list(problem.mistake_hints or []),
    }


def save_tutor_reply(payload: object) -> tuple[int, dict]:
    if not isinstance(payload, dict):
        return 400, {"detail": "Некорректный запрос"}
    request_id = payload.get("request_id")
    reply = payload.get("reply")
    if type(request_id) is not int or not 0 < request_id < 2**63 or not isinstance(reply, str):
        return 400, {"detail": "Некорректный запрос"}
    row = get_tutor_request_by_id(request_id)
    if row is None:
        return 404, {"detail": "Запрос не найден"}
    if row.get("state") == "done":
        return 200, {"ok": True}
    try:
        problem = get_problem(str(row.get("problem_id") or ""))
    except KeyError:
        fallback_tutor_request(request_id)
        mentor_wait.notify(("tutor", request_id))
        return 200, {"ok": True}
    cleaned = sanitize_reply(reply, problem, {})
    if cleaned:
        complete_tutor_request(request_id, cleaned, "ans")
    else:
        complete_tutor_request(request_id, str(row.get("fallback_reply") or ""), "local")
    mentor_wait.notify(("tutor", request_id))
    return 200, {"ok": True}


def read_tutor_request(request_id: int, student_id: str) -> dict[str, Any] | None:
    row = get_tutor_request(request_id, student_id)
    if row is None:
        return None
    remaining = _seconds_left(str(row.get("created_at") or "")) if row.get("state") == "pending" else 0
    if row.get("state") == "pending" and remaining <= 0:
        row = fallback_tutor_request(request_id) or row
        if row.get("student_id") != student_id:
            return None
    sees = row.get("sees") or []
    level = int(row.get("hint_level") or 1)
    reply = row.get("reply") or ""
    source = row.get("source") or ""
    # Pending requests and stored replies can predate today's filter.
    if reply:
        try:
            problem = get_problem(row["problem_id"])
        except KeyError:
            return None
        if exposes_answer(reply, problem):
            reply, source = safe_hint(problem), "local"
    return {
        "ok": True,
        "state": row.get("state") or "pending",
        **({"expires_in": remaining} if row.get("state") == "pending" and remaining < mentor_wait.MAX_WAIT else {}),
        "request_id": int(row["id"]),
        "reply": reply,
        "source": source,
        "hint_level": level,
        "hint_title": hint_title(level),
        "anti_spoiler": ANTI_SPOILER,
        "failed_attempts": int(row.get("failed_attempts") or 0),
        "sees": sees,
        "sees_line": "Вижу: " + " · ".join(str(item) for item in sees),
    }


def _seconds_left(created_at: str) -> float:
    try:
        created = datetime.strptime(created_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return 0
    age = (datetime.now(timezone.utc) - created).total_seconds()
    return max(0.0, tutor_timeout_seconds() - age)


def _deliver(request_id: int, payload: dict) -> None:
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    req = urllib.request.Request(
        _env("ANS_WEBHOOK_URL"),
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + _env("ANS_WEBHOOK_SECRET"),
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            if 200 <= resp.status < 300:
                return
    except urllib.error.HTTPError as exc:
        print(f"tutor webhook HTTP {exc.code} for request {request_id}", flush=True)
    except Exception as exc:
        print(f"tutor webhook error for request {request_id}: {type(exc).__name__}", flush=True)
    # The poll endpoint falls back to the local reply after the timeout.
