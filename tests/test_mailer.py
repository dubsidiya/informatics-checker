"""Teacher mail for a handed-in control paper."""
import json
import os
import smtplib
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch
from email.message import EmailMessage
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ.setdefault("CHECKER_ENV", "test")

from checker.mailer import (  # noqa: E402
    enqueue_report,
    flush_outbox,
    ingest_report,
    report_text,
    send_control_mail,
)


def _set(name: str, value: str) -> str | None:
    previous = os.environ.get(name)
    os.environ[name] = value
    return previous


def _restore(name: str, previous: str | None) -> None:
    if previous is None:
        os.environ.pop(name, None)
    else:
        os.environ[name] = previous


class _FakeSMTP:
    sent: list[EmailMessage] = []
    fail_ssl = False

    def __init__(self, host: str, port: int, timeout: float = 20, context=None):
        self.host = host
        self.port = port
        self.use_ssl = type(self) is _FakeSSL

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def starttls(self, context=None):
        return

    def login(self, user: str, password: str):
        self.user = user
        self.password = password

    def send_message(self, message: EmailMessage):
        if type(self) is _FakeSSL and _FakeSMTP.fail_ssl:
            raise ConnectionRefusedError("465 closed")
        _FakeSMTP.sent.append(message)

    def quit(self):
        return

    def close(self):
        return


class _FakeSSL(_FakeSMTP):
    pass


class ReportTextTests(unittest.TestCase):
    def test_letter_contains_the_code(self):
        text = report_text(
            "Иванов Пётр",
            {"passed": True, "score": 8, "total": 10, "percent": 80, "results": [{"id": "missing-task", "ok": True}]},
            {"missing-task": "42"},
            {"missing-task": {"code": "print(42)\n"}},
        )
        self.assertIn("Ученик: Иванов Пётр", text)
        self.assertIn("Сдал", text)
        self.assertIn("8 из 10", text)
        self.assertIn("Ответ: 42", text)
        self.assertIn("print(42)", text)


class SendTests(unittest.TestCase):
    def setUp(self):
        _FakeSMTP.sent = []
        _FakeSMTP.fail_ssl = False
        self._old = {
            "CHECKER_ENV": _set("CHECKER_ENV", "test"),
            "CONTROL_MAIL_ENABLE_IN_TEST": _set("CONTROL_MAIL_ENABLE_IN_TEST", "1"),
            "CONTROL_MAIL_TO": _set("CONTROL_MAIL_TO", "teacher@list.ru"),
            "CONTROL_MAIL_FROM": _set("CONTROL_MAIL_FROM", "teacher@list.ru"),
            "CONTROL_MAIL_PASSWORD": _set("CONTROL_MAIL_PASSWORD", "app-password"),
            "CONTROL_MAIL_HOST": _set("CONTROL_MAIL_HOST", "smtp.mail.ru"),
            "CONTROL_MAIL_PORT": _set("CONTROL_MAIL_PORT", "465"),
            "CONTROL_REPORT_TOKEN": _set("CONTROL_REPORT_TOKEN", "token-one"),
        }
        self._ssl = smtplib.SMTP_SSL
        self._smtp = smtplib.SMTP
        smtplib.SMTP_SSL = _FakeSSL
        smtplib.SMTP = _FakeSMTP

    def tearDown(self):
        smtplib.SMTP_SSL = self._ssl
        smtplib.SMTP = self._smtp
        for name, previous in self._old.items():
            _restore(name, previous)

    def test_two_mailboxes_are_both_on_the_letter(self):
        os.environ["CONTROL_MAIL_TO"] = "teacher@list.ru, Swampfawkes@yandex.ru"
        send_control_mail("Иванов", "работа")
        message = _FakeSMTP.sent[0]
        self.assertIn("teacher@list.ru", message["To"])
        self.assertIn("Swampfawkes@yandex.ru", message["To"])
        self.assertEqual(message["From"], "teacher@list.ru")

    def test_subject_is_one_line_and_login_is_the_mailbox(self):
        send_control_mail("Иванов\r\nBcc: bad@evil.com", "код ученика\n")
        self.assertEqual(len(_FakeSMTP.sent), 1)
        message = _FakeSMTP.sent[0]
        self.assertEqual(message["To"], "teacher@list.ru")
        self.assertNotIn("\n", message["Subject"])
        self.assertNotIn("\r", message["Subject"])
        self.assertIn("Иванов", message["Subject"])
        self.assertIn("код ученика", message.get_content())

    def test_closed_465_uses_587(self):
        _FakeSMTP.fail_ssl = True
        send_control_mail("Иванов", "работа")
        self.assertEqual(len(_FakeSMTP.sent), 1)

    def test_ingest_rejects_a_bad_token_and_sends_with_the_right_one(self):
        status, _ = ingest_report("other", {"name": "Иванов", "text": "работа"})
        self.assertEqual(status, 403)
        self.assertEqual(_FakeSMTP.sent, [])
        status, body = ingest_report("token-one", {"name": "Иванов\nПётр", "text": "работа"})
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertNotIn("\n", _FakeSMTP.sent[0]["Subject"])

    def test_ingest_hides_the_route_when_the_token_is_unset(self):
        _restore("CONTROL_REPORT_TOKEN", None)
        status, body = ingest_report("token-one", {"name": "Иванов", "text": "работа"})
        self.assertEqual(status, 404)
        self.assertNotIn("почт", body["detail"].casefold())


