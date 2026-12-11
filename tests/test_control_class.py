# -*- coding: utf-8 -*-
"""Thirty students behind one school address start, save and hand in together."""
import json
import os
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

os.environ["CHECKER_ENV"] = "test"
os.environ["CHECKER_RUNNER"] = "local"
os.environ.setdefault("TEACHER_PIN", "test-teacher-pin")

from checker.control import BY_ID
from checker.store import reset_ready

CLASS_SIZE = 30
SCHOOL_IP = "95.165.20.20"


class _ClassServer(ThreadingHTTPServer):
    """Listen backlog large enough for a whole class connecting at once.

    The default queue of 5 resets the extra handshakes.  CI then reports
    ConnectionResetError from test_thirty_students_hand_in_together.
    """

    request_queue_size = 128
    daemon_threads = True


class ControlClassTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        cls.tmp.close()
        os.environ["CHECKER_DB"] = cls.tmp.name
        # Nginx is the only trusted proxy, so every pupil is seen as the school address.
        os.environ["TRUSTED_PROXY_CIDRS"] = "127.0.0.1/32"
        reset_ready()
        from app import Handler

        cls.server = _ClassServer(("127.0.0.1", 0), Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        reset_ready()
        os.environ.pop("CHECKER_DB", None)
        os.environ.pop("TRUSTED_PROXY_CIDRS", None)
        Path(cls.tmp.name).unlink(missing_ok=True)

    def _request(self, method, path, body=None, cookie="", csrf="", timeout=30):
        last_error = None
        for attempt in range(4):
            try:
                return self._request_once(method, path, body, cookie, csrf, timeout)
            except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, TimeoutError) as exc:
                last_error = exc
                time.sleep(0.05 * (attempt + 1))
        raise last_error

    def _request_once(self, method, path, body, cookie, csrf, timeout):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        headers = {}
        payload = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
            headers["Content-Length"] = str(len(payload))
        if cookie:
            headers["Cookie"] = cookie
        if csrf:
            headers["X-CSRF-Token"] = csrf
        headers["X-Forwarded-For"] = SCHOOL_IP
        try:
            conn.request(method, path, body=payload, headers=headers)
            response = conn.getresponse()
            raw = response.read()
            headers_out = response.getheaders()
            status = response.status
        finally:
            conn.close()
        text = raw.decode("utf-8")
        try:
            data = json.loads(text) if text else {}
        except json.JSONDecodeError:
            data = text
        return status, headers_out, data

    def _cookie(self, headers, name):
        for key, value in headers:
            if key.lower() == "set-cookie" and value.startswith(name + "="):
                return value.split(";", 1)[0]
        return ""

    def _answers(self, tasks, perfect):
        answers = {}
        for item in tasks:
            official = BY_ID[item["id"]]["answer"]
            if item.get("parts"):
                answers[item["id"]] = (
                    {part["key"]: official[index] for index, part in enumerate(item["parts"])}
                    if perfect
                    else {part["key"]: "0" for part in item["parts"]}
                )
            else:
                answers[item["id"]] = official if perfect else "0"
        return answers

    def _student(self, index, perfect):
        name = f"Ученик {index:02d}"
        status, headers, session = self._request("POST", "/api/student/session", {"student": name})
        if status != 200:
            return {"index": index, "error": f"session {status} {session}"}
        cookie = self._cookie(headers, "student")
        csrf = session["csrf"]
        status, start_headers, variant = self._request("POST", "/api/control/start", {}, cookie, csrf)
        if status != 200:
            return {"index": index, "error": f"start {status} {variant}"}
        client = self._cookie(start_headers, "control_client")
        bound = f"{cookie}; {client}" if client else cookie
        tasks = variant.get("tasks") or []
        if len(tasks) != 10 or "answer" in json.dumps(variant):
            return {"index": index, "error": "bad variant"}
        task_id = tasks[0]["id"]
        code = f"print({index})\n"
        status, _, saved = self._request(
            "POST",
            "/api/control/progress",
            {
                "token": variant["token"],
                "answers": {task_id: "777"},
                "drafts": {task_id: {"code": code, "stdin": ""}},
                "current": 0,
                "savedAt": 1,
            },
            bound,
            csrf,
        )
        if status != 200 or not saved.get("ok"):
            return {"index": index, "error": f"progress {status} {saved}"}
        status, _, resumed = self._request(
            "POST", "/api/control/resume", {"token": variant["token"]}, bound, csrf
        )
        if status != 200 or resumed.get("token") != variant["token"]:
            return {"index": index, "error": f"resume {status}"}
        if resumed.get("progress", {}).get("answers", {}).get(task_id) != "777":
            return {"index": index, "error": "answer was not kept"}
        answers = self._answers(tasks, perfect)
        drafts = {item["id"]: {"code": "print(1)\n"} for item in tasks} if perfect else {}
        drafts[task_id] = {"code": code}
        status, _, graded = self._request(
            "POST",
            "/api/control/grade",
            {"token": variant["token"], "answers": answers, "drafts": drafts},
            bound,
            csrf,
        )
        if status != 200:
            return {"index": index, "error": f"grade {status} {graded}"}
        status, _, again = self._request(
            "POST",
            "/api/control/grade",
            {"token": variant["token"], "answers": {}},
            bound,
            csrf,
        )
        if status != 200 or again.get("score") != graded.get("score"):
            return {"index": index, "error": "second grade changed the score"}
        return {
            "index": index,
            "name": name,
            "token": variant["token"],
            "tasks": [item["id"] for item in tasks],
            "score": graded.get("score"),
            "passed": graded.get("passed"),
            "total": graded.get("total"),
            "code": code,
        }

    def test_thirty_students_hand_in_together(self):
        errors = []
        results = []

        def run(index):
            try:
                return self._student(index, perfect=(index == 0))
            except Exception as exc:
                return {"index": index, "error": f"{type(exc).__name__}: {exc}"}

        with ThreadPoolExecutor(max_workers=CLASS_SIZE) as pool:
            for item in pool.map(run, range(CLASS_SIZE)):
                if item.get("error"):
                    errors.append(item)
                else:
                    results.append(item)
        self.assertEqual(errors, [])
        self.assertEqual(len(results), CLASS_SIZE)
        self.assertEqual(len({item["token"] for item in results}), CLASS_SIZE)
        self.assertGreater(len({tuple(item["tasks"]) for item in results}), 1)
        perfect = next(item for item in results if item["index"] == 0)
        self.assertEqual(perfect["score"], 10)
        self.assertTrue(perfect["passed"])
        for item in results:
            self.assertEqual(item["total"], 10)
            if item["index"] != 0:
                self.assertEqual(item["score"], 0)
                self.assertFalse(item["passed"])

        status, headers, login = self._request("POST", "/api/teacher/login", {"pin": "test-teacher-pin"})
        self.assertEqual(status, 200)
        teacher = self._cookie(headers, "teacher")
        status, _, summary = self._request("GET", "/api/teacher/summary", cookie=teacher, csrf=login["csrf"])
        self.assertEqual(status, 200)
        latest = {item["student"]: item for item in summary["controls"]["latest"]}
        self.assertEqual(len(latest), CLASS_SIZE)
        self.assertEqual(latest["Ученик 00"]["passed"], 10)
        self.assertEqual(latest["Ученик 00"]["status"], "ok")
        status, _, attempt = self._request(
            "GET",
            f"/api/teacher/attempts/{latest['Ученик 00']['id']}",
            cookie=teacher,
            csrf=login["csrf"],
        )
        self.assertEqual(status, 200)
        review = json.loads(attempt["code"])
        self.assertTrue(any(item.get("code") == "print(0)\n" for item in review))

        status, headers, session = self._request("POST", "/api/student/session", {"student": "Файл"})
        cookie = self._cookie(headers, "student")
        status, _, body = self._request("GET", "/api/control/file/1_3.txt", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertGreater(len(str(body).split()), 1000)

        def play(_):
            status, _, data = self._request(
                "POST",
                "/api/playground",
                {"code": "print(1)\n", "stdin": ""},
                cookie,
                session["csrf"],
            )
            return status, data.get("ok"), data.get("stdout", ""), data.get("detail", "")

        with ThreadPoolExecutor(max_workers=8) as pool:
            played = list(pool.map(play, range(8)))
        self.assertTrue(all(status in {200, 429, 503} for status, _, _, _ in played))
        self.assertTrue(any(status == 200 and ok and "1" in stdout for status, ok, stdout, _ in played))
