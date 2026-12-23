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

from checker.store import (
    StudentAuthError,
    claim_student,
    login_student,
    record_attempt,
    reset_ready,
    save_student_account,
)


class StudentAuthGuardTests(unittest.TestCase):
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

    def test_account_lookup_does_not_enumerate(self):
        record_attempt("Скрытый", "sum-two", "ok", 1, 1, "ok", "print(1)")
        save_student_account("Открытый", "open-pass")
        for name in ("Скрытый", "Открытый", "НетТакого"):
            status, _, data = self._request("GET", f"/api/student/account?student={quote(name)}")
            self.assertEqual(status, 200)
            self.assertTrue(data.get("ok"))
            self.assertNotIn("exists", data)
            self.assertNotIn("has_password", data)
            blob = json.dumps(data, ensure_ascii=False)
            self.assertNotIn("Скрытый", blob)
            self.assertNotIn("Открытый", blob)

    def test_claim_cannot_take_legacy_account(self):
        record_attempt("Наследство", "sum-two", "ok", 1, 1, "ok", "print(1)")
        with self.assertRaises(StudentAuthError) as denied:
            claim_student("Наследство", "stolen-pass")
        self.assertEqual(denied.exception.code, "teacher")
        self.assertIn("учител", denied.exception.detail.lower())
        with self.assertRaises(StudentAuthError) as login:
            login_student("Наследство", "stolen-pass")
        self.assertEqual(login.exception.code, "teacher")

        status, _, data = self._request(
            "POST",
            "/api/student/claim",
            {"student": "Наследство", "password": "stolen-pass"},
        )
        self.assertEqual(status, 409)
        self.assertIn("учител", data["detail"].lower())
        status, _, again = self._request(
            "POST",
            "/api/student/login",
            {"student": "Наследство", "password": "stolen-pass"},
        )
        self.assertEqual(status, 409)
        self.assertIn("учител", again["detail"].lower())

        status, headers, teacher_login = self._request("POST", "/api/teacher/login", {"pin": self.pin})
        self.assertEqual(status, 200)
        teacher = self._cookie(headers, "teacher")
        status, _, saved = self._request(
            "POST",
            "/api/teacher/accounts",
            {"student": "Наследство", "password": "teacher-pass"},
            cookie=teacher,
            csrf=teacher_login["csrf"],
        )
        self.assertEqual(status, 200)
        status, _, entered = self._request(
            "POST",
            "/api/student/login",
            {"student": "Наследство", "password": "teacher-pass"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(entered["student"], "Наследство")


if __name__ == "__main__":
    unittest.main()
