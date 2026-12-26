# -*- coding: utf-8 -*-
import io
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from itertools import permutations
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import MagicMock

os.environ["CHECKER_ENV"] = "test"
os.environ["CHECKER_RUNNER"] = "local"
os.environ.setdefault("TEACHER_PIN", "test-teacher-pin")

from checker.auth import hash_pin, verify_pin
from checker.backup import restore_sqlite, sqlite_backup
from checker.catalog import validate_catalog
from checker.config import reset_config
from checker.http_security import client_ip, parse_content_length, peer_closed
from checker.judge0 import Judge0Runner
from checker.problems import all_problems
from checker.runner import ExecutionRequest, RunnerError, set_runner
from checker.store import (
    AmbiguousJournalStudent,
    JournalFileError,
    JournalLoginConflict,
    StudentAuthError,
    create_student_session,
    export_attempts,
    export_backup_json,
    export_csv,
    get_student_session,
    import_journal,
    init_store,
    list_attempts,
    list_student_accounts,
    login_student,
    record_attempt,
    register_student,
    reset_ready,
    restore_backup_json,
    revoke_restored_sessions,
)


class AuthCryptoTests(unittest.TestCase):
    def test_scrypt_pin(self):
        encoded = hash_pin("secret-pin")
        self.assertTrue(encoded.startswith("scrypt$"))
        self.assertTrue(verify_pin("secret-pin", encoded))
        self.assertFalse(verify_pin("other", encoded))


class HttpSecurityUnitTests(unittest.TestCase):
    def test_negative_content_length(self):
        self.assertIsNone(parse_content_length("-3"))
        self.assertIsNone(parse_content_length("1.5"))
        self.assertEqual(parse_content_length("12"), 12)
        self.assertEqual(parse_content_length(None), 0)

    def test_untrusted_forwarded_ip_ignored(self):
        self.assertEqual(client_ip("203.0.113.9", "1.2.3.4", ("10.0.0.0/8",)), "203.0.113.9")
        self.assertEqual(client_ip("10.1.2.3", "203.0.113.9, 10.1.2.3", ("10.0.0.0/8",)), "203.0.113.9")


