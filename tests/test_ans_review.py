# -*- coding: utf-8 -*-
"""The grade response queues the server ans review and the routes return it.

checker.ans_review is not part of this repository. The test installs a stand-in
with the same entry points the server module uses: queue_attempt, read_review,
save_review, review_token_ok.
"""

import json
import os
import sys
import tempfile
import threading
import time
import types
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

os.environ["CHECKER_ENV"] = "test"
os.environ["CHECKER_RUNNER"] = "local"
os.environ.setdefault("TEACHER_PIN", "test-teacher-pin")

from checker.store import reset_ready

_REVIEW = "Сверь ввод: оба числа стоят в одной строке."
_TOKEN = "test-ans-token"


class _Ans:
    def __init__(self):
        self.rows = {}
        self.calls = []
        self.background_started = threading.Event()
        self.background_finished = threading.Event()

    def queue_attempt(self, attempt_id, student_id, problem, code, result_dict, attempt_no):
        self.calls.append(
            {
                "attempt_id": attempt_id,
                "student_id": student_id,
                "problem_id": getattr(problem, "id", ""),
                "status": result_dict.get("status"),
                "attempt_no": attempt_no,
            }
        )
        if result_dict.get("status") == "ok":
            return None

        def _later():
            self.background_started.set()
            time.sleep(8)
            self.background_finished.set()

        threading.Thread(target=_later, daemon=True).start()
        text = _REVIEW
        self.rows[int(attempt_id)] = {"student_id": str(student_id), "review": text}
        return {"state": "done", "review": text}

    def read_review(self, attempt_id, student_id):
        row = self.rows.get(int(attempt_id))
        if row is None or row["student_id"] != str(student_id or ""):
            return {"state": "none"}
        return {"state": "done", "review": row["review"]}

    def review_token_ok(self, header):
        return header == "Bearer " + _TOKEN

    def save_review(self, payload):
        if not isinstance(payload, dict):
            return 400, {"detail": "Некорректный запрос"}
        attempt_id = payload.get("attempt_id")
        review = payload.get("review")
        if not isinstance(attempt_id, int) or attempt_id not in self.rows:
            return 404, {"detail": "Попытка не найдена"}
        if not isinstance(review, str) or not review.strip():
            return 400, {"detail": "Некорректный запрос"}
        self.rows[attempt_id]["review"] = review.strip()
        return 200, {"ok": True}


def _install(ans: _Ans) -> None:
    module = types.ModuleType("checker.ans_review")
    module.queue_attempt = ans.queue_attempt
    module.read_review = ans.read_review
    module.save_review = ans.save_review
    module.review_token_ok = ans.review_token_ok
    sys.modules["checker.ans_review"] = module


class AnsReviewFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        cls.tmp.close()
        os.environ["CHECKER_DB"] = cls.tmp.name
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
        sys.modules.pop("checker.ans_review", None)
        reset_ready()
        os.environ.pop("CHECKER_DB", None)
        Path(cls.tmp.name).unlink(missing_ok=True)

    def setUp(self):
        self.ans = _Ans()
        _install(self.ans)

    def tearDown(self):
        sys.modules.pop("checker.ans_review", None)

    def _request(self, method, path, body=None, headers=None, cookie="", csrf=""):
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

    def _student(self, name):
        status, headers, data = self._request("POST", "/api/student/session", {"student": name})
        self.assertEqual(status, 200, data)
        return self._cookie(headers, "student"), data["csrf"]

    def test_grade_queues_review_without_waiting_for_it(self):
        cookie, csrf = self._student("Ans Student")
        started = time.monotonic()
        status, _, data = self._request(
            "POST",
            "/api/check",
            {"problem_id": "sum-two", "code": "print(1)\n"},
            cookie=cookie,
            csrf=csrf,
        )
        elapsed = time.monotonic() - started
        self.assertEqual(status, 200, data)
        self.assertLess(elapsed, 4)
        self.assertFalse(self.ans.background_finished.is_set())
        self.assertEqual(data["status"], "fail")
        self.assertTrue(data.get("explanation", {}).get("why") or data.get("explanation", {}).get("headline"))
        self.assertNotIn("Число на этом тесте другое", json.dumps(data.get("explanation"), ensure_ascii=False))
        attempt_id = data.get("attempt_id")
        self.assertIsInstance(attempt_id, int)
        self.assertEqual(len(self.ans.calls), 1)
        self.assertEqual(self.ans.calls[0]["attempt_id"], attempt_id)
        self.assertEqual(self.ans.calls[0]["problem_id"], "sum-two")
        self.assertEqual(data.get("ans_review"), {"state": "done", "review": _REVIEW})

        status, _, got = self._request(
            "GET",
            f"/api/ans/review?attempt_id={attempt_id}",
            cookie=cookie,
        )
        self.assertEqual(status, 200, got)
        self.assertEqual(got, {"state": "done", "review": _REVIEW})

        updated = "Наставник: прочитай оба числа из одной строки."
        status, _, saved = self._request(
            "POST",
            "/api/ans/review",
            {"attempt_id": attempt_id, "review": updated},
            headers={"Authorization": "Bearer " + _TOKEN},
        )
        self.assertEqual(status, 200, saved)
        self.assertEqual(saved, {"ok": True})
        status, _, got = self._request(
            "GET",
            f"/api/ans/review?attempt_id={attempt_id}",
            cookie=cookie,
        )
        self.assertEqual(got["review"], updated)

        status, _, denied = self._request(
            "POST",
            "/api/ans/review",
            {"attempt_id": attempt_id, "review": "чужой текст"},
            headers={"Authorization": "Bearer wrong"},
        )
        self.assertEqual(status, 403, denied)
        status, _, got = self._request(
            "GET",
            f"/api/ans/review?attempt_id={attempt_id}",
            cookie=cookie,
        )
        self.assertEqual(got["review"], updated)

    def test_check_still_returns_the_automatic_explanation_without_the_module(self):
        sys.modules.pop("checker.ans_review", None)
        cookie, csrf = self._student("No Ans")
        status, _, data = self._request(
            "POST",
            "/api/check",
            {"problem_id": "sum-two", "code": "print(0)\n"},
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["status"], "fail")
        self.assertTrue(data.get("explanation"))
        self.assertNotIn("ans_review", data)
        self.assertIsInstance(data.get("attempt_id"), int)
        self.assertEqual(self.ans.calls, [])
        status, _, got = self._request(
            "GET",
            f"/api/ans/review?attempt_id={data['attempt_id']}",
            cookie=cookie,
        )
        self.assertEqual(status, 200)
        self.assertEqual(got, {"state": "none"})

    def test_page_still_polls_for_the_review(self):
        js = Path("web/app.js").read_text(encoding="utf-8")
        app = Path("app.py").read_text(encoding="utf-8")
        self.assertIn("function showAnsReview", js)
        self.assertIn("function watchAnsReview", js)
        self.assertIn("/api/ans/review?attempt_id=", js)
        self.assertIn("queue_attempt", app)
        self.assertIn('path == "/api/ans/review"', app)
        self.assertNotIn("add_ans_review", app)
        self.assertFalse((Path("checker") / "ans_review.py").exists())


if __name__ == "__main__":
    unittest.main()
