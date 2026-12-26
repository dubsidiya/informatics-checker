"""Private autosave. Revisions belong to one pupil and one editor, never to the journal."""
from __future__ import annotations

import json
import re
import secrets
import time

from checker.problems import canonical_id, get_problem
from checker.store import _LOCK, _connect, init_store

MAX_CODE_BYTES = 192_000
MAX_TOTAL_BYTES = 6_000_000
MAX_ROWS = 4096
_KEY = re.compile(r"(?:recovered:([1-9]\d{0,5}):)?(playground|(?:practice|exam:([1-9]\d{0,15})):draft:([a-zA-Z0-9_-]{1,128}))")


class DraftLimit(ValueError):
    pass


def _parse(key: str):
    match = _KEY.fullmatch(key) if isinstance(key, str) else None
    if not match:
        raise ValueError("key")
    copy, slot, exam, problem = match.groups()
    if problem and not copy:
        get_problem(problem)
    return slot, int(copy or 0), int(exam or 0), problem


def _access(conn, session, parsed):
    owner = session["student_id"]
    # Recheck under the same lock as the read or write, including during a restore.
    if not conn.execute("""SELECT 1 FROM student_sessions
            WHERE student_id=? AND id=? AND revoked_at IS NULL AND expires_at>?""",
            (owner, session["session_id"], time.time())).fetchone():
        raise PermissionError
    if conn.execute("SELECT 1 FROM control_sittings WHERE student_id=? AND finished_at IS NULL",
                    (owner,)).fetchone():
        raise PermissionError
    live = conn.execute("SELECT id, problem_ids FROM exams WHERE student_id=? AND status='live'",
                        (owner,)).fetchone()
    if live:
        if (not parsed or parsed[1] or parsed[2] != live["id"]
                or parsed[3] not in json.loads(live["problem_ids"])):
            raise PermissionError
    elif parsed and parsed[2] and not parsed[1]:
        raise PermissionError


def _item(row):
    prefix = f"recovered:{row['copy']}:" if row["copy"] else ""
    return {"key": prefix + row["slot"], "revision": row["revision"], "code": row["code"]}


def read_drafts(session: dict, key: str | None) -> list[dict]:
    parsed = _parse(key) if key is not None else None
    init_store()
    with _LOCK:
        conn = _connect()
        _access(conn, session, parsed)
        owner = session["student_id"]
        if parsed:
            rows = conn.execute("SELECT * FROM student_drafts WHERE student_id=? AND slot=? AND copy=?",
                                (owner, parsed[0], parsed[1]))
        else:
            # Only outside assessments. Completed sittings remain read-only
            # in the profile and cannot supply a draft to another sitting.
            rows = conn.execute("SELECT * FROM student_drafts WHERE student_id=? ORDER BY updated DESC", (owner,))
        return [_item(row) for row in rows]