class CatalogTests(unittest.TestCase):
    def test_no_single_hidden_oracle_in_examples(self):
        self.assertEqual(validate_catalog(all_problems()), [])


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.prev = os.environ.get("CHECKER_DB")
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        os.environ["CHECKER_DB"] = self.tmp.name
        reset_ready()
        init_store()

    def tearDown(self):
        reset_ready()
        if self.prev is None:
            os.environ.pop("CHECKER_DB", None)
        else:
            os.environ["CHECKER_DB"] = self.prev
        Path(self.tmp.name).unlink(missing_ok=True)
        for extra in (self.tmp.name + "-wal", self.tmp.name + "-shm"):
            Path(extra).unlink(missing_ok=True)

    def test_json_backup_keeps_code_and_revokes_sessions(self):
        record_attempt("Ira", "sum-two", "ok", 2, 2, "ok", "print(1+1)")
        session = create_student_session("Ira")
        self.assertIsNotNone(get_student_session(session["token"]))
        payload = export_backup_json()
        self.assertEqual(payload["format"], "informatics-checker-backup")
        self.assertTrue(any(item.get("code") == "print(1+1)" for item in payload["attempts"]))
        restore_backup_json(payload)
        self.assertIsNone(get_student_session(session["token"]))

    def test_backup_carries_only_submitted_control_files_once_per_version(self):
        from checker.control import capture_paper, new_variant
        from checker.store import control_file_copy, save_control_sitting

        sid = create_student_session("Файлы")["student_id"]
        variant = new_variant(sid)
        bank, files = capture_paper(variant["tasks"])
        self.assertTrue(save_control_sitting(
            sid, variant["token"], variant["started"], variant["deadline"] / 1000, bank=bank, files=files,
        ))
        self.assertFalse(export_backup_json()["control_files"])
        (name, version), data = next(iter(files.items()))
        review = json.dumps([{"grading": {"question": {"file": name, "file_version": version}}}])
        for _ in range(2):
            record_attempt("Файлы", "control", "ok", 10, 10, "сдано", review, student_id=sid)
        payload = export_backup_json()
        self.assertEqual(len(payload["control_files"]), 1)
        self.assertNotIn("bank_json", json.dumps(payload))
        with tempfile.TemporaryDirectory() as target:
            os.environ["CHECKER_DB"] = str(Path(target) / "target.sqlite3")
            reset_ready()
            entry = payload["control_files"][0]
            for incomplete in (dict(payload, control_files=[]), dict(payload, control_files=[entry, entry]),
                               {key: value for key, value in payload.items() if key != "control_files"}):
                with self.assertRaises(JournalFileError):
                    restore_backup_json(incomplete)
                self.assertEqual(export_backup_json()["students"], [])
            for change in ({"text": "17"}, {"version": "another"}, {"name": "../file.txt"}):
                with self.assertRaises(ValueError):
                    restore_backup_json(dict(payload, control_files=[dict(entry, **change)]))
                self.assertEqual(export_attempts(), [])
                self.assertIsNone(control_file_copy(name, version))
            self.assertEqual(restore_backup_json(payload)["inserted"], 2)
            self.assertEqual(restore_backup_json(payload)["inserted"], 0)
            self.assertEqual(control_file_copy(name, version), data)
            self.assertEqual(export_backup_json()["control_files"], [entry])
            reset_ready()

    def test_backup_refuses_a_lost_file_and_a_verified_restore_repairs_it(self):
        import hashlib
        import sqlite3
        from checker.store import db_path

        data = b"10\n20\n"
        version = hashlib.sha256(data).hexdigest()
        entry = {"name": "retired.txt", "version": version, "text": data.decode()}
        review = json.dumps([{"grading": {"question": {"file": entry["name"], "file_version": version}}}])
        record_attempt("Класс", "control", "ok", 10, 10, "сдано", review)
        with self.assertRaises(JournalFileError):
            export_backup_json()
        with closing(sqlite3.connect(db_path())) as conn, conn:
            conn.execute("INSERT INTO control_files VALUES(?,?,?)", (entry["name"], version, data))
        good = export_backup_json()
        with closing(sqlite3.connect(db_path())) as conn, conn:
            conn.execute("UPDATE control_files SET data = ?", (b"99",))
        with self.assertRaises(JournalFileError):
            export_backup_json()
        self.assertEqual(restore_backup_json(good)["inserted"], 0)
        self.assertEqual(export_backup_json()["control_files"], [entry])

    def test_legacy_journal_without_file_revisions_still_transfers(self):
        review = json.dumps([{"grading": {"question": {"file": "old.txt"}}}])
        record_attempt("Класс", "control", "ok", 10, 10, "сдано", review)
        payload = export_backup_json()
        del payload["control_files"]
        self.assertEqual(restore_backup_json(payload)["inserted"], 0)

    def test_json_backup_keeps_solution_views(self):
        from checker.store import record_solution_view, list_solution_views
        record_solution_view("View User", "sum-two")
        payload = export_backup_json()
        self.assertTrue(payload.get("solution_views"))
        restore_backup_json(payload)
        self.assertTrue(any(item["student"] == "View User" for item in list_solution_views()))

    def test_json_restore_keeps_large_reviews_same_name_pupils_and_linked_exams(self):
        from checker.store import record_solution_view, start_exam

        one = create_student_session("Тёзка")["student_id"]
        two = create_student_session("Тёзка")["student_id"]
        self.assertNotEqual(one, two)
        review = json.dumps([{"code": "x" * 30000} for _ in range(10)])
        for sid in (one, two):
            record_attempt("Тёзка", "control", "ok", 10, 10, "сдано", review, student_id=sid)
            exam = start_exam("Тёзка", "ЕГЭ 17", student_id=sid)
            for value in (1, 2):
                record_attempt("Тёзка", exam["problem_ids"][0], "fail", 0, 1, "ошибка", f"print({value})",
                               student_id=sid, expected_exam_id=exam["id"])
                record_solution_view("Тёзка", "sum-two", student_id=sid)
        payload = export_backup_json()
        # A restore merges with the destination, whose exam IDs can differ.
        with tempfile.TemporaryDirectory() as target:
            os.environ["CHECKER_DB"] = str(Path(target) / "target.sqlite3")
            reset_ready()
            start_exam("Местный", "ЕГЭ 17")
            restore_backup_json(payload)
            self.assertEqual(restore_backup_json(payload)["inserted"], 0)
            after = export_backup_json()
            self.assertEqual(len(after["attempts"]), 6)
            self.assertEqual(len(after["solution_views"]), 4)
            self.assertEqual(len(after["exams"]), 3)
            for sid in (one, two):
                papers = [row for row in after["attempts"] if row["student_id"] == sid and row["problem_id"] == "control"]
                self.assertEqual(len(papers), 1)
                self.assertTrue(papers[0]["code"] == review)
                exam = next(row for row in after["exams"] if row["student_id"] == sid)
                self.assertEqual(exam["status"], "left")
                self.assertEqual([row["code"] for row in after["attempts"] if row["exam_id"] == exam["id"]],
                                 ["print(1)", "print(2)"])
            reset_ready()

    def test_bad_json_restore_rolls_back_rows_and_keeps_current_session(self):
        session = create_student_session("Ученица")
        payload = export_backup_json()
        payload["students"].extend([
            {"id": "test1", "display_name": "Временный"},
            {"id": "test2", "display_name": "Ошибка", "created_at": "bad-date"},
        ])
        with self.assertRaises(ValueError):
            restore_backup_json(payload)
        self.assertIsNotNone(get_student_session(session["token"]))
        record_attempt("Ученица", "sum-two", "ok", 2, 2, "ok", "print(3)")
        reset_ready()
        self.assertEqual([r["display_name"] for r in export_backup_json()["students"]], ["Ученица"])

    def test_journal_formats_can_be_merged_in_any_order_without_losing_namesakes_or_code(self):
        from checker.store import start_exam

        one, two = [create_student_session("Тёзка")["student_id"] for _ in range(2)]
        exam = start_exam("Тёзка", "ЕГЭ 17", student_id=two)
        task = exam["problem_ids"][0]
        for i, owner in enumerate((two, two, one, two)):
            record_attempt("Тёзка", task, "fail", 0, 1, "Ошибка", f"print({i})",
                           ts=1770100000.125 if i < 3 else 1770100000.375, student_id=owner,
                           expected_exam_id=exam["id"] if owner == two else None,
                           explanation={"hint": str(i)})
        labels = {a["student_id"]: a["label"] for a in list_student_accounts()}
        files = {
            "csv": (export_csv(), "csv"),
            "json": (json.dumps(export_attempts()), "json"),
            "full": (json.dumps(export_backup_json()), "json"),
        }
        for fmt in ("csv", "json"):
            self.assertNotIn("print(", files[fmt][0])
            self.assertNotIn("password_hash", files[fmt][0])
        for order in permutations(files):
            with self.subTest(order=order), tempfile.TemporaryDirectory() as target:
                reset_ready()
                os.environ["CHECKER_DB"] = str(Path(target) / "target.sqlite3")
                for index, key in enumerate(order):
                    result = import_journal(*files[key])
                    self.assertEqual(result["inserted"], 4 if not index else 0)
                    if key == "full":
                        self.assertEqual(result["enriched"], 4 if index else 0)
                    self.assertEqual({a["student_id"]: a["label"] for a in list_student_accounts()}, labels)
                self.assertEqual(import_journal(*files["full"])["enriched"], 0)
                after = export_backup_json()
                attempts = after["attempts"]
                self.assertEqual([r["student_id"] for r in attempts], [two, two, one, two])
                self.assertEqual([r["code"] for r in attempts], [f"print({i})" for i in range(4)])
                self.assertEqual([json.loads(r["explanation_json"])["hint"] for r in attempts], list("0123"))
                self.assertEqual([r["attempt_no"] for r in attempts], [1, 2, 1, 3])
                for row in attempts:
                    self.assertEqual(row["exam_id"], after["exams"][0]["id"] if row["student_id"] == two else None)
                reset_ready()

    def test_restore_keeps_blank_and_repeated_programs_at_exactly_the_same_time(self):
        from checker.store import record_solution_view

        sid = create_student_session("Вера")["student_id"]
        programs = ["", "print(1)", "print(1)", "print(2)"]
        for code in programs:
            record_attempt("Вера", "sum-two", "fail", 0, 2, "Ошибка", code, student_id=sid, ts=1770100000.1)
            record_solution_view("Вера", "sum-two", student_id=sid, ts=1770100000.1)
        csv_text, backup = export_csv(), export_backup_json()
        for flat_first in (True, False):
            with self.subTest(flat_first=flat_first), tempfile.TemporaryDirectory() as target:
                reset_ready()
                os.environ["CHECKER_DB"] = str(Path(target) / "target.sqlite3")
                if flat_first:
                    self.assertEqual(import_journal(csv_text, "csv")["inserted"], 4)
                for index in range(2):
                    result = restore_backup_json(backup)
                    if index:
                        self.assertEqual((result["inserted"], result["enriched"]), (0, 0))
                    rows = export_backup_json()
                    self.assertEqual([r["code"] for r in rows["attempts"]], programs)
                    self.assertEqual(len(rows["solution_views"]), 4)
                    self.assertEqual(import_journal(csv_text, "csv")["inserted"], 0)
                reset_ready()

    def test_old_ambiguous_upload_and_corrupt_backup_are_atomic(self):
        first = create_student_session("Тёзка")
        create_student_session("Тёзка")
        old = "время;ученик;задача;статус\n2026-01-02 12:00:00;Новый;sum-two;ok\n2026-01-02 12:00:00;Тёзка;sum-two;ok\n"
        with self.assertRaises(AmbiguousJournalStudent):
            import_journal(old, "csv")
        backup = export_backup_json()
        backup["students"].append({"id": "person", "display_name": "Новый"})
        backup["solution_views"].append({"ts": 100, "student": "Новый"})
        with self.assertRaises(ValueError):
            restore_backup_json(backup)
        self.assertEqual(len(list_student_accounts()), 2)
        self.assertEqual(export_attempts(), [])
        self.assertIsNotNone(get_student_session(first["token"]))

    def test_protected_namesakes_require_distinct_logins_when_merging_classrooms(self):
        incoming = register_student("Ира", "pass-incoming")
        record_attempt("Ира", "sum-two", "ok", 1, 1, "ok", "print(1)", student_id=incoming["student_id"])
        flat, backup = export_csv(), export_backup_json()
        with tempfile.TemporaryDirectory() as target:
            reset_ready()
            os.environ["CHECKER_DB"] = str(Path(target) / "target.sqlite3")
            local = register_student("ИРА", "pass-local")
            import_journal(flat)
            self.assertEqual(login_student("Ира", "pass-local")["student_id"], local["student_id"])
            with self.assertRaises(JournalLoginConflict) as conflict:
                restore_backup_json(backup)
            self.assertEqual(conflict.exception.conflicts, [{"id": incoming["student_id"], "name": "Ира"}])
            self.assertEqual(export_backup_json()["attempts"][0]["code"], "")
            backup["students"][0]["display_name"] = "Ира Б"
            self.assertEqual(restore_backup_json(backup)["enriched"], 1)
            self.assertEqual(login_student("Ира", "pass-local")["student_id"], local["student_id"])
            self.assertEqual(login_student("Ира Б", "pass-incoming")["student_id"], incoming["student_id"])
            backup["students"][0]["display_name"] = "Ира"
            self.assertEqual(restore_backup_json(backup)["inserted"], 0)
            self.assertEqual(export_attempts()[0]["student"], "Ира Б")
            reset_ready()

    def test_preexisting_duplicate_password_accounts_never_pick_an_arbitrary_identity(self):
        one = register_student("Оля", "temporary")
        two = create_student_session("Оля")
        with closing(sqlite3.connect(self.tmp.name)) as conn, conn:
            conn.execute("UPDATE students SET password_hash = ? WHERE id = ?", (hash_pin("temporary"), two["student_id"]))
        with self.assertRaises(StudentAuthError) as error:
            login_student("Оля", "temporary")
        self.assertEqual(error.exception.code, "teacher")
        self.assertIsNotNone(get_student_session(one["token"]))
        self.assertIsNotNone(get_student_session(two["token"]))

    def test_sqlite_backup_roundtrip(self):
        record_attempt("Oleg", "sum-two", "fail", 0, 2, "no", "print(0)")
        dest = Path(self.tmp.name + ".copy")
        sqlite_backup(dest)
        restore_sqlite(dest)
        dest.unlink(missing_ok=True)

    def test_restore_rejects_wrong_schema_version(self):
        record_attempt("Vera", "sum-two", "ok", 5, 5, "ok", "print(2)")
        bad = Path(self.tmp.name + ".bad")
        conn = sqlite3.connect(str(bad))
        try:
            conn.execute(
                "CREATE TABLE attempts (id INTEGER PRIMARY KEY, ts REAL, student TEXT,"
                " problem_id TEXT, status TEXT, passed INT, total INT, message TEXT, code TEXT)"
            )
            conn.execute("PRAGMA user_version = 1")
            conn.commit()
        finally:
            conn.close()
        with self.assertRaises(RuntimeError):
            restore_sqlite(bad)
        bad.unlink(missing_ok=True)
        # Live journal must survive the failed restore.
        self.assertGreaterEqual(len(list_attempts(student="Vera")), 1)

    def test_restore_rejects_broken_foreign_keys(self):
        record_attempt("Gleb", "sum-two", "ok", 5, 5, "ok", "print(3)")
        bad = Path(self.tmp.name + ".fk")
        sqlite_backup(bad)
        # Point an attempt at a student row that does not exist.
        conn = sqlite3.connect(str(bad))
        try:
            conn.execute("PRAGMA foreign_keys=OFF")
            conn.execute("UPDATE attempts SET student_id = 'ghost-student' WHERE student_id IS NOT NULL")
            conn.commit()
        finally:
            conn.close()
        with self.assertRaises(RuntimeError):
            restore_sqlite(bad)
        bad.unlink(missing_ok=True)
        self.assertGreaterEqual(len(list_attempts(student="Gleb")), 1)

    def test_restore_rejects_non_sqlite_file(self):
        junk = Path(self.tmp.name + ".junk")
        junk.write_bytes(b"not a database at all")
        with self.assertRaises(RuntimeError):
            restore_sqlite(junk)
        junk.unlink(missing_ok=True)


