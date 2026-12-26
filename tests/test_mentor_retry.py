"""Accepted webhook without a callback, using a disposable journal and clock."""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from checker import ans_review, backup, mentor_retry, store, tutor_live
from checker.problems import get_problem


class RetryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, CHECKER_DB=str(Path(tmp.name) / "journal.db"),
                         CHECKER_ENV="test", CHECKER_RUNNER="local", TEACHER_PIN="test-pin",
                         ANS_WEBHOOK_URL="https://ans.invalid/hook", ANS_WEBHOOK_SECRET="test-secret",
                         ANS_REVIEW_TOKEN="test-token", ANS_TUTOR_TIMEOUT_SECONDS="135")
        env.start()
        self.addCleanup(env.stop)
        store.reset_ready()
        self.addCleanup(store.reset_ready)
        ans_review.ensure_table()
        self.now = time.time()
        clock = patch.object(mentor_retry, "time")
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.clock.time.return_value = self.now
        hook = patch("urllib.request.urlopen")
        self.post = hook.start()
        self.addCleanup(hook.stop)
        self.post.return_value.__enter__.return_value.status = 202
        with store._LOCK, store._connect() as conn:
            conn.execute("INSERT INTO ans_reviews VALUES(1,'pupil','ege25-313','pending','',?,?)",
                         (self.now, self.now))
        self.review = {"attempt_id": 1, "problem_id": "ege25-313", "code": "print(0)"}

    def count(self):
        with store._LOCK:
            return store._connect().execute("SELECT count(*) FROM mentor_retries").fetchone()[0]

    def tutor(self):
        rid = store.create_tutor_request(student="Trial", student_id="pupil", problem_id="ege25-313",
                                         action="why_fail", hint_level=1, failed_attempts=1,
                                         sees=[], fallback_reply="Сверь формат вывода.")
        tutor_live._deliver(rid, {"kind": "tutor_ask", "request_id": rid})
        return rid

    def test_sent_without_callback_survives_restart_and_retries_only_once(self):
        ans_review._deliver(1, self.review)
        self.assertEqual(ans_review.read_review(1, "pupil"), {"state": "sent"})
        self.assertEqual(self.count(), 1)
        store.reset_ready()
        store.init_store()
        self.clock.time.return_value = self.now + 64
        self.assertFalse(mentor_retry.retry_one())
        self.clock.time.return_value = self.now + 65
        with ThreadPoolExecutor(6) as pool:
            self.assertEqual(sum(pool.map(lambda _: mentor_retry.retry_one(), range(12))), 1)
        self.clock.time.return_value += 100
        self.assertFalse(mentor_retry.retry_one())
        self.assertEqual(self.post.call_count, 2)
        first, retry = [call.args[0] for call in self.post.call_args_list]
        self.assertEqual(json.loads(first.data), self.review)
        self.assertEqual((retry.full_url, retry.data, retry.headers), (first.full_url, first.data, first.headers))
        self.assertNotIn(b"test-secret", retry.data)
        self.assertEqual(self.count(), 0)
        for text in ("Проверь второй столбец.", "Другой текст."):
            self.assertEqual(ans_review.save_review({"attempt_id": 1, "review": text})[0], 200)
        self.assertEqual(ans_review.read_review(1, "pupil")["review"], "Проверь второй столбец.")
        self.assertEqual(ans_review.read_review(1, "other"), {"state": "none"})

    def test_fast_callback_before_http_response_and_duplicate_queue(self):
        response = self.post.return_value
        def finish(*args, **kwargs):
            ans_review.save_review({"attempt_id": 1, "review": "Сравни остаток и частное."})
            return response
        self.post.side_effect = finish
        ans_review._deliver(1, self.review)
        self.assertEqual(self.count(), 0)
        self.assertEqual(ans_review.read_review(1, "pupil")["state"], "done")
        with patch("checker.ans_review.threading.Thread") as thread:
            ans_review.queue_attempt(1, "pupil", get_problem("ege25-313"), "print(0)", {"status": "fail"}, 1)
            thread.assert_not_called()

    def test_callback_cancels_only_its_own_job_even_if_ids_match(self):
        ans_review._deliver(1, self.review)
        rid = self.tutor()
        self.assertEqual(rid, 1)
        self.assertEqual(self.count(), 2)
        ans_review.save_review({"attempt_id": 1, "review": "Сравни остаток и частное."})
        self.assertEqual(self.count(), 1)
        self.clock.time.return_value += 66
        self.assertTrue(mentor_retry.retry_one())
        self.assertEqual(self.post.call_args_list[1].args[0].data, self.post.call_args_list[2].args[0].data)
        self.assertEqual(self.post.call_count, 3)
        for reply in ("Проверь деление.", "Поздний ответ."):
            tutor_live.save_tutor_reply({"request_id": rid, "reply": reply})
        self.assertEqual(tutor_live.read_tutor_request(rid, "pupil")["reply"], "Проверь деление.")

    def test_timeout_removal_and_completed_tutor_do_not_send(self):
        ans_review._deliver(1, self.review)
        rid = self.tutor()
        store.fallback_tutor_request(rid)
        self.assertEqual(self.count(), 1)
        self.clock.time.return_value += 481
        self.assertTrue(mentor_retry.retry_one())
        self.assertEqual(self.post.call_count, 2)
        self.assertEqual(self.count(), 0)
        with patch.dict(os.environ, ANS_TUTOR_TIMEOUT_SECONDS="0"):
            rid = self.tutor()
            self.assertEqual(tutor_live.read_tutor_request(rid, "pupil")["source"], "local")
            self.assertEqual(self.count(), 0)

    def test_deleted_request_is_not_sent(self):
        ans_review._deliver(1, self.review)
        with store._LOCK, store._connect() as conn:
            conn.execute("DELETE FROM ans_reviews")
        self.clock.time.return_value += 66
        self.assertTrue(mentor_retry.retry_one())
        self.assertEqual(self.post.call_count, 1)
        self.assertEqual(self.count(), 0)

    def test_journal_backup_excludes_work_queue_and_restore_never_resends(self):
        body = b"private-test-draft-for-mentor-only"
        self.tutor()
        with store._LOCK, store._connect() as conn:
            conn.execute("UPDATE mentor_retries SET body=?", (body,))
        path = store.db_path().with_name("copy.sqlite")
        backup.sqlite_backup(path)
        self.assertNotIn(body, path.read_bytes())
        self.assertEqual(self.count(), 1)
        # An operational snapshot may still have a live job.
        with closing(sqlite3.connect(path)) as snapshot, snapshot:
            snapshot.execute("INSERT INTO mentor_retries VALUES('tutor',1,0,?,?)", (self.now + 60, body))
        backup.restore_sqlite(path)
        self.assertEqual(self.count(), 0)
        self.assertFalse(mentor_retry.retry_one())
        self.assertEqual(self.post.call_count, 1)

    def test_failed_resend_does_not_loop_or_block_late_callback(self):
        ans_review._deliver(1, self.review)
        self.post.side_effect = TimeoutError
        self.clock.time.return_value += 66
        self.assertTrue(mentor_retry.retry_one())
        self.assertFalse(mentor_retry.retry_one())
        self.assertEqual(self.post.call_count, 2)
        ans_review.save_review({"attempt_id": 1, "review": "Проверь результат деления."})
        self.assertEqual(ans_review.read_review(1, "pupil")["state"], "done")

    def test_tutor_transport_failure_retries_early_but_only_once(self):
        self.post.side_effect = TimeoutError
        self.tutor()
        self.clock.time.return_value += 5
        self.assertTrue(mentor_retry.retry_one())
        self.assertFalse(mentor_retry.retry_one())
        self.assertEqual(self.post.call_count, 2)
