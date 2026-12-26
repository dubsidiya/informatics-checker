# -*- coding: utf-8 -*-
import gzip
import json
import os
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote
from unittest.mock import patch

os.environ["CHECKER_ENV"] = "test"
os.environ["CHECKER_RUNNER"] = "local"
os.environ.setdefault("TEACHER_PIN", "test-teacher-pin")

from checker.store import record_attempt, reset_ready


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # A classroom also owns its practice flag next to the database.
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        env = patch.dict(os.environ, CHECKER_DB=str(Path(cls.tmp.name) / "test.db"))
        env.start()
        cls.addClassCleanup(env.stop)
        reset_ready()
        from app import Handler, _teacher_pin
        from checker.http_security import RateLimiter

        # This server exercises several teacher logins in quick succession.
        # Keep the real limits, scoped to this temporary classroom.
        limiter = patch("app._RATE", RateLimiter())
        limiter.start()
        cls.addClassCleanup(limiter.stop)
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

    def _request(self, method, path, body=None, headers=None, cookie="", csrf=""):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=30)
        extra = dict(headers or {})
        payload = None
        if body is not None:
            payload = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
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

    def _student(self, name, password="test-pass"):
        status, headers, data = self._request(
            "POST", "/api/student/register", {"student": name, "password": password}
        )
        if status != 200:
            status, headers, data = self._request(
                "POST", "/api/student/login", {"student": name, "password": password}
            )
        self.assertEqual(status, 200)
        cookie = self._cookie(headers, "student")
        self.assertTrue(cookie)
        return cookie, data["csrf"]

    def test_health(self):
        status, _, data = self._request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertTrue(data.get("ok"))
        self.assertTrue(data.get("version"))
        self.assertTrue(data.get("deployed_at"))
        self.assertIn("МСК", data.get("deployed_at_msk", ""))

    def test_https_proxy_keeps_login_secure_and_rejects_plaintext_origins(self):
        from dataclasses import replace
        from checker.config import get_config
        from checker.http_security import RateLimiter

        origin = "https://checker.test"
        config = replace(get_config(), public_origin=origin)
        proxy = {"Host": "checker.test", "X-Forwarded-Proto": "https"}
        with patch("app.get_config", return_value=config), patch("app._RATE", RateLimiter()):
            for key, value in (("Origin", "http://checker.test"), ("Referer", "http://checker.test/control")):
                status, _, _ = self._request("POST", "/api/student/logout", {}, headers={**proxy, key: value})
                self.assertEqual(status, 403)
            for role, action, body in (
                ("student", "register", {"student": "HTTPS Ученик", "password": "test-pass"}),
                ("teacher", "login", {"pin": self.pin}),
            ):
                status, headers, _ = self._request(
                    "POST", f"/api/{role}/{action}", body, headers={**proxy, "Origin": origin}
                )
                self.assertEqual(status, 200)
                cookies = {v.split("=", 1)[0]: v for k, v in headers if k.lower() == "set-cookie"}
                self.assertIn("HttpOnly", cookies[role])
                self.assertNotIn("HttpOnly", cookies[role + "_csrf"])
                for name in (role, role + "_csrf"):
                    self.assertIn("Secure", cookies[name].split("; "))

    def test_local_http_login_does_not_require_tls(self):
        from dataclasses import replace
        from checker.config import get_config

        host = f"127.0.0.1:{self.port}"
        with patch("app.get_config", return_value=replace(get_config(), public_origin="")):
            status, headers, _ = self._request(
                "POST", "/api/student/register", {"student": "HTTP Ученик", "password": "test-pass"},
                headers={"Origin": "http://" + host, "X-Forwarded-Proto": "https"},
            )
        self.assertEqual(status, 200)
        self.assertTrue(self._cookie(headers, "student"))
        for key, value in headers:
            if key.lower() == "set-cookie":
                self.assertNotIn("Secure", value.split("; "))

    def test_livez_readyz(self):
        status, _, data = self._request("GET", "/livez")
        self.assertEqual(status, 200)
        status, _, data = self._request("GET", "/readyz")
        self.assertEqual(status, 200)
        self.assertIn("counters", data)
        self.assertTrue(data.get("version"))
        self.assertIn("МСК", data.get("deployed_at_msk", ""))

    def test_version_endpoint_and_pages(self):
        status, _, data = self._request("GET", "/api/version")
        self.assertEqual(status, 200)
        self.assertTrue(data.get("version"))
        self.assertTrue(data.get("deployed_at"))
        self.assertIn("МСК", data.get("deployed_at_msk", ""))
        line = f"Версия {data['version']} · выложена {data['deployed_at_msk']}"
        for path in ("/", "/control", "/teacher"):
            status, _, page = self._request("GET", path)
            self.assertEqual(status, 200)
            self.assertIn(line, page)
            self.assertNotIn("<!--APP_VERSION-->", page)

    def test_problems_catalog(self):
        status, _, data = self._request("GET", "/api/problems")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(data), 30)
        self.assertIn("id", data[0])

    def test_search_index_only_contains_published_statements_and_filenames(self):
        from checker.problems import distinct_problems
        url = "/api/problems?index=1"
        status, headers, data = self._request("GET", url)
        self.assertEqual(status, 200)
        self.assertEqual(dict(headers)["Cache-Control"], "no-store")
        self.assertEqual(data, {
            p.id: " ".join([p.statement] + [Path(path).name for path in p.files])
            for p in distinct_problems()
        })
        self.assertIn("Магазин.csv", data["ege3-153"])
        self.assertNotIn("-sample.txt", data["ege17-271"])
        with patch("app.practice_open", return_value=False):
            self.assertEqual(self._request("GET", url)[0], 403)

    def test_compressed_assets_and_browser_revalidation(self):
        def request(path, encoding="br, gzip", method="GET", **extra):
            conn = HTTPConnection("127.0.0.1", self.port, timeout=10)
            try:
                conn.request(method, path, headers={"Accept-Encoding": encoding, **extra})
                response = conn.getresponse()
                return response.status, dict(response.getheaders()), response.read()
            finally:
                conn.close()
        for path in ("/api/problems", "/api/topics", "/api/problems?index=1", "/static/app.js", "/vendor/codemirror/lib/codemirror.min.css"):
            status, headers, body = request(path)
            self.assertEqual(status, 200)
            self.assertEqual(headers["Vary"], "Accept-Encoding")
            self.assertEqual(headers["Content-Encoding"], "gzip")
            self.assertEqual(int(headers["Content-Length"]), len(body))
            _, plain_headers, plain = request(path, encoding="gzip;q=0, identity")
            self.assertNotIn("Content-Encoding", plain_headers)
            self.assertEqual(gzip.decompress(body), plain)
            self.assertLess(len(body), len(plain))
            _, head, empty = request(path, method="HEAD")
            self.assertEqual(head["Content-Length"], headers["Content-Length"])
            self.assertFalse(empty)
            if path.startswith("/api"):
                self.assertEqual(headers["Cache-Control"], "no-store")
                self.assertNotIn("ETag", headers)
            else:
                self.assertIn("no-cache", headers["Cache-Control"])
                self.assertNotEqual(headers["ETag"], plain_headers["ETag"])
                status, _, empty = request(path, **{"If-None-Match": headers["ETag"]})
                self.assertEqual(status, 304)
                self.assertFalse(empty)
        for path in ("/", "/teacher", "/control", "/playground", "/api/student/me"):
            _, headers, _ = request(path)
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertNotIn("ETag", headers)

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
        self.assertIn("аккаунт", data["detail"].lower())

    def test_ege8_single_character_filter_reaches_review(self):
        cookie, csrf = self._student("Letter filter")
        code = (
            "from itertools import product\n"
            "n = 0\n"
            "for word in product('ABCD', repeat=3):\n"
            "    s = ''.join(word)\n"
            "    if 'BC' not in s and ('A' not in s or 'AD' in s or 'DA' in s):\n"
            "        n += 1\n"
            "print(n)"
        )
        with patch("app.ans_review.queue_attempt") as queue:
            status, _, reply = self._request(
                "POST", "/api/check", {"problem_id": "ege8-32", "code": code},
                cookie=cookie, csrf=csrf,
            )
        self.assertEqual(status, 200, reply)
        self.assertEqual(reply["status"], "fail")
        queue.assert_called_once()
        attempt_id, _, problem, queued_code, _, _ = queue.call_args.args
        self.assertEqual((attempt_id, problem.id, queued_code), (reply["attempt_id"], "ege8-32", code))

    def test_check_retry_reuses_one_attempt_and_one_review_even_after_reopening_db(self):
        cookie, csrf = self._student("Check retry")
        body = {"problem_id": "sum-two", "code": "print(99)", "submission_id": "ab" * 16}

        def check(data):
            status, _, reply = self._request("POST", "/api/check", data, cookie=cookie, csrf=csrf)
            self.assertEqual(status, 200, reply)
            return reply

        with patch("app.ans_review.queue_attempt") as queue:
            original = check(body)
            self.assertEqual(original["submission_id"], body["submission_id"])
            self.assertFalse(original.get("replayed"))
            reset_ready()
            with patch("app.grade_solution") as grade, patch("app.add_mentor") as mentor:
                replay = check(body)
                self.assertTrue(replay.pop("replayed"))
                self.assertEqual(replay, original)
                grade.assert_not_called()
                mentor.assert_not_called()
            queue.assert_called_once()
            fresh = check(dict(body, submission_id="c" * 32))
            self.assertNotEqual(fresh["attempt_id"], original["attempt_id"])
            self.assertEqual(fresh["failed_attempts"], 2)
            self.assertEqual(check(body)["tries"], 2)
            self.assertEqual(queue.call_count, 2)

    def test_ip_help_stays_in_practice_and_is_absent_during_exam_or_control_replay(self):
        cookie, csrf = self._student("IP help")
        code = "from ipaddress import ip_network\nprint(ip_network('192.0.2.7/24'))"

        def post(path, payload):
            status, _, reply = self._request("POST", path, payload, cookie=cookie, csrf=csrf)
            self.assertEqual(status, 200, reply)
            return reply

        def no_help(data):
            self.assertFalse(data["practice_assist"])
            self.assertEqual(data["explanation"]["kind"], "assessment")
            self.assertNotIn("action", data["explanation"])
            self.assertNotIn("strict=False", str(data))
            self.assertFalse(data["hints"] or data["trace"])

        body = {"problem_id": "ege13-32", "code": code, "submission_id": "f" * 32}
        with patch("app.ans_review.queue_attempt") as queue:
            first = post("/api/check", body)
            self.assertEqual(first["explanation"]["action"], "ip_help")
            self.assertIn("strict=False", first["explanation"]["how"])
            self.assertNotIn("192.0.2.7", str(first))
            exam = post("/api/exam", {"action": "start", "topic": "ЕГЭ 13"})
            no_help(post("/api/check", {"problem_id": exam["problem_ids"][0], "exam_id": exam["id"], "code": code}))
            post("/api/exam", {"action": "leave", "exam_id": exam["id"]})
            post("/api/control/start", {})
            replay = post("/api/check", body)
            self.assertTrue(replay["replayed"])
            no_help(replay)
            queue.assert_called_once()

    def test_check_token_validates_owner_task_code_and_current_help_policy(self):
        cookie, csrf = self._student("Check owner")
        other, other_csrf = self._student("Check neighbour")
        body = {"problem_id": "sum-two", "code": "print(99)", "submission_id": "a" * 32}

        def check(data, expected):
            status, _, result = self._request("POST", "/api/check", data, cookie=cookie, csrf=csrf)
            self.assertEqual(status, expected, result)
            return result

        for key in ["", "xyz", "z" * 32, ["a"], None]:
            check(dict(body, submission_id=key), 400)
        original = check(body, 200)
        self.assertTrue(original["practice_assist"])
        for changes in ({"problem_id": "sum-1-n"}, {"code": "print(98)"}, {"exam_id": 1}):
            self.assertTrue(check(dict(body, **changes), 409)["submission_conflict"])
        status, _, own = self._request("POST", "/api/check", body, cookie=other, csrf=other_csrf)
        self.assertEqual(status, 200)
        self.assertNotEqual(own["attempt_id"], original["attempt_id"])
        self.assertEqual(own["failed_attempts"], 1)
        status, _, work = self._request("POST", "/api/control/start", {}, cookie=cookie, csrf=csrf)
        self.assertEqual(status, 200, work)
        denied = check(body, 200)
        self.assertTrue(denied["replayed"])
        self.assertFalse(denied["practice_assist"] or denied["hints"] or denied["trace"] or denied["solution_available"])
        self.assertEqual(denied["explanation"]["kind"], "assessment")
        self.assertEqual(denied["failed_attempts"], 1)
        locked = dict(body, submission_id="b" * 32)
        check(locked, 200)
        self._request("POST", "/api/control/grade", {"token": work["token"]}, cookie=cookie, csrf=csrf)
        self.assertTrue(check(body, 200)["practice_assist"])
        self.assertFalse(check(locked, 200)["practice_assist"])

    def test_only_a_refusal_before_grading_identifies_the_submission_as_not_started(self):
        from checker.runner import RunnerError
        cookie, csrf = self._student("Busy queue")
        body = {"problem_id": "sum-two", "code": "print(99)", "submission_id": "d" * 32}

        def send():
            return self._request("POST", "/api/check", body, cookie=cookie, csrf=csrf)

        with patch("app._gate") as gate, patch("app.grade_solution") as grade:
            gate.return_value.acquire.return_value = False
            status, _, busy = send()
            self.assertEqual(status, 503)
            self.assertIs(busy["not_started"], True)
            self.assertEqual(busy["submission_id"], body["submission_id"])
            grade.assert_not_called()
            gate.return_value.release.assert_not_called()
        with patch("app.grade_solution", side_effect=RunnerError("unavailable")):
            status, _, failed = send()
            self.assertEqual(status, 503)
            self.assertNotIn("not_started", failed)
        status, _, checked = send()
        self.assertEqual(status, 200, checked)
        self.assertEqual(checked["tries"], 1)
        self.assertEqual(send()[2]["attempt_id"], checked["attempt_id"])

    def test_parallel_retries_grade_once_and_allow_recovery_after_runner_failure(self):
        from concurrent.futures import ThreadPoolExecutor
        from checker.grade import grade_solution
        from checker.runner import RunnerError
        cookie, csrf = self._student("Parallel check")
        body = {"problem_id": "sum-two", "code": "print(99)", "submission_id": "3" * 32}
        entered, release = threading.Event(), threading.Event()

        def delayed(*args, **kwargs):
            entered.set()
            self.assertTrue(release.wait(10))
            return grade_solution(*args, **kwargs)

        def send():
            return self._request("POST", "/api/check", body, cookie=cookie, csrf=csrf)

        with patch("app.grade_solution", side_effect=RunnerError("unavailable")):
            self.assertEqual(send()[0], 503)
        with patch("app.grade_solution", side_effect=delayed) as grade, ThreadPoolExecutor(1) as pool:
            first = pool.submit(send)
            try:
                self.assertTrue(entered.wait(5))
                self.assertEqual(send()[0], 409)
            finally:
                release.set()
            status, _, result = first.result(timeout=10)
            self.assertEqual(status, 200, result)
            self.assertEqual(send()[2]["attempt_id"], result["attempt_id"])
            grade.assert_called_once()
        self.assertEqual(result["failed_attempts"], 1)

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
        status, _, error = self._request("POST", "/api/playground", [])
        self.assertEqual(status, 400)
        self.assertFalse(error["ok"])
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

    def test_practice_runs_are_not_attempts_and_compare_only_examples(self):
        cookie, _ = self._student("Пробный запуск")
        route = "/api/practice-run"

        def run(**overrides):
            payload = {"problem_id": "sum-two", "code": "print(sum(map(int,input().split())))", **overrides}
            status, _, reply = self._request("POST", route, payload, cookie=cookie)
            self.assertEqual(status, 200, reply)
            return reply

        before = self._request("GET", "/api/progress", cookie=cookie)[2]
        self.assertTrue(run(example=1, stdin="1 1")["matches"])
        self.assertTrue(run(example=0, code="print('5  '); print()")["matches"])
        wrong = run(example=0, code="print('51')")
        self.assertFalse(wrong["matches"])
        self.assertEqual(wrong["difference"], {"line": 1, "column": 2, "got": "1", "expected": ""})
        own = run(stdin="100 20")
        self.assertEqual(own["stdout"].strip(), "120")
        self.assertNotIn("matches", own)
        self.assertEqual(run(code="print(")["status"], "syntax")
        self.assertEqual(run(code="print(1/0)")["line"], 1)
        self.assertEqual(run(code="print(open('x').read())")["status"], "forbidden")
        self.assertEqual(self._request("GET", "/api/progress", cookie=cookie)[2], before)

    def test_practice_uses_example_fixture_or_full_attachments(self):
        payload = {"problem_id": "ege17-271", "code": "print(sum(map(int, open('17-271.txt'))))"}
        status, _, reply = self._request("POST", "/api/practice-run", {**payload, "example": 0})
        self.assertEqual(status, 200)
        self.assertEqual(reply["stdout"].strip(), "44")
        self.assertFalse(reply["matches"])
        _, _, full = self._request("POST", "/api/practice-run", payload)
        self.assertNotIn("matches", full)
        self.assertEqual(int(full["stdout"]), sum(map(int, Path("data/ege17/17-271.txt").read_text().split())))
        _, _, table = self._request("POST", "/api/practice-run", {
            "problem_id": "ege3-153", "code": "print(open('Магазин.csv').readline().strip())",
        })
        self.assertIn("Район;Адрес", table["stdout"])
        self.assertNotIn("matches", table)

    def test_practice_rejects_non_public_inputs_and_assessment_runs(self):
        route = "/api/practice-run"
        body = {"problem_id": "sum-two", "code": "print(2)"}
        cookie, _ = self._student("Доступ к примерам")
        with patch("app.run_student") as launch:
            for extra in ({"example": 2}, {"example": -1}, {"example": False}, {"example": 0.5},
                          {"file": "upload"}, {"problem_id": "ege17-243", "example": 0}):
                self.assertEqual(self._request("POST", route, {**body, **extra}, cookie=cookie)[0], 400)
            self.assertEqual(self._request("POST", route, body, headers={"X-Control-Token": "paper"})[0], 403)
            with patch("app.practice_open", return_value=False):
                self.assertEqual(self._request("POST", route, body)[0], 403)
            with patch("app._PLAY_GATE") as gate, patch("app.active_assessment", return_value=True):
                gate.acquire.side_effect = [False, True]
                status, _, reply = self._request("POST", route, body, cookie=cookie)
                self.assertEqual(status, 403)
                self.assertFalse(reply["practice_assist"])
                gate.release.assert_called_once_with()
            launch.assert_not_called()

    def test_debugger_rechecks_access_after_waiting_for_a_slot(self):
        from app import Handler
        from checker.debugger import DebugPool

        cookie, _ = self._student("Ожидание отладки")
        start = {"action": "start", "code": "print(7)", "prepare": True}
        pool = DebugPool()
        self.addCleanup(pool.close)
        with patch("app.debug_pool", pool):
            for token, test in (("", "app.practice_open"), ("test-paper", "app.control_editor_open")):
                with patch.object(pool, "slots") as slots, patch("checker.debugger._Session.launch") as launch:
                    slots.acquire.side_effect = [False, True]
                    with patch(test, side_effect=[True, False]):
                        status, _, reply = self._request("POST", "/api/debug", start,
                            headers={"X-Control-Token": token}, cookie=cookie)
                    self.assertEqual(status, 403, reply)
                    launch.assert_not_called()
                    slots.release.assert_called_once_with()
                    self.assertFalse(pool.sessions)
            with patch.object(pool, "slots") as slots, patch("checker.debugger._Session.launch") as launch:
                slots.acquire.side_effect = [False, True]
                with patch.object(Handler, "_student", side_effect=[{"student_id": "logged-out"}, None]):
                    status, _, reply = self._request("POST", "/api/debug", start, cookie=cookie)
                self.assertEqual(status, 403, reply)
                self.assertIn("Войди", reply["detail"])
                launch.assert_not_called()
                slots.release.assert_called_once_with()
                self.assertFalse(pool.sessions)
            status, _, ready = self._request("POST", "/api/debug", start, cookie=cookie)
            self.assertEqual(ready["status"], "ready", ready)
            with patch.object(pool, "slots") as slots, patch("checker.debugger._Session.exchange") as send:
                slots.acquire.side_effect = [False, True]
                with patch("app.practice_open", side_effect=[True, False]):
                    status, _, reply = self._request("POST", "/api/debug",
                        {"action": "continue", "session": ready["session"]}, cookie=cookie)
                self.assertEqual(status, 403, reply)
                send.assert_not_called()
                slots.release.assert_called_once_with()
                self.assertFalse(pool.sessions)

    def test_playground_rechecks_access_and_deadline_after_queueing(self):
        cookie, _ = self._student("Ожидание запуска")
        for token, test in (("", "app.practice_open"), ("test-paper", "app.control_editor_open")):
            with patch("app._PLAY_GATE") as gate, patch("app._playground_response") as run:
                gate.acquire.side_effect = [False, True]
                with patch(test, side_effect=[True, False]):
                    status, _, reply = self._request("POST", "/api/playground", {"code": "print(7)"},
                                                     headers={"X-Control-Token": token}, cookie=cookie)
                self.assertEqual(status, 403, reply)
                run.assert_not_called()
                gate.release.assert_called_once_with()
        with patch("app._PLAY_GATE") as gate, patch("app._playground_response") as run:
            gate.acquire.return_value = False
            status, _, reply = self._request("POST", "/api/playground", {"code": "print(9)"}, cookie=cookie)
            self.assertEqual(status, 503)
            self.assertIn("не запускалась", reply["detail"])
            run.assert_not_called()
            gate.release.assert_not_called()

    def test_playground_releases_runner_before_writing_result(self):
        from app import Handler

        gate = threading.BoundedSemaphore(1)
        original = Handler._send_json
        available = []

        def send(handler, *args, **kwargs):
            acquired = gate.acquire(blocking=False)
            available.append(acquired)
            if acquired:
                gate.release()
            return original(handler, *args, **kwargs)

        with patch("app._PLAY_GATE", gate), patch.object(Handler, "_send_json", send):
            status, _, result = self._request("POST", "/api/playground", {"code": "print(7)"})
        self.assertEqual(status, 200)
        self.assertEqual(result["stdout"], "7\n")
        self.assertEqual(available, [True])

    def test_playground_rejects_indirect_builtin_access(self):
        status, _, data = self._request(
            "POST",
            "/api/playground",
            {"code": "print(globals()['__builtins__']['open']('/etc/passwd').read())\n"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["status"], "forbidden")

    def test_debug_uses_public_file_and_owns_session(self):
        cookie, _ = self._student("Debug Student")
        body = {"action": "start", "problem_id": "ege17-271", "code": "print(len(open('17.txt').readlines()))"}
        status, _, first = self._request("POST", "/api/debug", body, cookie=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(first["status"], "paused")
        resume = {"action": "continue", "session": first["session"]}
        _, _, guest = self._request("POST", "/api/debug", resume)
        self.assertFalse(guest["ok"])
        _, _, done = self._request("POST", "/api/debug", resume, cookie=cookie)
        self.assertEqual(done["status"], "done")
        self.assertGreater(int(done["stdout"]), 0)
        self.assertNotIn("tests", done)
        self.assertNotIn("solution", done)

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
        self.assertEqual(data["tests"][0]["expected"].strip(), "2 -13")

    def test_primary_ege_file_answers_are_private_on_an_incorrect_submission(self):
        from checker.problems import get_problem

        cookie, csrf = self._student("File feedback")
        for pid in ("ege26-83", "ege27-66"):
            with self.subTest(pid=pid):
                status, _, result = self._request(
                    "POST", "/api/check", {"problem_id": pid, "code": "print(-1, -1)"},
                    cookie=cookie, csrf=csrf,
                )
                self.assertEqual(status, 200)
                self.assertEqual(result["status"], "fail")
                self.assertEqual(result["total"], 2)
                self.assertFalse(result["trace"])
                self.assertTrue(all(t["hidden"] and not t["expected"] for t in result["tests"]))
                for case in get_problem(pid).tests:
                    self.assertNotIn(case.stdout.strip(), json.dumps(result, ensure_ascii=False))

    def test_teacher_summary_needs_login(self):
        status, _, data = self._request("GET", "/api/teacher/summary")
        self.assertEqual(status, 401)

    def test_teacher_attempt_includes_the_public_task_only_on_detail(self):
        from checker.problems import all_problems, get_problem

        _, headers, _ = self._request("POST", "/api/teacher/login", {"pin": self.pin})
        teacher = self._cookie(headers, "teacher")
        archived = next(p.id for p in all_problems() if p.archived)
        for pid in ("sum-two", "ege17-410", archived, "missing-from-bank"):
            attempt_id = record_attempt("Review", pid, "fail", 0, 1, "Ошибка", "print(2)")
            query = f"student=Review&problem_id={pid}"
            for url in (f"/api/teacher/attempts/{attempt_id}", f"/api/teacher/latest?{query}"):
                self.assertEqual(self._request("GET", url)[0], 401)
                status, _, item = self._request("GET", url, cookie=teacher)
                self.assertEqual((status, item["code"]), (200, "print(2)"))
                if pid == "missing-from-bank":
                    self.assertIsNone(item["problem"])
                else:
                    self.assertEqual(item["problem"], get_problem(pid).public_dict(practice_assist=False))
                    self.assertNotIn("tests", item["problem"])
            _, _, history = self._request("GET", f"/api/teacher/attempts?{query}&brief=1", cookie=teacher)
            self.assertNotIn("problem", history[0])

    def test_discussion_is_only_visible_to_authenticated_teacher(self):
        from checker.http_security import RateLimiter
        student, csrf = self._student("Собеседование")
        code = "# Generated by ChatGPT\na, b = map(int, input().split())\nprint(a + b)"
        status, _, verdict = self._request("POST", "/api/check", {"problem_id": "sum-two", "code": code},
                                           cookie=student, csrf=csrf)
        self.assertEqual((status, verdict["status"]), (200, "ok"))
        self.assertNotIn("discussion", json.dumps(verdict))
        aid = verdict["attempt_id"]
        path = f"/api/teacher/attempts/{aid}"
        for endpoint in (path, "/api/teacher/summary"):
            self.assertEqual(self._request("GET", endpoint, cookie=student)[0], 401)
        with patch("app._RATE", RateLimiter()):
            _, headers, _ = self._request("POST", "/api/teacher/login", {"pin": self.pin})
        teacher = self._cookie(headers, "teacher")
        status, _, attempt = self._request("GET", path, cookie=teacher)
        self.assertEqual((status, attempt["code"], attempt["discussion"][0]["line"]), (200, code, 1))
        board = self._request("GET", "/api/teacher/summary", cookie=teacher)[2]
        self.assertIn(aid, [item["id"] for item in board["discussions"]])
        self.assertNotIn("ChatGPT", json.dumps(board["discussions"]))
        self.assertNotIn("discussion", json.dumps(self._request("GET", "/api/progress", cookie=student)[2]))

    def test_account_drafts_two_devices_conflict_reset_and_session_limits(self):
        path = "/api/student/drafts"
        name = "Черновики с телефона"
        first, csrf = self._student(name)
        phone, csrf2 = self._student(name)
        sid = self._request("GET", "/api/student/me", cookie=first)[2]["student_id"]
        key = "practice:draft:sum-two"

        def save(code, rev="", device=first, token=csrf):
            return self._request("POST", path, {"student_id": sid, "key": key, "revision": rev, "code": code},
                                 cookie=device, csrf=token)

        text = "  print('привет')\n"
        status, _, first_result = save(text)
        self.assertEqual(status, 200)
        draft = first_result["draft"]
        self.assertTrue(draft["revision"])
        self.assertEqual(save(text)[2], first_result)
        status, headers, body = self._request("GET", path, cookie=phone)
        self.assertEqual(status, 200)
        self.assertIn(("Cache-Control", "no-store"), headers)
        self.assertEqual(body["drafts"], [draft])
        newer = save("print(9)", draft["revision"], phone, csrf2)[2]["draft"]
        conflict = save("print(4)", draft["revision"])
        self.assertEqual(conflict[0], 409)
        self.assertEqual(conflict[2]["draft"], newer)
        self.assertEqual(conflict[2]["copy"]["code"], "print(4)")
        self.assertEqual(save("print(4)", draft["revision"])[2], conflict[2])
        self.assertEqual(len(self._request("GET", path, cookie=first)[2]["drafts"]), 2)
        cleared = save("", newer["revision"])[2]["draft"]
        self.assertEqual(cleared["code"], "")
        reset = save(None, cleared["revision"])[2]["draft"]
        self.assertIsNone(reset["code"])
        self.assertEqual(save("print(5)", "", phone, csrf2)[0], 409)
        self.assertEqual(self._request("GET", path + "?key=" + key, cookie=phone)[2]["drafts"], [reset])
        self.assertEqual(self._request("GET", "/api/student/attempts", cookie=first)[2]["attempts"], [])
        self.assertEqual(self._request("POST", "/api/student/logout?all=1", cookie=phone)[0], 403)
        self.assertEqual(self._request("POST", "/api/student/logout?all=1", cookie=phone, csrf=csrf2)[0], 200)
        for cookie in (first, phone):
            self.assertEqual(self._request("GET", path, cookie=cookie)[0], 401)
        sessions = [self._student(name)[0] for _ in range(5)]
        self.assertEqual(self._request("GET", path, cookie=sessions[0])[0], 401)
        for cookie in sessions[1:]:
            self.assertEqual(self._request("GET", path + "?key=" + key, cookie=cookie)[2]["drafts"], [reset])

    def test_account_drafts_recovery_is_atomic_private_and_persistent(self):
        path = "/api/student/drafts"
        name = "Код до перехода"
        cookie, csrf = self._student(name)
        other, other_csrf = self._student("Другая ученица")

        def me(device):
            return self._request("GET", "/api/student/me", cookie=device)[2]

        sid = me(cookie)["student_id"]
        rows = [{"key": "playground", "code": "print(2)"},
                {"key": "practice:draft:sum-two", "code": "отличается"},
                {"key": "exam:315:draft:sum-two", "code": "print(3)"},
                {"key": "practice:draft:sum-1-n", "code": "print(4)", "copy_only": True}]

        def recover(drafts=rows, device=cookie, token=csrf):
            return self._request("POST", path + "/recover", {"student_id": sid, "drafts": drafts},
                                 cookie=device, csrf=token)

        self.assertEqual(recover(device="", token="")[0], 401)
        self.assertEqual(recover(token="")[0], 403)
        self.assertEqual(recover(device=other, token=other_csrf)[0], 403)
        for bad in ([], [rows[0], rows[0]], [{"key": "playground", "code": " "}],
                    [{"key": "practice:result:sum-two", "code": "pass"}],
                    [{"key": "recovered:2:playground", "code": "pass"}]):
            self.assertEqual(recover(bad)[0], 400)
        with patch("checker.drafts.MAX_TOTAL_BYTES", 10):
            self.assertEqual(recover()[0], 413)
        self.assertFalse(me(cookie)["drafts_recovered"])
        self.assertEqual(self._request("GET", path, cookie=cookie)[2]["drafts"], [])

        # A previous reset stays in force even if the submitting device has no local copy.
        reset = {"student_id": sid, "key": rows[1]["key"], "code": None, "revision": ""}
        self.assertEqual(self._request("POST", path, reset, cookie=cookie, csrf=csrf)[0], 200)
        status, _, receipt = recover()
        self.assertEqual(status, 200)
        self.assertEqual(receipt, {"student_id": sid, "added": 1, "copies": 3, "same": 0, "drafts_recovered": True})
        phone, phone_csrf = self._student(name)
        self.assertTrue(me(phone)["drafts_recovered"])
        self.assertFalse(me(other)["drafts_recovered"])
        self.assertEqual(recover(device=phone, token=phone_csrf)[2]["same"], 4)
        result = self._request("GET", path, cookie=phone)[2]
        self.assertTrue(result["drafts_recovered"])
        self.assertEqual({r["key"]: r["code"] for r in result["drafts"]}, {
            "playground": "print(2)", "practice:draft:sum-two": None,
            "recovered:1:practice:draft:sum-two": "отличается",
            "recovered:1:exam:315:draft:sum-two": "print(3)",
            "recovered:1:practice:draft:sum-1-n": "print(4)",
        })
        self.assertEqual(self._request("GET", path, cookie=other)[2]["drafts"], [])

    def test_account_drafts_privacy_size_and_assessment_boundary(self):
        from checker.store import start_exam, update_exam, save_control_sitting
        from checker.problems import get_problem
        from checker.access import set_practice_open
        import time

        path = "/api/student/drafts"
        name = "Владелец черновика"
        cookie, csrf = self._student(name)
        other, other_csrf = self._student("Сосед по парте")
        sid = self._request("GET", "/api/student/me", cookie=cookie)[2]["student_id"]
        data = {"student_id": sid, "key": "playground", "revision": "", "code": "print(771)"}

        def write(**kwargs):
            return self._request("POST", path, {**data, **kwargs}, cookie=cookie, csrf=csrf)[0]

        def recover():
            return self._request("POST", path + "/recover", {"student_id": sid, "drafts": [data]},
                                 cookie=cookie, csrf=csrf)[0]

        self.assertEqual(self._request("GET", path)[0], 401)
        self.assertEqual(self._request("POST", path, data, cookie=cookie)[0], 403)
        self.assertEqual(self._request("POST", path, data, cookie=other, csrf=other_csrf)[0], 403)
        self.assertEqual(write(), 200)
        self.assertEqual(self._request("GET", path + "?student_id=" + sid, cookie=other)[2]["drafts"], [])
        for bad in ("student:abc:playground", "practice:draft:unknown-task", "control-token", "practice:result:sum-two"):
            self.assertEqual(write(key=bad), 400)
        self.assertEqual(write(code=42), 400)
        self.assertEqual(write(code="x" * 192001), 413)
        self.assertEqual(write(revision=3), 400)
        with patch("checker.drafts.MAX_TOTAL_BYTES", 8):
            self.assertEqual(write(key="practice:draft:sum-two"), 413)
        try:
            set_practice_open(False)
            self.assertEqual(write(), 403)
            self.assertEqual(recover(), 403)
            self.assertEqual(self._request("GET", path, cookie=cookie)[0], 403)
        finally:
            set_practice_open(True)
        exam = start_exam(name, get_problem("sum-two").topic, student_id=sid)
        key = f"exam:{exam['id']}:draft:" + exam["problem_ids"][0]
        self.assertEqual(self._request("GET", path, cookie=cookie)[0], 403)
        self.assertEqual(write(), 403)
        self.assertEqual(recover(), 403)
        self.assertEqual(write(key=f"exam:{exam['id'] + 1}:draft:sum-two"), 403)
        self.assertEqual(write(key=key), 200)
        self.assertEqual(len(self._request("GET", path + "?key=" + key, cookie=cookie)[2]["drafts"]), 1)
        update_exam(name, status="left", student_id=sid, exam_id=exam["id"])
        self.assertEqual(write(key=key), 403)
        self.assertEqual({row["key"] for row in self._request("GET", path, cookie=cookie)[2]["drafts"]},
                         {"playground", key})
        save_control_sitting(sid, "my-paper", time.time(), time.time() + 600, bank={}, files={})
        self.assertEqual(self._request("GET", path, cookie=cookie)[0], 403)
        self.assertEqual(write(), 403)
        self.assertEqual(recover(), 403)
        self.assertFalse(self._request("GET", "/api/student/me", cookie=cookie)[2]["drafts_recovered"])

    def test_personal_history_only_returns_own_programs(self):
        from checker.access import set_practice_open

        base = "/api/student/attempts"
        owner, _ = self._student("Кабинет А")
        peer, _ = self._student("Кабинет Б")
        sid = self._request("GET", "/api/student/me", cookie=owner)[2]["student_id"]
        other = self._request("GET", "/api/student/me", cookie=peer)[2]["student_id"]
        # Journal names may be identical, or change since the submission.
        def attempt(student, pid, code):
            return record_attempt("Тёзка", pid, "fail", 0, 3, "private feedback", code,
                                  student_id=student, ts=123, explanation={"why": "private"})

        aid = attempt(sid, "sum-two", 'print("<b>код</b>")\n')
        later = attempt(sid, "sum-two", "print(2)")
        foreign = attempt(other, "sum-two", "print(333)")
        paper = attempt(sid, "control", json.dumps([
            {"id": "game", "part": "19", "title": "Игра · Задание 19", "code": "print(4)",
             "answer": "4", "grading": {"expected": "secret", "question": {"hint": "secret"}}},
            {"id": "game", "part": "20", "title": "Игра · Задание 20", "expected": "secret"},
            {"title": "Задача", "code": "print(55)", "stdin": "secret"},
        ]))
        old = attempt(sid, "control", "broken review with secret")
        self.assertEqual(self._request("GET", "/profile")[0], 302)
        self.assertIn("Мой кабинет", self._request("GET", "/profile", cookie=owner)[2])
        status, headers, history = self._request("GET", base + "?student_id=" + other, cookie=owner)
        self.assertEqual(status, 200)
        self.assertIn(("Cache-Control", "no-store"), headers)
        self.assertEqual([row["id"] for row in history["attempts"]], [old, paper, later, aid])
        self.assertNotIn("private", str(history))
        self.assertNotIn("code", str(history))
        self.assertEqual(self._request("GET", f"{base}/{aid}", cookie=owner)[2],
                         {"student_id": sid, "code": 'print("<b>код</b>")\n'})
        self.assertEqual(self._request("GET", f"{base}/{paper}", cookie=owner)[2], {
            "student_id": sid, "programs": [{"title": "Игра", "code": "print(4)"},
                                              {"title": "Задача", "code": "print(55)"}]})
        self.assertEqual(self._request("GET", f"{base}/{old}", cookie=owner)[2]["programs"], [])
        for key in (foreign, "missing", 2**63, 0, -1):
            self.assertEqual(self._request("GET", f"{base}/{key}", cookie=owner)[0], 404)
        self.assertEqual(self._request("HEAD", f"{base}/{paper}", cookie=peer)[0], 404)
        self.addCleanup(set_practice_open, True)
        set_practice_open(False)
        for url in (base, f"{base}/{aid}"):
            self.assertEqual(self._request("GET", url)[0], 401)
            self.assertEqual(self._request("GET", url, cookie=owner)[0], 403)

    def test_practice_help_is_suspended_for_both_assessments(self):
        from checker.problems import get_problem

        for mode in ("control", "exam"):
            name = "Synthetic " + mode
            cookie, csrf = self._student(name)
            def post(path, body):
                return self._request("POST", path, body, cookie=cookie, csrf=csrf)

            _, _, me = self._request("GET", "/api/student/me", cookie=cookie)
            sid = me["student_id"]
            if mode == "control":
                status, _, work = post("/api/control/start", {})
                self.assertEqual(status, 200)
                pid = "ege7-177"
            else:
                status, _, work = post("/api/exam", {"action": "start", "topic": "ЕГЭ 7"})
                self.assertEqual(status, 200)
                pid = work["problem_ids"][0]
            p = get_problem(pid)
            self.assertEqual(self._request("GET", "/api/site?assist=1", cookie=cookie)[2],
                             {"practice": True, "practice_assist": False})
            for _ in range(10):
                aid = record_attempt(name, pid, "fail", 0, 1, "Ошибка", "print(-1)", student_id=sid)
            for url in ("/api/student/attempts", f"/api/student/attempts/{aid}"):
                self.assertEqual(self._request("GET", url, cookie=cookie)[0], 403)
            _, _, card = self._request("GET", "/api/problems/" + pid, cookie=cookie)
            self.assertEqual(card["statement"], p.statement)
            self.assertFalse(card["practice_assist"])
            self.assertFalse(card["mistake_hints"] or card["method"] or card["fast_path"])
            with patch("app.ans_review.queue_attempt") as queue, patch("app.add_mentor") as mentor:
                status, _, result = post("/api/check", {"problem_id": pid, "code": "print(-1)"})
                self.assertEqual(status, 200)
                self.assertEqual(result["status"], "fail")
                self.assertFalse(result["solution_available"] or result["hints"])
                self.assertNotIn(p.pitfall, str(result))
                self.assertNotIn(p.fast_path, str(result))
                queue.assert_not_called()
                mentor.assert_not_called()
            status, _, denied = post("/api/solution/view", {"problem_id": pid})
            self.assertEqual(status, 403)
            self.assertNotIn("code", denied)
            if mode == "control":
                self.assertEqual(post("/api/control/grade", {"token": work["token"]})[0], 200)
            else:
                self.assertEqual(post("/api/exam", {"action": "leave", "exam_id": work["id"]})[0], 200)
            self.assertEqual(self._request("GET", f"/api/student/attempts/{aid}", cookie=cookie)[2]["code"], "print(-1)")
            status, _, solution = post("/api/solution/view", {"problem_id": pid})
            self.assertEqual(status, 200)
            self.assertEqual(solution["why"], p.guide.why)
            with patch("app.ans_review.queue_attempt") as queue, patch("app.add_mentor") as mentor:
                status, _, result = post("/api/check", {"problem_id": pid, "code": "print(-1)"})
                self.assertEqual(status, 200)
                self.assertTrue(result["practice_assist"])
                queue.assert_called_once()
                mentor.assert_called_once()

    def test_solution_unlocks_after_ten_failures_and_logs_view(self):
        cookie, csrf = self._student("Solution Student")
        status, _, _ = self._request("POST", "/api/solution/view", [], cookie=cookie, csrf=csrf)
        self.assertEqual(status, 400)
        wrong = {"problem_id": "sum-two", "code": "print(0)"}
        last = None
        for n in range(9):
            submission = dict(wrong, submission_id=f"{n:032x}")
            status, _, last = self._request("POST", "/api/check", submission, cookie=cookie, csrf=csrf)
            self.assertEqual(status, 200)
            self.assertFalse(last.get("solution_available"))
        status, _, repeat = self._request("POST", "/api/check", submission, cookie=cookie, csrf=csrf)
        self.assertEqual(status, 200)
        self.assertEqual(repeat["attempt_id"], last["attempt_id"])
        self.assertEqual(repeat["failed_attempts"], 9)
        self.assertFalse(repeat["solution_available"])
        status, _, last = self._request("POST", "/api/check", wrong, cookie=cookie, csrf=csrf)
        self.assertEqual(status, 200)
        self.assertTrue(last.get("solution_available"))
        status, _, denied = self._request(
            "POST", "/api/solution/view", {"problem_id": "sum-two"}, cookie=cookie, csrf=csrf
        )
        self.assertEqual(status, 200)
        self.assertIn("annotated_code", denied)
        self.assertIn("map(int", denied["code"])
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

    def test_journal_upload_distinguishes_invalid_files_and_successful_restore(self):
        _, headers, auth = self._request("POST", "/api/teacher/login", {"pin": self.pin})
        cookie = self._cookie(headers, "teacher")

        def upload(path, body):
            status, _, data = self._request(
                "POST", "/api/teacher/" + path, body, cookie=cookie, csrf=auth["csrf"]
            )
            return status, data

        for bad in ([], {"format": "json", "text": "not JSON"}, {"format": "csv", "text": "a;b\n1;2"},
                    {"format": "json", "text": '{"format":"informatics-checker-backup","attempts":{}}'}):
            status, error = upload("import", bad)
            self.assertEqual(status, 400)
            self.assertIn("журнал", error["detail"])
        status, backup = upload("backup.json", {})
        self.assertEqual(status, 200)
        self.assertEqual(upload("restore.json", dict(backup, exams=[{"ts": "oops"}]))[0], 400)
        status, result = upload("restore.json", backup)
        self.assertEqual(status, 200)
        self.assertTrue(result["restored"])
        self.assertEqual(result["inserted"], 0)
        self.assertEqual(upload("backup.json", {})[0], 401)

    def test_backup_login_conflict_rolls_back_without_signing_users_out(self):
        from checker.store import export_backup_json, get_student_session, register_student

        existing = register_student("Тест переноса", "teacher-test")
        _, headers, login = self._request("POST", "/api/teacher/login", {"pin": self.pin})
        teacher = self._cookie(headers, "teacher")
        before = export_backup_json()
        incoming = next(row.copy() for row in before["students"] if row["id"] == existing["student_id"])
        incoming["id"] = "incoming-student"
        payload = {"format": "informatics-checker-backup", "students": [
            {"id": "extra-student", "display_name": "Новая запись"}, incoming,
        ]}
        path = "/api/teacher/restore.json"
        self.assertEqual(self._request("POST", path, payload)[0], 401)
        status, _, info = self._request("POST", path, payload, cookie=teacher, csrf=login["csrf"])
        self.assertEqual(status, 409)
        self.assertEqual(info["conflicts"], [{"id": "incoming-student", "name": "Тест переноса"}])
        self.assertNotIn(incoming["password_hash"], str(info))
        self.assertEqual(export_backup_json(), before)
        self.assertIsNotNone(get_student_session(existing["token"]))
        self.assertEqual(self._request("GET", "/api/teacher/summary", cookie=teacher)[0], 200)

    def test_compressed_restore_checks_session_size_and_integrity_before_recording(self):
        import gzip
        from checker.backup import _RESTORE_LOCK
        from checker.http_security import RateLimiter
        from checker.store import export_backup_json

        with patch("app._RATE", RateLimiter()):
            _, headers, auth = self._request("POST", "/api/teacher/login", {"pin": self.pin})
        cookie = self._cookie(headers, "teacher")
        route = "/api/teacher/restore.json"
        mime = {"Content-Type": "application/gzip"}
        raw = json.dumps({"format": "informatics-checker-backup", "students": [
            {"id": "zip-class", "display_name": "Пример переноса"},
        ]}, ensure_ascii=False).encode()
        packed = gzip.compress(raw)
        before = export_backup_json()
        with patch("checker.backup._unpack_journal") as unpack:
            self.assertEqual(self._request("POST", route, packed, mime)[0], 401)
            self.assertEqual(self._request("POST", route, packed, mime, cookie)[0], 403)
            unpack.assert_not_called()

        def send(body):
            return self._request("POST", route, body, mime, cookie, auth["csrf"])[0]

        with _RESTORE_LOCK:
            self.assertEqual(send(packed), 409)
        for invalid in [raw, packed[:-1], packed + b"!", packed * 2, gzip.compress(b"not json")]:
            self.assertEqual(send(invalid), 400)
        with patch("checker.backup.MAX_JOURNAL_BYTES", len(raw)):
            self.assertEqual(send(gzip.compress(raw + b" ")), 413)
            self.assertEqual(export_backup_json(), before)
            self.assertEqual(send(packed), 200)
        self.assertIn("zip-class", [s["id"] for s in export_backup_json()["students"]])
        self.assertEqual(self._request("GET", "/api/teacher/summary", cookie=cookie)[0], 401)

    def test_upload_journal_files_without_double_encoding(self):
        _, headers, auth = self._request("POST", "/api/teacher/login", {"pin": self.pin})
        cookie = self._cookie(headers, "teacher")
        path = "/api/teacher/import?format="
        csv_file = "\ufeffвремя;ученик;задача;статус\n2026-01-02 12:00:00;CSV Pupil;sum-two;ok\n".encode()
        mime = {"Content-Type": "text/csv; charset=utf-8"}
        self.assertEqual(self._request("POST", path + "csv", csv_file, mime, cookie)[0], 403)
        status, _, info = self._request("POST", path + "csv", csv_file, mime, cookie, auth["csrf"])
        self.assertEqual((status, info.get("inserted")), (200, 1))
        json_file = json.dumps([dict(student="JSON Pupil", problem_id="sum-two", ts=1770000000, status="ok")]).encode()
        # A legal file at the byte limit cannot fit inside a second JSON envelope.
        json_file = json_file.ljust(8_000_000, b"\n")
        status, _, info = self._request("POST", path + "json", json_file, cookie=cookie, csrf=auth["csrf"])
        self.assertEqual((status, info.get("inserted")), (200, 1))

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
        self.assertTrue(summary.get("recent"))
        self.assertNotIn("code", summary["recent"][0])
        status, _, body = self._request(
            "POST",
            "/api/teacher/export.csv",
            {},
            cookie=cookie,
            csrf=data["csrf"],
        )
        self.assertEqual(status, 200)
        self.assertIn("Export User", body)

    def test_closing_practice_while_grading_withholds_assistance(self):
        from checker.access import set_practice_open

        cookie, csrf = self._student("Closing during grading")
        self.addCleanup(set_practice_open, True)
        with patch("app.deepen_explanation", side_effect=lambda *args: set_practice_open(False)), \
                patch("app.ans_review.queue_attempt") as queue, patch("app.add_mentor") as mentor:
            status, _, reply = self._request(
                "POST", "/api/check", {"problem_id": "sum-two", "code": "print(-1)"}, cookie=cookie, csrf=csrf
            )
        self.assertEqual(status, 200)
        self.assertTrue(reply["attempt_id"])
        self.assertFalse(reply["practice_assist"] or reply["hints"] or reply["trace"] or reply["solution_available"])
        self.assertEqual(reply["explanation"]["kind"], "assessment")
        queue.assert_not_called()
        mentor.assert_not_called()

    def test_closed_practice_requires_a_live_personal_control_for_execution(self):
        from checker.access import set_practice_open

        cookie, csrf = self._student("Editor student")
        code = {"code": "print(42)"}
        start = {**code, "action": "start"}
        debug, run = "/api/debug", "/api/playground"
        _, _, paused = self._request("POST", debug, start, cookie=cookie)
        resume = {"action": "continue", "session": paused["session"]}
        self.addCleanup(set_practice_open, True)
        set_practice_open(False)
        for who in ("", cookie):
            self.assertEqual(self._request("POST", run, code, cookie=who)[0], 403)
            self.assertEqual(self._request("POST", debug, start, cookie=who)[0], 403)
        status, _, work = self._request("POST", "/api/control/start", {}, cookie=cookie, csrf=csrf)
        self.assertEqual(status, 200)
        header = {"X-Control-Token": work["token"]}
        self.assertEqual(self._request("POST", run, code, cookie=cookie)[0], 403)
        self.assertEqual(self._request("POST", run, code, header)[0], 403)
        self.assertEqual(self._request("POST", run, code, {"X-Control-Token": "other"}, cookie)[0], 403)
        self.assertEqual(self._request("POST", run, code, header, cookie)[2]["stdout"].strip(), "42")
        self.assertEqual(self._request("POST", debug, {**start, "problem_id": "sum-two"}, header, cookie)[0], 403)
        self.assertEqual(self._request("POST", debug, resume, cookie=cookie)[0], 403)
        self.assertFalse(self._request("POST", debug, resume, header, cookie)[2]["ok"])
        self.assertTrue(self._request("POST", debug, {**resume, "action": "stop"}, cookie=cookie)[2]["ok"])
        _, _, step = self._request("POST", debug, start, header, cookie)
        resume["session"] = step["session"]
        self.assertEqual(self._request("POST", debug, resume, header, cookie)[2]["stdout"].strip(), "42")
        self.assertEqual(self._request("POST", "/api/control/grade", {"token": work["token"]},
                                       cookie=cookie, csrf=csrf)[0], 200)
        self.assertEqual(self._request("POST", run, code, header, cookie)[0], 403)
        self.assertEqual(self._request("POST", debug, start, header, cookie)[0], 403)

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
            self.assertIn("Версия ", page)
            self.assertIn("МСК", page)
            status, _, data = self._request("GET", "/api/version")
            self.assertEqual(status, 200)
            self.assertTrue(data.get("version"))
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
            self.assertIs(self._request("GET", "/api/teacher/summary", cookie=teacher)[2]["practice"], False)
            status, _, data = self._request(
                "POST", "/api/teacher/practice", {"open": True}, cookie=teacher, csrf=login["csrf"]
            )
            self.assertEqual(status, 200)
            self.assertTrue(data["practice"])
            self.assertFalse(practice_flag_path().exists())
            self.assertIs(self._request("GET", "/api/teacher/summary?since=1", cookie=teacher)[2]["practice"], True)
            status, _, data = self._request("GET", "/api/problems")
            self.assertEqual(status, 200)
        finally:
            set_practice_open(True)

    def test_student_account_login_and_teacher_reset(self):
        status, _, data = self._request("POST", "/api/student/session", {"student": "Без пароля"})
        self.assertEqual(status, 400)
        status, headers, created = self._request(
            "POST", "/api/student/register", {"student": "Аккаунт", "password": "alpha"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(created["student"], "Аккаунт")
        cookie = self._cookie(headers, "student")
        status, _, me = self._request("GET", "/api/student/me", cookie=cookie)
        self.assertTrue(me["ok"])
        probe = "/api/student/me?session_only=1"
        with patch("app.live_exam") as exam, patch("app.student_progress") as progress:
            self.assertEqual(self._request("GET", probe, cookie=cookie)[2],
                             {"ok": True, "student_id": me["student_id"]})
            exam.assert_not_called()
            progress.assert_not_called()
        status, _, denied = self._request(
            "POST", "/api/student/login", {"student": "Аккаунт", "password": "wrong"}
        )
        self.assertEqual(status, 403)
        status, headers, login = self._request("POST", "/api/teacher/login", {"pin": self.pin})
        teacher = self._cookie(headers, "teacher")
        status, _, saved = self._request(
            "POST",
            "/api/teacher/accounts",
            {"student": "Аккаунт", "password": "bravo"},
            cookie=teacher,
            csrf=login["csrf"],
        )
        self.assertEqual(status, 200)
        self.assertFalse(saved["created"])
        status, _, me = self._request("GET", "/api/student/me", cookie=cookie)
        self.assertFalse(me.get("ok"))
        self.assertEqual(self._request("GET", probe, cookie=cookie)[2], {"ok": False})
        status, _, again = self._request(
            "POST", "/api/student/login", {"student": "Аккаунт", "password": "bravo"}
        )
        self.assertEqual(status, 200)
        status, _, accounts = self._request("GET", "/api/teacher/accounts", cookie=teacher)
        self.assertEqual(status, 200)
        self.assertTrue(any(item["name"] == "Аккаунт" and item["has_password"] for item in accounts["accounts"]))
        blob = json.dumps(accounts, ensure_ascii=False)
        self.assertNotIn("password_hash", blob)
        self.assertNotIn("bravo", blob)


if __name__ == "__main__":
    unittest.main()