class RunnerContractTests(unittest.TestCase):
    def tearDown(self):
        set_runner(None)
        reset_config()

    def test_judge0_batch_without_expected_output(self):
        created = {}

        class Resp:
            def __init__(self, payload, status=200):
                self._payload = json.dumps(payload).encode("utf-8")
                self.status = status

            def read(self):
                return self._payload

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        class Opener:
            def open(self, req, timeout=0):
                url = req.full_url
                if req.get_method() == "POST" and "/submissions/batch" in url:
                    body = json.loads(req.data.decode("utf-8"))
                    created["body"] = body
                    return Resp([{"token": "aaa"}])
                if req.get_method() == "GET" and "/submissions/batch" in url:
                    return Resp(
                        {
                            "submissions": [
                                {
                                    "token": "aaa",
                                    "status_id": 3,
                                    "stdout": "NQo=",
                                    "stderr": "",
                                    "exit_code": 0,
                                }
                            ]
                        }
                    )
                raise AssertionError(url)

        os.environ["JUDGE0_URL"] = "https://judge.example.internal"
        os.environ["JUDGE0_AUTH_TOKEN"] = "secret"
        reset_config()
        from checker.config import get_config

        runner = Judge0Runner(get_config(), opener=Opener())
        results = runner.run_many([ExecutionRequest(source="print(1)\n", stdin="", timeout_seconds=1.0)])
        self.assertEqual(results[0].returncode, 0)
        submission = created["body"]["submissions"][0]
        self.assertNotIn("expected_output", submission)
        self.assertFalse(submission["enable_network"])
        os.environ.pop("JUDGE0_URL", None)
        os.environ.pop("JUDGE0_AUTH_TOKEN", None)

    def test_ipaddress_exceptions_keep_the_student_line_and_type(self):
        from checker.runner import parse_traceback

        for name in ("NetmaskValueError", "AddressValueError"):
            trace = f'  File "student.py", line 3, in <module>\nipaddress.{name}: invalid'
            self.assertEqual(parse_traceback(trace), (name, 3, "invalid"))

    def test_judge0_prefers_the_innermost_student_frame_over_the_file_launcher(self):
        from checker.runner import parse_traceback

        trace = (
            '  File "/box/script.py", line 105, in <module>\n'
            '  File "student.py", line 7, in <module>\n'
            '  File "student.py", line 2, in read_table\n'
            '  File "/box/script.py", line 23, in _resolve\n'
            'FileNotFoundError: attachment'
        )
        self.assertEqual(parse_traceback(trace), ("FileNotFoundError", 2, "attachment"))
        standalone = '  File "/box/script.py", line 4, in <module>\nValueError: bad input'
        self.assertEqual(parse_traceback(standalone), ("ValueError", 4, "bad input"))

    def test_judge0_file_submission_runs_with_the_same_inputs_as_local_python(self):
        import base64
        import subprocess
        import sys
        import zipfile

        from checker.problems import get_problem
        from checker.sandbox import run_student

        # Execute the actual payload locally. Checking the HTTP envelope alone
        # misses failures while rendering the launcher or resolving file names.
        runner = Judge0Runner(opener=MagicMock())
        files = get_problem("ege3-160").data_files
        source = (
            "for path in ['Товар.csv', r'C:\\ЕГЭ\\Магазин.csv', '/tmp/ЕГЭ/Движение_товаров.csv']:\n"
            "    print(open(path).readline().split(';')[0])\n"
        )
        expected = ["Артикул", "ID магазина", "ID операции"]
        request = ExecutionRequest(source, "", 3.0, tuple(files))
        payload = runner._submission(request)
        self.assertNotIn("expected_output", payload)
        self.assertFalse(payload["enable_network"])
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            with zipfile.ZipFile(io.BytesIO(base64.b64decode(payload["additional_files"]))) as archive:
                self.assertCountEqual(archive.namelist(), ["student.py", *(Path(f).name for f in files)])
                self.assertTrue(all(f.compress_type == zipfile.ZIP_DEFLATED for f in archive.infolist()))
                for name in archive.namelist():
                    (folder / name).write_bytes(archive.read(name))
            (folder / "main.py").write_bytes(base64.b64decode(payload["source_code"]))
            result = subprocess.run(
                [sys.executable, "-IB", "main.py"], cwd=folder, capture_output=True, timeout=5
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.decode("utf-8").splitlines(), expected)
            (folder / "student.py").write_text("print(open('typo.csv').readline())", encoding="utf-8")
            wrong = subprocess.run(
                [sys.executable, "-IB", "main.py"], cwd=folder, capture_output=True, timeout=5
            )
            self.assertNotEqual(wrong.returncode, 0)
            self.assertIn(b"FileNotFoundError", wrong.stderr)
            self.assertEqual(wrong.stdout, b"")
        local = run_student(source, "", timeout=3.0, files=files)
        self.assertEqual(local.returncode, 0, local.stderr)
        self.assertEqual(local.stdout.splitlines(), expected)

    def test_private_judge0_language_ready(self):
        url = os.environ.get("JUDGE0_INTEGRATION_URL")
        token = os.environ.get("JUDGE0_INTEGRATION_TOKEN")
        if not url or not token:
            self.skipTest("private Judge0 endpoint is not configured")
        os.environ["JUDGE0_URL"] = url
        os.environ["JUDGE0_AUTH_TOKEN"] = token
        reset_config()
        from checker.config import get_config
        from checker.judge0 import Judge0Runner

        ok, detail = Judge0Runner(get_config()).ready()
        self.assertTrue(ok, detail)

    def test_judge0_https_required_in_production(self):
        os.environ["CHECKER_ENV"] = "production"
        os.environ["JUDGE0_URL"] = "http://judge.example.internal"
        os.environ["JUDGE0_AUTH_TOKEN"] = "secret"
        reset_config()
        from checker.config import get_config

        runner = Judge0Runner(get_config(), opener=MagicMock())
        with self.assertRaises(RunnerError):
            runner.run_many([ExecutionRequest(source="print(1)\n", stdin="", timeout_seconds=1.0)])
        os.environ["CHECKER_ENV"] = "test"
        os.environ.pop("JUDGE0_URL", None)
        os.environ.pop("JUDGE0_AUTH_TOKEN", None)
        reset_config()


