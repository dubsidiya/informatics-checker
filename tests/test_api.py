# -*- coding: utf-8 -*-
import json
import os
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

os.environ["CHECKER_ENV"] = "test"
os.environ["CHECKER_RUNNER"] = "local"
os.environ.setdefault("TEACHER_PIN", "test-teacher-pin")

from checker.store import record_attempt, reset_ready


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        cls.tmp.close()
        os.environ["CHECKER_DB"] = cls.tmp.name
        reset_ready()
        from app import Handler, _teacher_pin

        cls.pin = _teacher_pin()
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
        self.assertEqual(status, 200)
        cookie = self._cookie(headers, "student")
        self.assertTrue(cookie)
        return cookie, data["csrf"]

    def test_health(self):
        status, _, data = self._request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertTrue(data.get("ok"))

    def test_livez_readyz(self):
        status, _, data = self._request("GET", "/livez")
        self.assertEqual(status, 200)
        status, _, data = self._request("GET", "/readyz")
        self.assertEqual(status, 200)
        self.assertIn("counters", data)

    def test_problems_catalog(self):
        status, _, data = self._request("GET", "/api/problems")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(data), 30)
        self.assertIn("id", data[0])

    def test_head_unknown_is_404(self):
        status, _, _ = self._request("HEAD", "/no-such-page")
        self.assertEqual(status, 404)

    def test_check_requires_name(self):
        status, _, data = self._request(
            "POST",
            "/api/check",
            {"problem_id": "sum-two", "code": "print(1)"},
        )
        self.assertEqual(status, 401)
        self.assertIn("\u0438\u043c\u044f", data["detail"].lower())

    def test_check_accepts_correct_sum(self):
        cookie, csrf = self._student("Api User")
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
        self.assertTrue(data["explanation"]["next_step"].strip())
        self.assertIn("быстр", data["explanation"]["next_step"].lower())

    def test_playground_runs_code_and_reads_upload(self):
        status, _, data = self._request(
            "POST",
            "/api/playground",
            {
                "code": "print(open('anything.txt').read().strip())\n",
                "filename": "input.txt",
                "file": "hello",
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["stdout"].strip(), "hello")

    def test_playground_rejects_indirect_builtin_access(self):
        status, _, data = self._request(
            "POST",
            "/api/playground",
            {"code": "print(globals()['__builtins__']['open']('/etc/passwd').read())\n"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["status"], "forbidden")

    def test_progress_after_solve(self):
        cookie, csrf = self._student("Progress Katya")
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
        status, _, progress = self._request("GET", "/api/progress", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertIn("sum-two", progress.get("solved", []))

    def test_progress_ignores_query_name(self):
        cookie, csrf = self._student("Real Student")
        self._request(
            "POST",
            "/api/check",
            {
                "problem_id": "sum-two",
                "code": "a, b = map(int, input().split())\nprint(a + b)\n",
            },
            cookie=cookie,
            csrf=csrf,
        )
        status, _, progress = self._request("GET", f"/api/progress?student={quote('Other')}", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(progress["student"], "Real Student")

    def test_hidden_answer_not_in_http(self):
        cookie, csrf = self._student("Hidden User")
        status, _, data = self._request(
            "POST",
            "/api/check",
            {"problem_id": "ege17-271", "code": "print(2, -13)\n"},
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(status, 200)
        blob = json.dumps(data, ensure_ascii=False)
        self.assertNotIn("792 -587", blob)
        self.assertNotIn("-587", blob)

    def test_teacher_summary_needs_login(self):
        status, _, data = self._request("GET", "/api/teacher/summary")
        self.assertEqual(status, 401)

    def test_solution_unlocks_after_four_failures_and_logs_view(self):
        cookie, csrf = self._student("Solution Student")
        wrong = {"problem_id": "sum-two", "code": "print(0)"}
        last = None
        for _ in range(3):
            status, _, last = self._request("POST", "/api/check", wrong, cookie=cookie, csrf=csrf)
            self.assertEqual(status, 200)
            self.assertFalse(last.get("solution_available"))
            self.assertEqual(last.get("solution_unlock_after"), 4)
        status, _, last = self._request("POST", "/api/check", wrong, cookie=cookie, csrf=csrf)
        self.assertEqual(status, 200)
        self.assertEqual(last.get("failed_attempts"), 4)
        self.assertTrue(last.get("solution_available"))
        self.assertEqual(last.get("solution_unlock_after"), 4)
        status, _, view = self._request(
            "POST", "/api/solution/view", {"problem_id": "sum-two"}, cookie=cookie, csrf=csrf
        )
        self.assertEqual(status, 200)
        self.assertIn("annotated_code", view)
        self.assertTrue(view.get("steps"))
        self.assertEqual(view.get("unlock_after"), 4)
        raw = json.dumps(view, ensure_ascii=False)
        self.assertLess(raw.index('"steps"'), raw.index('"annotated_code"'))
        self.assertIn("map(int", view["code"])
        status, headers, login = self._request("POST", "/api/teacher/login", {"pin": self.pin})
        self.assertEqual(status, 200)
        teacher = self._cookie(headers, "teacher")
        status, _, summary = self._request("GET", "/api/teacher/summary", cookie=teacher)
        self.assertEqual(status, 200)
        self.assertTrue(any(item["student"] == "Solution Student" and item["problem_id"] == "sum-two" for item in summary["solution_views"]))

    def test_solution_is_locked_before_ten_failures(self):
        cookie, csrf = self._student("Early Solution Student")
        status, _, data = self._request(
            "POST", "/api/solution/view", {"problem_id": "sum-two"}, cookie=cookie, csrf=csrf
        )
        self.assertEqual(status, 403)
        self.assertEqual(data["failed_attempts"], 0)
        self.assertEqual(data["unlock_after"], 4)

    def test_teacher_login_and_export(self):
        record_attempt("Export User", "sum-two", "ok", 5, 5, "ok", "print(1)")
        status, headers, data = self._request("POST", "/api/teacher/login", {"pin": self.pin})
        self.assertEqual(status, 200)
        self.assertTrue(data.get("ok"))
        cookie = self._cookie(headers, "teacher")
        self.assertTrue(cookie)
        status, _, summary = self._request("GET", "/api/teacher/summary", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertGreaterEqual(summary["total_students"], 1)
        status, _, body = self._request(
            "POST",
            "/api/teacher/export.csv",
            {},
            cookie=cookie,
            csrf=data["csrf"],
        )
        self.assertEqual(status, 200)
        self.assertIn("Export User", body)

    def test_closed_practice_leaves_only_the_control(self):
        from checker.access import practice_flag_path, set_practice_open

        set_practice_open(False)
        try:
            status, headers, data = self._request("GET", "/")
            self.assertEqual(status, 302)
            location = ""
            for key, value in headers:
                if key.lower() == "location":
                    location = value
            self.assertEqual(location, "/control")
            status, _, _ = self._request("GET", "/playground")
            self.assertEqual(status, 302)
            status, _, page = self._request("GET", "/control")
            self.assertEqual(status, 200)
            self.assertIn("Контрольная", page)
            status, _, data = self._request("GET", "/api/site")
            self.assertEqual(status, 200)
            self.assertFalse(data["practice"])
            status, _, data = self._request("GET", "/api/problems")
            self.assertEqual(status, 403)
            cookie, csrf = self._student("Closed Practice")
            status, _, data = self._request(
                "POST", "/api/check", {"problem_id": "sum-two", "code": "print(1)"}, cookie=cookie, csrf=csrf
            )
            self.assertEqual(status, 403)
            status, _, data = self._request(
                "POST", "/api/solution/view", {"problem_id": "sum-two"}, cookie=cookie, csrf=csrf
            )
            self.assertEqual(status, 403)
            status, headers, login = self._request("POST", "/api/teacher/login", {"pin": self.pin})
            self.assertEqual(status, 200)
            teacher = self._cookie(headers, "teacher")
            status, _, data = self._request("GET", "/api/problems", cookie=teacher)
            self.assertEqual(status, 200)
            self.assertGreaterEqual(len(data), 1)
            status, _, data = self._request(
                "POST", "/api/teacher/practice", {"open": True}, cookie=teacher, csrf=login["csrf"]
            )
            self.assertEqual(status, 200)
            self.assertTrue(data["practice"])
            self.assertFalse(practice_flag_path().exists())
            status, _, data = self._request("GET", "/api/problems")
            self.assertEqual(status, 200)
        finally:
            set_practice_open(True)


if __name__ == "__main__":
    unittest.main()
