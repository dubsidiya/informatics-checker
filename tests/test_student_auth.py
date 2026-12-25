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
    create_student_session,
    export_csv,
    get_student_session,
    import_journal,
    live_exam,
    login_student,
    record_attempt,
    record_solution_view,
    reset_ready,
    save_student_account,
    start_exam,
    student_progress,
    summarize,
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

    def test_teacher_separates_same_name_accounts_and_keeps_each_history(self):
        name = "Тёзка урока"
        first, second = [create_student_session(name) for _ in range(2)]
        for count, account in enumerate((first, second), 1):
            for attempt in range(count):
                record_attempt(name, "sum-two", "fail", 0, 1, "Ошибка", f"print({attempt})",
                               student_id=account["student_id"])
        sid = second["student_id"]
        record_solution_view(name, "sum-two", student_id=sid)
        exam = start_exam(name, "ввод-вывод", student_id=sid)
        _, headers, login = self._request("POST", "/api/teacher/login", {"pin": self.pin})
        auth = {"cookie": self._cookie(headers, "teacher"), "csrf": login["csrf"]}
        route = "/api/teacher/accounts"
        _, _, data = self._request("GET", route, **auth)
        rows = [r for r in data["accounts"] if r["name"] == name]
        self.assertEqual(len(rows), 2)
        labels = {s["id"]: s["name"] for s in summarize()["students"]}
        self.assertEqual([r["label"] for r in rows], [labels[r["student_id"]] for r in rows])
        self.assertTrue(all(r["duplicate"] for r in rows))
        target = next(r for r in rows if r["attempts"] == 2)
        self.assertEqual(target["student_id"], sid)
        base = {"student": name, "password": "lesson-pass"}
        reset = dict(base, action="reset", student_id=sid)
        for bad in ([], base, reset, dict(base, action="reset"), dict(base, action="create"),
                    dict(reset, new_name=name.upper()), dict(reset, student_id="absent"),
                    dict(reset, student="Другой"), dict(reset, new_name=" ")):
            with self.subTest(payload=type(bad).__name__):
                self.assertEqual(self._request("POST", route, bad, **auth)[0], 400)
                self.assertTrue(get_student_session(first["token"]))
                self.assertTrue(get_student_session(second["token"]))
        new = "Тёзка урока 11Б"
        status, _, saved = self._request("POST", route, dict(reset, new_name=new), **auth)
        self.assertEqual(status, 200)
        self.assertEqual(saved["student_id"], sid)
        self.assertNotIn("lesson-pass", str(saved))
        self.assertTrue(get_student_session(first["token"]))
        self.assertIsNone(get_student_session(second["token"]))
        self.assertEqual(login_student(new, "lesson-pass")["student_id"], sid)
        self.assertEqual(student_progress(new, student_id=sid)["attempts"], 2)
        self.assertEqual(student_progress(new, student_id=sid)["solution_views"], {"sum-two": 1})
        self.assertEqual(live_exam(sid)["id"], exam["id"])
        self.assertEqual(student_progress(name, student_id=first["student_id"])["attempts"], 1)
        csv_text = export_csv()
        self.assertEqual(csv_text.count(new), 2)
        self.assertEqual(import_journal(csv_text, "csv")["inserted"], 0)
        self.assertEqual(self._request("POST", route, reset, **auth)[0], 400)
        self.assertTrue(get_student_session(first["token"]))

    def test_account_creation_never_resets_an_existing_login(self):
        created = save_student_account("Тест создания", "first-pass", action="create")
        account = login_student("Тест создания", "first-pass")
        with self.assertRaises(StudentAuthError) as taken:
            save_student_account("  тест  СОЗДАНИЯ ", "second-pass", action="create")
        self.assertEqual(taken.exception.code, "taken")
        self.assertTrue(get_student_session(account["token"]))
        self.assertEqual(login_student("Тест создания", "first-pass")["student_id"], created["student_id"])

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