class OutboxTests(unittest.TestCase):
    def test_explicit_rejections_keep_a_recoverable_copy_and_do_not_loop(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for status in (400, 413):
                path = enqueue_report(folder, "Тест", "print(42)")
                before = path.read_bytes()
                with patch("checker.mailer.post_report", return_value=status) as send:
                    self.assertEqual(flush_outbox(folder, "unused", "test"), 0)
                    self.assertEqual(flush_outbox(folder, "unused", "test"), 0)
                self.assertEqual(send.call_count, 1)
                self.assertEqual(path.with_suffix(".rejected").read_bytes(), before)

    def test_flush_removes_a_sent_paper_and_keeps_one_that_could_not_leave(self):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(length)
                seen.append((self.headers.get("X-Report-Token"), json.loads(raw.decode())))
                body = b'{"ok":true}' if self.headers.get("X-Report-Token") == "tok" else b"<html>Login</html>"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, fmt, *args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        folder = Path(tempfile.mkdtemp())
        try:
            kept = enqueue_report(folder, "Пётр", "ещё не ушло")
            enqueue_report(folder, "Иванов", "print(1)")
            port = server.server_address[1]
            sent = flush_outbox(folder, f"http://127.0.0.1:{port}/api/control/report", "tok")
            self.assertEqual(sent, 2)
            self.assertEqual(list(folder.glob("*.json")), [])
            names = {item[1]["name"] for item in seen}
            self.assertEqual(names, {"Пётр", "Иванов"})
            self.assertTrue(all(item[0] == "tok" for item in seen))
            again = enqueue_report(folder, "Мария", "ждёт сеть")
            self.assertEqual(flush_outbox(folder, f"http://127.0.0.1:{port}/api/control/report", "bad"), 0)
            self.assertTrue(again.is_file())
            flush_outbox(folder, "http://127.0.0.1:9/api/control/report", "tok", timeout=0.5)
            self.assertTrue(again.is_file())
        finally:
            server.shutdown()
            server.server_close()


class ReportRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._old_db = os.environ.get("CHECKER_DB")
        cls.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        cls.tmp.close()
        os.environ["CHECKER_DB"] = cls.tmp.name
        os.environ["CHECKER_ENV"] = "test"
        from checker.store import reset_ready
        from app import Handler

        reset_ready()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        from checker.store import reset_ready

        reset_ready()
        if cls._old_db is None:
            os.environ.pop("CHECKER_DB", None)
        else:
            os.environ["CHECKER_DB"] = cls._old_db
        Path(cls.tmp.name).unlink(missing_ok=True)

    def tearDown(self):
        for name in (
            "CONTROL_REPORT_TOKEN",
            "CONTROL_MAIL_TO",
            "CONTROL_MAIL_FROM",
            "CONTROL_MAIL_PASSWORD",
            "CONTROL_MAIL_ENABLE_IN_TEST",
        ):
            os.environ.pop(name, None)

    def _post(self, body: dict, token: str = "") -> tuple[int, dict]:
        data = json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/control/report",
            data=data,
            headers={"Content-Type": "application/json", "X-Report-Token": token},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read().decode())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode())

    def test_school_machine_without_an_origin_header_can_hand_the_paper_in(self):
        os.environ["CONTROL_REPORT_TOKEN"] = "route-token"
        os.environ["CONTROL_MAIL_TO"] = "teacher@list.ru"
        os.environ["CONTROL_MAIL_FROM"] = "teacher@list.ru"
        os.environ["CONTROL_MAIL_PASSWORD"] = "app-password"
        os.environ["CONTROL_MAIL_ENABLE_IN_TEST"] = "1"
        import checker.mailer as mailer

        sent = []
        original = mailer.send_control_mail

        def fake(name: str, text: str) -> None:
            sent.append((name, text))

        mailer.send_control_mail = fake
        try:
            status, body = self._post({"name": "Иванов", "text": "print(1)\n"}, "route-token")
        finally:
            mailer.send_control_mail = original
        self.assertEqual(status, 200, body)
        self.assertEqual(sent, [("Иванов", "print(1)\n")])
        status, _ = self._post({"name": "Иванов", "text": "print(1)\n"}, "nope")
        self.assertEqual(status, 403)

    def test_utf8_report_includes_room_for_headings_and_russian_code(self):
        from checker.mailer import post_report

        os.environ["CONTROL_REPORT_TOKEN"] = "route-token"
        # A near-limit submission can gain several KB of headings in the report.
        text = "Контрольная\n" + ("# " + "я" * 199 + "\n") * 1000
        self.assertGreater(len(text.encode("utf-8")), 400_000)
        self.assertLess(len(json.dumps({"text": text}, ensure_ascii=False).encode("utf-8")), 404_000)
        with patch("checker.mailer._sending_allowed", return_value=True), patch("checker.mailer.send_control_mail") as mail:
            code = post_report(f"http://127.0.0.1:{self.port}/api/control/report", "route-token", "Тест", text)
        self.assertEqual(code, 200)
        mail.assert_called_once_with("Тест", text)


if __name__ == "__main__":
    unittest.main()
