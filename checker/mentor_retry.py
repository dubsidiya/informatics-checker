"""One bounded retry when @ans accepted a request but never called back."""
from __future__ import annotations

import os
import sqlite3
import threading
import time
import urllib.error
import urllib.request

from checker.store import _LOCK, _connect

CALLBACK_GRACE = 65
REVIEW_LIFETIME = 8 * 60


def post(kind: str, item_id: int, body: bytes) -> bool:
    """Always use the configured destination and current credentials."""
    try:
        req = urllib.request.Request(
            os.environ["ANS_WEBHOOK_URL"].strip(), data=body, method="POST",
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + os.environ.get("ANS_WEBHOOK_SECRET", "").strip()},
        )
        with urllib.request.urlopen(req, timeout=20) as response:
            return 200 <= response.status < 300
    except urllib.error.HTTPError as exc:
        print(f"@ans {kind} {item_id} webhook HTTP {exc.code}", flush=True)
    except Exception as exc:
        print(f"@ans {kind} {item_id} webhook error {type(exc).__name__}", flush=True)
    return False


def _waiting(conn, kind, item_id):
    if kind == "review":
        sql = "SELECT 1 FROM ans_reviews WHERE attempt_id=? AND state='sent'"
    else:
        sql = "SELECT 1 FROM tutor_requests WHERE id=? AND state='pending'"
    return conn.execute(sql, (item_id,)).fetchone() is not None


def schedule(conn, kind: str, item_id: int, body: bytes, expires: float, *, accepted=True) -> None:
    """Caller holds the store lock. A fast callback may already have won."""
    due = time.time() + (CALLBACK_GRACE if accepted else 5)
    if due < expires and _waiting(conn, kind, item_id):
        conn.execute(
            "INSERT OR IGNORE INTO mentor_retries(kind,item_id,due,expires,body) VALUES(?,?,?,?,?)",
            (kind, item_id, due, expires, body),
        )


def retry_one() -> bool:
    """Claim before sending. Neither concurrent workers nor a restart can replay a claimed job."""
    with _LOCK, _connect() as conn:
        now = time.time()
        row = conn.execute(
            "SELECT kind,item_id,expires,body FROM mentor_retries WHERE due<=? ORDER BY due LIMIT 1",
            (now,),
        ).fetchone()
        if not row:
            return False
        kind, item_id, expires, body = row
        claimed = conn.execute(
            "DELETE FROM mentor_retries WHERE kind=? AND item_id=? AND due<=?", (kind, item_id, now)
        ).rowcount
        if not claimed or expires <= time.time() or not _waiting(conn, kind, item_id):
            return True
    # Never hold the journal lock while waiting for the network.
    accepted = post(kind, item_id, body)
    print(f"@ans {kind} {item_id} retry accepted={accepted}", flush=True)
    return True


def _worker() -> None:
    while True:
        try:
            if retry_one():
                continue
        except sqlite3.Error as exc:
            print(f"@ans retry database error {type(exc).__name__}", flush=True)
        time.sleep(1)


def start() -> None:
    """Fixed concurrency, independent of the number of open student tabs."""
    for _ in range(2):
        threading.Thread(target=_worker, name="mentor-retry", daemon=True).start()
