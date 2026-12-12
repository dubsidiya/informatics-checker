# -*- coding: utf-8 -*-
"""Teacher attempts use present_attempt when the loaded store has it."""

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

import checker.store as attempt_store
from checker.store import reset_ready


def _marked(item):
    if not item:
        return item
    out = dict(item)
    out["display_name"] = out.get("student")
    out["student"] = f"{out.get('student') or ''} · 2"
    out["same_name"] = True
    explanation = out.get("explanation")
    if isinstance(explanation, dict):
        explanation = dict(explanation)
        explanation["headline"] = "сверено с кодом"
        out["explanation"] = explanation
    return out


def _marked_many(items):
    return [_marked(item) for item in items]


class TeacherPresentTests(unittest.TestCase):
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
        reset_ready()
        os.environ.pop("CHECKER_DB", None)
        Path(cls.tmp.name).unlink(missing_ok=True)
        for name in ("present_attempt", "present_attempts"):
            if hasattr(attempt_store, name):
                delattr(attempt_store, name)

    def tearDown(self):
        for name in ("present_attempt", "present_attempts"):
            if hasattr(attempt_store, name):
                delattr(attempt_store, name)

    def _request(self, method, path, body=None, cookie="", csrf=""):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=30)
        extra = {}
        payload = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            extra["Content-Type"] = "application/json"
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

    def _teacher(self):
        status, headers, data = self._request("POST", "/api/teacher/login", {"pin": "test-teacher-pin"})
        self.assertEqual(status, 200, data)
        return self._cookie(headers, "teacher"), data["csrf"]

    def _failed_check(self, name):
        status, headers, data = self._request("POST", "/api/student/session", {"student": name})
        self.assertEqual(status, 200, data)
        cookie, csrf = self._cookie(headers, "student"), data["csrf"]
        status, _, checked = self._request(
            "POST",
            "/api/check",
            {"problem_id": "sum-two", "code": "print(1)\n"},
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(status, 200, checked)
        self.assertEqual(checked["status"], "fail")
        return checked

    def test_raw_attempts_when_the_store_has_no_presenter(self):
        self.assertFalse(hasattr(attempt_store, "present_attempt"))
        checked = self._failed_check("Один Ученик")
        teacher, csrf = self._teacher()
        status, _, rows = self._request(
            "GET",
            "/api/teacher/attempts?student=" + quote("Один Ученик") + "&problem_id=sum-two",
            cookie=teacher,
            csrf=csrf,
        )
        self.assertEqual(status, 200, rows)
        self.assertTrue(rows)
        self.assertEqual(rows[0]["student"], "Один Ученик")
        self.assertNotIn("display_name", rows[0])
        attempt_id = checked["attempt_id"]
        status, _, one = self._request("GET", f"/api/teacher/attempts/{attempt_id}", cookie=teacher, csrf=csrf)
        self.assertEqual(status, 200, one)
        self.assertEqual(one["student"], "Один Ученик")
        status, _, latest = self._request(
            "GET",
            "/api/teacher/latest?student=" + quote("Один Ученик") + "&problem_id=sum-two",
            cookie=teacher,
            csrf=csrf,
        )
        self.assertEqual(status, 200, latest)
        self.assertEqual(latest["student"], "Один Ученик")

    def test_presenter_supplies_distinct_names_and_reconciled_explanation(self):
        checked = self._failed_check("Два Ученика")
        attempt_store.present_attempt = _marked
        attempt_store.present_attempts = _marked_many
        teacher, csrf = self._teacher()
        status, _, rows = self._request(
            "GET",
            "/api/teacher/attempts?student=" + quote("Два Ученика") + "&problem_id=sum-two",
            cookie=teacher,
            csrf=csrf,
        )
        self.assertEqual(status, 200, rows)
        self.assertEqual(rows[0]["display_name"], "Два Ученика")
        self.assertEqual(rows[0]["student"], "Два Ученика · 2")
        self.assertTrue(rows[0]["same_name"])
        self.assertEqual(rows[0]["explanation"]["headline"], "сверено с кодом")
        attempt_id = checked["attempt_id"]
        status, _, one = self._request("GET", f"/api/teacher/attempts/{attempt_id}", cookie=teacher, csrf=csrf)
        self.assertEqual(one["student"], "Два Ученика · 2")
        self.assertEqual(one["explanation"]["headline"], "сверено с кодом")
        status, _, latest = self._request(
            "GET",
            "/api/teacher/latest?student=" + quote("Два Ученика") + "&problem_id=sum-two",
            cookie=teacher,
            csrf=csrf,
        )
        self.assertEqual(latest["student"], "Два Ученика · 2")
        self.assertEqual(latest["display_name"], "Два Ученика")


if __name__ == "__main__":
    unittest.main()
