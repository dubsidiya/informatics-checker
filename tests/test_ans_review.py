"""Tests for ans mentor-review path (second-eng fix)."""
from __future__ import annotations

import inspect
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ["CHECKER_ENV"] = "test"
os.environ["CHECKER_RUNNER"] = "local"
os.environ.setdefault("TEACHER_PIN", "test-teacher-pin")

from checker.store import reset_ready


class StripSelfCheckTests(unittest.TestCase):
    def test_strips_labeled_self_check(self):
        from checker.ans_review import strip_self_check

        raw = (
            "В условии нужна сумма, а у тебя минус.\n\n"
            "Вопрос для самопроверки: что изменится, если взять другие числа?"
        )
        out = strip_self_check(raw)
        self.assertNotIn("самопроверки", out.lower())
        self.assertIn("сумма", out)
        self.assertFalse(out.rstrip().endswith("?"))

    def test_strips_trailing_question_sentence(self):
        from checker.ans_review import strip_self_check

        raw = "Перед join нужна точка. Если бы в условии был пробел, что бы ты сделал?"
        out = strip_self_check(raw)
        self.assertEqual(out, "Перед join нужна точка.")

    def test_keeps_plain_review(self):
        from checker.ans_review import strip_self_check

        raw = "Посмотри на знак: в условии сложение, а в коде вычитание."
        self.assertEqual(strip_self_check(raw), raw)


class SaveReviewStripsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        os.environ["CHECKER_DB"] = self.tmp.name
        # Disable webhook for these tests.
        for key in ("ANS_WEBHOOK_URL", "ANS_WEBHOOK_SECRET", "ANS_REVIEW_TOKEN"):
            os.environ.pop(key, None)
        reset_ready()
        from checker import ans_review

        self.ans = ans_review
        self.ans.ensure_table()
        now = time.time()
        with self.ans._LOCK:
            conn = self.ans._connect()
            conn.execute(
                "INSERT INTO ans_reviews (attempt_id, student_id, problem_id, state, review, created, updated) "
                "VALUES (?, ?, ?, 'pending', '', ?, ?)",
                (42, "stu-1", "sum-two", now, now),
            )
            conn.commit()

    def tearDown(self):
        reset_ready()
        os.environ.pop("CHECKER_DB", None)
        Path(self.tmp.name).unlink(missing_ok=True)
        for extra in (self.tmp.name + "-wal", self.tmp.name + "-shm"):
            Path(extra).unlink(missing_ok=True)

    def test_save_review_strips_self_check(self):
        status, body = self.ans.save_review(
            {
                "attempt_id": 42,
                "review": (
                    "В коде минус вместо плюса.\n\n"
                    "Вопрос для самопроверки: какой знак нужен в условии?"
                ),
            }
        )
        self.assertEqual(status, 200)
        self.assertTrue(body.get("ok"))
        got = self.ans.read_review(42, "stu-1")
        self.assertEqual(got["state"], "done")
        self.assertNotIn("самопроверки", got["review"].lower())
        self.assertIn("минус", got["review"])
        self.assertFalse(got["review"].rstrip().endswith("?"))

    def test_new_and_existing_reviews_never_return_the_reference_or_explicit_answer(self):
        from checker.problems import get_problem
        from checker.solutions import solution_source

        problem = get_problem("ege7-177")
        value = next(t.stdout.strip() for t in problem.tests if t.hidden)
        with self.ans._LOCK, self.ans._connect() as conn:
            conn.execute("UPDATE ans_reviews SET problem_id=?, state='done', review=? WHERE attempt_id=42",
                         (problem.id, solution_source(problem.id)))
        self.assertEqual(self.ans.read_review(42, "stu-1")["review"], problem.guide.start)
        status, _ = self.ans.save_review({"attempt_id": 42, "review": f"Ответ: **{value}**"})
        self.assertEqual(status, 200)
        self.assertEqual(self.ans.read_review(42, "stu-1")["review"], problem.guide.start)
        self.assertEqual(self.ans.read_review(42, "stu-2"), {"state": "none"})
        for invalid in (True, 2**63):
            self.assertEqual(self.ans.save_review({"attempt_id": invalid, "review": "Текст"})[0], 400)

    def test_standalone_pair_stays_private_when_the_review_joins_sentences(self):
        from checker.problems import get_problem

        problem = get_problem("ege17-410")
        value = next(t.stdout.strip() for t in problem.tests if t.hidden)
        review = f"Сначала сравни числа.\n> {value}\nПроверь условия."
        with self.ans._LOCK, self.ans._connect() as conn:
            conn.execute("UPDATE ans_reviews SET problem_id=?, state='done', review=? WHERE attempt_id=42",
                         (problem.id, review))
        self.assertEqual(self.ans.read_review(42, "stu-1")["review"], problem.guide.start)
        self.assertEqual(self.ans.save_review({"attempt_id": 42, "review": review})[0], 200)
        self.assertEqual(self.ans.read_review(42, "stu-1")["review"], problem.guide.start)
        useful = "Выпиши все подходящие пары на маленьком примере из четырёх чисел."
        self.assertEqual(self.ans.save_review({"attempt_id": 42, "review": useful})[0], 200)
        self.assertEqual(self.ans.read_review(42, "stu-1")["review"], useful)

    def test_read_review_strips_already_stored(self):
        # Simulate an old row that still has a self-check question.
        with self.ans._LOCK:
            conn = self.ans._connect()
            conn.execute(
                "UPDATE ans_reviews SET state='done', review=?, updated=? WHERE attempt_id=?",
                (
                    "Текст разбора.\n\nВопрос для самопроверки: что не так?",
                    time.time(),
                    42,
                ),
            )
            conn.commit()
        got = self.ans.read_review(42, "stu-1")
        self.assertEqual(got["state"], "done")
        self.assertNotIn("самопроверки", got["review"].lower())


class QueueAttemptNoLocalShortcutTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        os.environ["CHECKER_DB"] = self.tmp.name
        os.environ["ANS_WEBHOOK_URL"] = "http://127.0.0.1:9/webhook-should-not-matter"
        os.environ["ANS_WEBHOOK_SECRET"] = "secret"
        os.environ["ANS_REVIEW_TOKEN"] = "token"
        reset_ready()
        from checker import ans_review

        self.ans = ans_review
        self.ans.ensure_table()

    def tearDown(self):
        reset_ready()
        for key in ("CHECKER_DB", "ANS_WEBHOOK_URL", "ANS_WEBHOOK_SECRET", "ANS_REVIEW_TOKEN"):
            os.environ.pop(key, None)
        Path(self.tmp.name).unlink(missing_ok=True)
        for extra in (self.tmp.name + "-wal", self.tmp.name + "-shm"):
            Path(extra).unlink(missing_ok=True)

    def test_queue_source_has_no_local_shortcuts(self):
        source = inspect.getsource(self.ans.queue_attempt)
        self.assertNotIn("find_cached_review", source)
        self.assertNotIn("familiar_kind", source)
        self.assertNotIn("familiar_review_text", source)

    def test_familiar_mistake_still_queued_not_done_locally(self):
        class FakeProblem:
            id = "sum-two"
            title = "Сумма двух"
            statement = "Найди сумму"
            topic = "арифметика"
            input_format = ""
            output_format = ""
            examples = []
            files = []

        result = {
            "status": "fail",
            "message": "неверно",
            "passed": 0,
            "total": 1,
            "tests": [],
            "explanation": {"headline": "Вычитание вместо сложения", "what": "", "why": "", "how": ""},
        }
        code = "a, b = map(int, input().split())\nprint(a - b)\n"

        delivered = []

        def fake_deliver(attempt_id, payload):
            delivered.append((attempt_id, payload))
            self.ans._set_state(attempt_id, "sent")

        with mock.patch.object(self.ans, "_deliver", side_effect=fake_deliver):
            out = self.ans.queue_attempt(7, "stu-1", FakeProblem(), code, result, 1)

        self.assertIsNone(out)  # no instant local review
        # Allow the thread... we patched _deliver so it runs in-thread target; Thread still starts.
        # Wait briefly for daemon thread.
        deadline = time.time() + 2
        while time.time() < deadline and not delivered:
            time.sleep(0.05)
        self.assertTrue(delivered, "webhook deliver should be scheduled even for familiar mistake")
        got = self.ans.read_review(7, "stu-1")
        self.assertIn(got["state"], ("pending", "sent"))
        self.assertNotEqual(got.get("state"), "done")


class AnsReviewApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import threading
        from http.server import ThreadingHTTPServer

        cls.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        cls.tmp.close()
        os.environ["CHECKER_DB"] = cls.tmp.name
        for key in ("ANS_WEBHOOK_URL", "ANS_WEBHOOK_SECRET", "ANS_REVIEW_TOKEN"):
            os.environ.pop(key, None)
        reset_ready()
        from app import Handler

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        reset_ready()
        os.environ.pop("CHECKER_DB", None)
        Path(cls.tmp.name).unlink(missing_ok=True)
        for extra in (cls.tmp.name + "-wal", cls.tmp.name + "-shm"):
            Path(extra).unlink(missing_ok=True)

    def _request(self, method, path, body=None, headers=None, cookie="", csrf=""):
        from http.client import HTTPConnection

        conn = HTTPConnection("127.0.0.1", self.port, timeout=30)
        extra = dict(headers or {})
        payload = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            extra.setdefault("Content-Type", "application/json")
            extra["Content-Length"] = str(len(payload))
        if cookie:
            extra["Cookie"] = cookie
        if csrf:
            extra["X-CSRF-Token"] = csrf
        conn.request(method, path, body=payload, headers=extra)
        response = conn.getresponse()
        raw = response.read()
        conn.close()
        text = raw.decode("utf-8")
        try:
            data = json.loads(text) if text else {}
        except json.JSONDecodeError:
            data = text
        return response.status, response.getheaders(), data

    def _cookie(self, headers, name):
        for key, value in headers:
            if key.lower() == "set-cookie" and value.startswith(name + "="):
                return value.split(";", 1)[0]
        return ""

    def _student(self, name, password="review-pass"):
        status, headers, data = self._request(
            "POST", "/api/student/register", {"student": name, "password": password}
        )
        self.assertEqual(status, 200)
        return self._cookie(headers, "student"), data["csrf"]

    def test_review_requires_login_and_own_attempt(self):
        status, _, data = self._request("GET", "/api/ans/review?attempt_id=1")
        self.assertEqual(status, 401)

        cookie_a, csrf_a = self._student("АвторРазбора")
        status, _, checked = self._request(
            "POST",
            "/api/check",
            {"problem_id": "sum-two", "code": "print(1)\n"},
            cookie=cookie_a,
            csrf=csrf_a,
        )
        self.assertEqual(status, 200)
        self.assertNotEqual(checked.get("status"), "ok")
        attempt_id = checked.get("attempt_id")
        self.assertTrue(attempt_id)

        status, _, own = self._request(
            "GET", f"/api/ans/review?attempt_id={attempt_id}", cookie=cookie_a
        )
        self.assertEqual(status, 200)
        self.assertEqual(own.get("state"), "none")

        cookie_b, _ = self._student("ЧужойРазбор")
        status, _, other = self._request(
            "GET", f"/api/ans/review?attempt_id={attempt_id}", cookie=cookie_b
        )
        self.assertEqual(status, 200)
        self.assertEqual(other.get("state"), "none")
        self.assertNotIn("review", other)

    def test_review_post_requires_token(self):
        status, _, data = self._request(
            "POST",
            "/api/ans/review",
            {"attempt_id": 1, "review": "текст"},
        )
        self.assertEqual(status, 403)
        self.assertIn("detail", data)

    def test_check_works_without_ans_env(self):
        cookie, csrf = self._student("БезВебхука")
        status, _, data = self._request(
            "POST",
            "/api/check",
            {
                "problem_id": "sum-two",
                "code": "a, b = map(int, input().split())\nprint(a + b)\n",
            },
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["status"], "ok")
        self.assertTrue(data.get("attempt_id"))


if __name__ == "__main__":
    unittest.main()