class PerimeterApiTests(unittest.TestCase):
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

    def _raw(self, method, path, body=b"", headers=None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=30)
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        raw = response.read()
        conn.close()
        try:
            data = json.loads(raw.decode("utf-8")) if raw else {}
        except json.JSONDecodeError:
            data = raw.decode("utf-8")
        return response.status, data

    def _json(self, method, path, body=None, cookie="", csrf=""):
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
        return self._raw(method, path, payload or b"", extra)

    def test_negative_content_length_rejected(self):
        status, data = self._raw("POST", "/api/check", b"{}", {"Content-Length": "-3", "Content-Type": "application/json"})
        self.assertEqual(status, 400)

    def test_csrf_required_for_check(self):
        status, headers_data = self._json("POST", "/api/student/register", {"student": "Csrf User", "password": "test-pass"})
        self.assertEqual(status, 200)
        cookie = ""
        # headers not returned; use second request via HTTPConnection in _json without csrf
        conn = HTTPConnection("127.0.0.1", self.port, timeout=30)
        payload = json.dumps({"student": "Csrf User", "password": "test-pass"}).encode("utf-8")
        conn.request("POST", "/api/student/login", body=payload, headers={"Content-Type": "application/json", "Content-Length": str(len(payload))})
        response = conn.getresponse()
        raw = json.loads(response.read().decode("utf-8"))
        cookie = ""
        for key, value in response.getheaders():
            if key.lower() == "set-cookie" and value.startswith("student="):
                cookie = value.split(";", 1)[0]
        conn.close()
        status, data = self._json("POST", "/api/check", {"problem_id": "sum-two", "code": "print(1)"}, cookie=cookie)
        self.assertEqual(status, 403)

    def test_exam_restore_does_not_need_second_start(self):
        payload = json.dumps({"student": "Exam Restore", "password": "test-pass"}).encode("utf-8")
        conn = HTTPConnection("127.0.0.1", self.port, timeout=30)
        conn.request("POST", "/api/student/register", body=payload, headers={"Content-Type": "application/json", "Content-Length": str(len(payload))})
        response = conn.getresponse()
        data = json.loads(response.read().decode("utf-8"))
        cookie = ""
        for key, value in response.getheaders():
            if key.lower() == "set-cookie" and value.startswith("student="):
                cookie = value.split(";", 1)[0]
        conn.close()
        status, exam = self._json("POST", "/api/exam", {"action": "start", "topic": "ЕГЭ 17"}, cookie=cookie, csrf=data["csrf"])
        self.assertEqual(status, 200)
        first_ids = exam["problem_ids"]
        status, me = self._json("GET", "/api/student/me", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(me["exam"]["problem_ids"], first_ids)
        status, again = self._json("POST", "/api/exam", {"action": "start", "topic": "ЕГЭ 17"}, cookie=cookie, csrf=data["csrf"])
        self.assertEqual(status, 200)
        self.assertEqual(again["problem_ids"], first_ids)


class PeerClosedTests(unittest.TestCase):
    def test_open_socket_is_live_and_a_closed_peer_is_gone(self):
        import socket

        left, right = socket.socketpair()
        try:
            self.assertFalse(peer_closed(left))
            right.close()
            self.assertTrue(peer_closed(left))
        finally:
            left.close()


if __name__ == "__main__":
    unittest.main()