def recover_drafts(session: dict, payload: dict) -> dict:
    """Insert a whole legacy batch and its receipt together. Never update an existing draft."""
    owner = session["student_id"]
    if not isinstance(payload, dict) or payload.get("student_id") != owner:
        raise PermissionError
    drafts = payload.get("drafts")
    if not isinstance(drafts, list) or not drafts:
        raise ValueError("drafts")
    if len(drafts) > MAX_ROWS:
        raise DraftLimit
    batch = []
    seen = set()
    for item in drafts:
        if not isinstance(item, dict):
            raise ValueError("draft")
        key, code = item.get("key"), item.get("code")
        match = _KEY.fullmatch(key) if isinstance(key, str) else None
        if not match or match[1] or key in seen:
            raise ValueError("key")
        seen.add(key)
        copy_only = item.get("copy_only", False)
        if not isinstance(copy_only, bool) or not isinstance(code, str) or not code.strip():
            raise ValueError("code")
        size = len(code.encode("utf-8"))
        if size > MAX_CODE_BYTES:
            raise DraftLimit
        # Old exams and retired tasks are viewable in the profile only.
        if match[3]:
            copy_only = True
        elif match[4]:
            try:
                get_problem(match[4])
            except KeyError:
                copy_only = True
            else:
                key = "practice:draft:" + canonical_id(match[4])
        batch.append((key, code, size, copy_only))

    init_store()
    with _LOCK, _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _access(conn, session, None)
        versions = {}
        last_copy = {}
        count = total = added = copies = same = 0
        for row in conn.execute("SELECT slot, copy, code, size FROM student_drafts WHERE student_id=?", (owner,)):
            slot = row["slot"]
            versions.setdefault(slot, set()).add(row["code"])
            last_copy[slot] = max(last_copy.get(slot, 0), row["copy"])
            count += 1
            total += row["size"]
        now = time.time()
        for slot, code, size, copy_only in batch:
            existing = versions.setdefault(slot, set())
            if code in existing:
                same += 1
                continue
            # A cleared editor (NULL) is also an intentional current version.
            copy = last_copy.get(slot, 0) + 1 if existing or copy_only else 0
            if count >= MAX_ROWS or total + size > MAX_TOTAL_BYTES or copy > 999999:
                raise DraftLimit
            conn.execute("""INSERT INTO student_drafts(student_id, slot, copy, revision, code, size, updated)
                         VALUES (?,?,?,?,?,?,?)""", (owner, slot, copy, secrets.token_hex(12), code, size, now))
            existing.add(code)
            last_copy[slot] = copy
            count += 1
            total += size
            if copy:
                copies += 1
            else:
                added += 1
        conn.execute("INSERT OR IGNORE INTO draft_recoveries(student_id, completed_at) VALUES (?,?)", (owner, now))
    return {"drafts_recovered": True, "added": added, "copies": copies, "same": same}


def save_draft(session: dict, payload: dict) -> tuple[dict, int]:
    owner = session["student_id"]
    if not isinstance(payload, dict) or payload.get("student_id") != owner:
        raise PermissionError
    parsed = _parse(payload.get("key"))
    slot, copy, _, _ = parsed
    revision = payload.get("revision")
    code = payload["code"]
    if not isinstance(revision, str) or not re.fullmatch(r"(?:[a-f0-9]{24})?", revision):
        raise ValueError("revision")
    if (code is not None and not isinstance(code, str)) or (copy and code is None):
        raise ValueError("code")
    size = len((code or "").encode("utf-8"))
    if size > MAX_CODE_BYTES:
        raise DraftLimit
    init_store()
    with _LOCK, _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _access(conn, session, parsed)
        row = conn.execute("SELECT * FROM student_drafts WHERE student_id=? AND slot=? AND copy=?",
                           (owner, slot, copy)).fetchone()
        if row and row["code"] == code:
            return {"draft": _item(row)}, 200  # Lost response or an identical edit on two devices.
        conflict = row and (copy or row["revision"] != revision)
        if conflict:
            # Never replace the winner. Persist the other text once, even if
            # the browser closes before the pupil sees the version chooser.
            reply = {"draft": _item(row)}
            if code is None:
                return reply, 409
            prior = conn.execute("""SELECT * FROM student_drafts WHERE student_id=? AND slot=?
                                  AND copy>0 AND code=? LIMIT 1""", (owner, slot, code)).fetchone()
            if prior:
                return {**reply, "copy": _item(prior)}, 409
            copy = conn.execute("""SELECT COALESCE(MAX(copy),0)+1 FROM student_drafts
                                   WHERE student_id=? AND slot=?""", (owner, slot)).fetchone()[0]
            if copy > 999999:
                raise DraftLimit
        count, total = conn.execute("SELECT count(*), COALESCE(sum(size),0) FROM student_drafts WHERE student_id=?",
                                    (owner,)).fetchone()
        replacing = row is not None and not conflict
        if ((not replacing and count >= MAX_ROWS)
                or total + size - (row["size"] if replacing else 0) > MAX_TOTAL_BYTES):
            raise DraftLimit
        rev = secrets.token_hex(12)
        conn.execute("""INSERT INTO student_drafts(student_id, slot, copy, revision, code, size, updated)
            VALUES (?,?,?,?,?,?,?) ON CONFLICT(student_id, slot, copy) DO UPDATE SET
            revision=excluded.revision, code=excluded.code, size=excluded.size, updated=excluded.updated""",
            (owner, slot, copy, rev, code, size, time.time()))
        item = _item({"slot": slot, "copy": copy, "revision": rev, "code": code})
        if conflict:
            return {**reply, "copy": item}, 409
        return {"draft": item}, 200
