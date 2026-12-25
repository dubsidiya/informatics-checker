# -*- coding: utf-8 -*-
import csv
import io
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

os.environ["CHECKER_ENV"] = "test"
os.environ["CHECKER_RUNNER"] = "local"
os.environ.setdefault("TEACHER_PIN", "test-teacher-pin")

from checker.explain import deepen_explanation
from checker.grade import grade_solution
from checker.problems import canonical_id, distinct_problems, get_problem, list_summaries, list_topics
from checker.solutions import solution_source
from checker.migrations import CURRENT_SCHEMA_VERSION, _MIGRATIONS, migrate, schema_version
from checker.store import (
    DuplicateSubmission,
    checked_submission,
    create_student_session,
    export_attempts,
    export_backup_json,
    export_csv,
    get_attempt,
    get_student_session,
    import_journal,
    record_attempt,
    record_solution_view,
    reset_ready,
    revoke_student_session,
    start_exam,
    live_exam,
    pick_exam_ids,
    failed_attempt_count,
    student_progress,
    student_exam,
    summarize,
    update_exam,
)
from checker.topics import list_topic_cards, retry_how, topic_brief


class TopicBriefTests(unittest.TestCase):
    def test_catalog_and_new_exams_have_no_identical_tasks(self):
        summaries = list_summaries()
        self.assertEqual(len(summaries), sum(card["count"] for card in list_topic_cards()))
        self.assertEqual(len(summaries), len(distinct_problems()))
        displayed = {item["id"] for item in summaries}
        for topic in list_topics():
            for seed in range(100):
                ids = pick_exam_ids(topic, "test", str(seed))
                self.assertEqual(len(ids), 8, (topic, seed))
                self.assertTrue(set(ids) <= displayed)
                tasks = [get_problem(pid) for pid in ids]
                signatures = {(p.statement, p.input_format, p.output_format, tuple(p.files),
                               tuple((t.stdin, t.stdout, t.file) for t in p.tests)) for p in tasks}
                self.assertEqual(len(signatures), 8, (topic, seed, ids))

    def test_ege17_has_pair_hint(self):
        card = topic_brief("\u0415\u0413\u042d 17")
        blob = card["what"] + " ".join(card["steps"]) + card["watch"]
        self.assertIn("\u043f\u0430\u0440", blob.lower())
        self.assertGreaterEqual(len(card["steps"]), 3)

    def test_catalog_covers_ege_topics(self):
        names = {item["topic"] for item in list_topic_cards()}
        for topic in (
            "\u0415\u0413\u042d 1",
            "\u0415\u0413\u042d 3",
            "\u0415\u0413\u042d 4",
            "\u0415\u0413\u042d 6",
            "\u0415\u0413\u042d 7",
            "\u0415\u0413\u042d 10",
            "\u0415\u0413\u042d 11",
            "\u0415\u0413\u042d 12",
            "\u0415\u0413\u042d 8",
            "\u0415\u0413\u042d 9",
            "\u0415\u0413\u042d 13",
            "\u0415\u0413\u042d 14",
            "\u0415\u0413\u042d 16",
            "\u0415\u0413\u042d 17",
            "\u0415\u0413\u042d 23",
            "\u0415\u0413\u042d 25",
            "\u0415\u0413\u042d 22",
        ):
            self.assertIn(topic, names)


class RetryExplainTests(unittest.TestCase):
    def test_third_try_does_not_glue_advice_into_how(self):
        problem = get_problem("sum-two")
        result = grade_solution(problem, "a, b = input().split()\nprint(a + b)\n")
        self.assertEqual(result.status, "fail")
        first = result.explanation.how
        deepen_explanation(problem, result, 3)
        self.assertEqual(result.tries, 3)
        self.assertEqual(result.explanation.how, first)
        self.assertNotIn("уже проверял", result.explanation.how)
        self.assertNotIn("уже проверялась", result.explanation.how)
        self.assertNotIn("Разбор ещё проще", result.explanation.how)
        self.assertIn("Разбор ещё проще", result.explanation.retry)
        self.assertNotIn("Разбор ещё проще", result.explanation.thought)

    def test_syntax_retry_skips_the_run_recipe(self):
        problem = get_problem("sum-two")
        result = grade_solution(problem, "print(\n")
        self.assertEqual(result.status, "syntax")
        deepen_explanation(problem, result, 3)
        self.assertIn("уже проверялась", result.explanation.retry)
        self.assertNotIn("Ты уже проверял", result.explanation.retry)
        self.assertNotIn("Разбор ещё проще", result.explanation.retry)
        self.assertNotIn("Разбор ещё проще", result.explanation.thought)

    def test_retry_how_empty_on_first(self):
        problem = get_problem("sum-two")
        self.assertEqual(retry_how(problem, 1), "")


class StoreClassroomTests(unittest.TestCase):
    def setUp(self):
        self.prev = os.environ.get("CHECKER_DB")
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        os.environ["CHECKER_DB"] = self.tmp.name
        reset_ready()

    def tearDown(self):
        reset_ready()
        if self.prev is None:
            os.environ.pop("CHECKER_DB", None)
        else:
            os.environ["CHECKER_DB"] = self.prev
        Path(self.tmp.name).unlink(missing_ok=True)
        for extra in (self.tmp.name + "-wal", self.tmp.name + "-shm"):
            Path(extra).unlink(missing_ok=True)

    def test_submission_receipt_rolls_back_duplicate_and_outlives_bounded_detail_cache(self):
        sid = create_student_session("Отправка")["student_id"]
        details = {"status": "fail", "tests": [{"index": 0}], "marker": "public details"}

        def record(i, extra=details):
            return record_attempt("Отправка", "sum-two", "fail", 0, 5, "Ошибка", "print(0)",
                                  student_id=sid, submission_id=f"{i:032x}", public_result=extra,
                                  explanation={"headline": "Ошибка в выражении"})

        def replay(i):
            return checked_submission(sid, f"{i:032x}", "sum-two", "print(0)", None)

        first = record(0)
        with self.assertRaises(DuplicateSubmission):
            record(0)
        self.assertEqual(student_progress("Отправка", student_id=sid)["attempts"], 1)
        self.assertEqual(replay(0)["tests"], details["tests"])
        for i in range(1, 257):
            record(i)
        old = replay(0)
        self.assertEqual(old["attempt_id"], first)
        self.assertEqual(old["tests"], [])
        self.assertEqual(old["explanation"]["headline"], "Ошибка в выражении")
        self.assertEqual(replay(1)["tests"], details["tests"])
        record(257, dict(details, marker="я" * 32768))
        self.assertEqual(replay(257)["tests"], [])
        self.assertEqual(student_progress("Отправка", student_id=sid)["attempts"], 258)
        backup = json.dumps(export_backup_json())
        self.assertNotIn("submission_id", backup)
        self.assertNotIn("public details", backup)

    def test_progress_counts_fails(self):
        record_attempt("Masha", "sum-two", "fail", 0, 2, "no", "print(1)")
        record_attempt("Masha", "sum-two", "fail", 1, 2, "no", "print(1)")
        progress = student_progress("Masha")
        self.assertEqual(progress["problems"]["sum-two"]["fails"], 2)
        self.assertFalse(progress["problems"]["sum-two"]["solved"])

    def test_stuck_after_three_fails(self):
        for _ in range(3):
            record_attempt("Petya", "sum-two", "fail", 0, 2, "no", "print(1)")
        board = summarize()
        self.assertTrue(any(item["student"] == "Petya" for item in board["stuck"]))

    def test_journal_counts_views_per_pupil_and_period_beyond_the_activity_feed(self):
        first, second = [create_student_session("Саша")["student_id"] for _ in range(2)]
        for sid in (first, second):
            record_attempt("Саша", "sum-two", "fail", 0, 2, "no", "print(0)", student_id=sid, ts=100)
        start_exam("Саша", "ЕГЭ 17", student_id=first)
        record_solution_view("Саша", "sum-two", student_id=first, ts=50)
        for i in range(201):
            record_solution_view("Саша", "sum-two", student_id=second, ts=101 + i)

        def counts(board):
            return {p["id"]: p["problems"]["sum-two"]["solution_views"] for p in board["students"]}

        board = summarize()
        self.assertEqual(counts(board), {first: 1, second: 201})
        labels = {p["id"]: p["name"] for p in board["students"]}
        self.assertNotEqual(labels[first], labels[second])
        self.assertEqual(board["exams"]["live"][0]["student"], labels[first])
        self.assertEqual(board["exams"]["live"][0]["student_id"], first)
        self.assertEqual(len(board["solution_views"]), 200)
        self.assertEqual({v["student"] for v in board["solution_views"]}, {labels[second]})
        self.assertEqual(counts(summarize(since=100)), {first: 0, second: 201})
        self.assertEqual(len(summarize(since=300)["solution_views"]), 2)

    def test_same_name_sessions_do_not_share_progress(self):
        first = create_student_session("Саша")
        second = create_student_session("Саша")
        self.assertNotEqual(first["student_id"], second["student_id"])
        self.assertIsNotNone(get_student_session(first["token"]))
        self.assertIsNotNone(get_student_session(second["token"]))
        record_attempt(
            "Саша",
            "sum-two",
            "ok",
            2,
            2,
            "ok",
            "print(1)",
            student_id=first["student_id"],
            student_session_id=first["session_id"],
        )
        self.assertIn("sum-two", student_progress("Саша", student_id=first["student_id"])["solved"])
        self.assertNotIn("sum-two", student_progress("Саша", student_id=second["student_id"])["solved"])
        record_attempt(
            "Саша",
            "sum-1-n",
            "fail",
            0,
            2,
            "no",
            "print(0)",
            student_id=second["student_id"],
            student_session_id=second["session_id"],
        )
        board = summarize()
        names = [item["name"] for item in board["students"]]
        self.assertIn("Саша · 1", names)
        self.assertIn("Саша · 2", names)

    def test_returning_pupil_reuses_expired_identity(self):
        first = create_student_session("Саша")
        record_attempt(
            "Саша",
            "sum-two",
            "ok",
            2,
            2,
            "ok",
            "print(1)",
            student_id=first["student_id"],
        )
        revoke_student_session(first["token"])
        again = create_student_session("Саша")
        self.assertEqual(again["student_id"], first["student_id"])
        self.assertIn("sum-two", student_progress("Саша", student_id=again["student_id"])["solved"])

    def test_explanation_is_stored_for_the_teacher(self):
        attempt_id = record_attempt(
            "Masha",
            "sum-two",
            "fail",
            0,
            2,
            "no",
            "print(1)",
            explanation={"headline": "Складываются строки", "what": "23", "why": "str", "how": "int"},
        )
        saved = get_attempt(attempt_id)
        self.assertEqual(saved["explanation"]["headline"], "Складываются строки")
        self.assertEqual(saved["code"], "print(1)")

    def test_schema_v7_gains_explanation_column(self):
        reset_ready()
        Path(self.tmp.name).unlink(missing_ok=True)
        conn = sqlite3.connect(self.tmp.name)
        try:
            conn.execute("BEGIN")
            for target in range(1, 8):
                _MIGRATIONS[target](conn)
                conn.execute(f"PRAGMA user_version = {target}")
            conn.commit()
            self.assertEqual(schema_version(conn), 7)
            columns = {row[1] for row in conn.execute("PRAGMA table_info(attempts)")}
            self.assertNotIn("explanation_json", columns)
            migrate(conn)
            self.assertEqual(schema_version(conn), CURRENT_SCHEMA_VERSION)
            columns = {row[1] for row in conn.execute("PRAGMA table_info(attempts)")}
            self.assertIn("explanation_json", columns)
            self.assertIn("client_key", {row[1] for row in conn.execute("PRAGMA table_info(control_sittings)")})
        finally:
            conn.close()

    def test_duplicate_attempts_are_merged_without_rewriting_history(self):
        old = "author-ege26-39"
        current = canonical_id(old)
        self.assertNotEqual(old, current)
        attempt = record_attempt("Иван", old, "fail", 0, 3, "", "")
        record_attempt("Иван", current, "ok", 3, 3, "", "")
        self.assertEqual(get_attempt(attempt)["problem_id"], old)
        self.assertEqual(student_progress("Иван")["solved"], [current])
        self.assertEqual(failed_attempt_count("Иван", current), 1)
        self.assertEqual(summarize()["students"][0]["problems"][current]["attempts"], 2)

    def test_active_exam_and_journal_keep_archived_task(self):
        name, topic = "Пробный ученик", "ЕГЭ 13"
        sid = create_student_session(name)["student_id"]
        old = "author-ege13-03"
        ids = [old, *pick_exam_ids(topic, sid, "seed")[:7]]
        with patch("checker.store.pick_exam_ids", return_value=ids):
            exam = start_exam(name, topic, student_id=sid)
        self.assertEqual([p["id"] for p in live_exam(sid)["archived_problems"]], [old])
        record_attempt(name, old, "ok", 1, 1, "", "", student_id=sid, expected_exam_id=exam["id"])
        self.assertEqual(start_exam(name, topic, student_id=sid)["solved_ids"], [old])
        self.assertEqual([p["id"] for p in summarize()["archived_problems"]], [old])

    def test_exam_counts_only_this_sitting_and_restores_solved_ids(self):
        name = "Пробный ученик"
        sid = create_student_session(name)["student_id"]
        topic = "ввод-вывод"
        for p in distinct_problems():
            if p.topic == topic:
                record_attempt(name, p.id, "ok", 1, 1, "", "", student_id=sid)
        exam = start_exam(name, topic, student_id=sid)
        self.assertEqual(exam["solved_ids"], [])
        first = exam["problem_ids"][0]
        update_exam(name, student_id=sid, skip_problem=first)
        record_attempt(name, first, "ok", 1, 1, "", "", student_id=sid, expected_exam_id=exam["id"])
        for view in (update_exam(name, student_id=sid), live_exam(sid), start_exam(name, topic, student_id=sid)):
            self.assertEqual(view["solved_ids"], [first])
            self.assertEqual(view["solved"], 1)
            self.assertEqual(view["skipped_ids"], [])
        for pid in exam["problem_ids"][1:]:
            record_attempt(name, pid, "ok", 1, 1, "", "", student_id=sid, expected_exam_id=exam["id"])
        self.assertIsNone(live_exam(sid))
        self.assertEqual(student_exam(sid, exam["id"])["status"], "done")
        self.assertEqual(summarize()["exams"]["recent"][0]["solved"], len(exam["problem_ids"]))
        new = start_exam(name, topic, student_id=sid)
        self.assertNotEqual(new["id"], exam["id"])
        self.assertIsNone(update_exam(name, student_id=sid, status="left", exam_id=exam["id"]))
        self.assertEqual(live_exam(sid)["solved_ids"], [])

    def test_exam_journal_and_progress_roll_back_together(self):
        name = "Сбой журнала"
        sid = create_student_session(name)["student_id"]
        exam = start_exam(name, "ввод-вывод", student_id=sid)
        pid = exam["problem_ids"][0]
        with patch("checker.store._save_exam_progress", side_effect=sqlite3.OperationalError):
            with self.assertRaises(sqlite3.OperationalError):
                record_attempt(name, pid, "ok", 1, 1, "", "", student_id=sid,
                               expected_exam_id=exam["id"], submission_id="0" * 32)
        self.assertEqual(live_exam(sid)["solved_ids"], [])
        self.assertFalse(summarize()["recent"])
        self.assertIsNone(checked_submission(sid, "0" * 32, pid, "", exam["id"]))

    def test_exam_live_and_finish(self):
        exam = start_exam("Anya", "\u0415\u0413\u042d 17")
        self.assertEqual(exam["status"], "live")
        self.assertEqual(exam["total"], 8)
        self.assertEqual(len(exam["problem_ids"]), 8)
        live = summarize()["exams"]["live"]
        self.assertEqual(live[0]["student"], "Anya")
        done = update_exam("Anya", status="done")
        self.assertEqual(done["status"], "done")
        self.assertFalse(summarize()["exams"]["live"])

    def test_import_retains_multiple_attempts_in_a_single_second(self):
        for mode in ("csv", "json"):
            if mode == "csv":
                line = "2024-01-02 10:00:00;CSV Pupil;sum-two;fail;0;5;error\n"
                raw = "время;ученик;задача;статус;пройдено;всего;сообщение\n" + line + line
            else:
                raw = json.dumps([
                    dict(ts=1704189600.1 + i * 0.1, student="JSON Pupil", problem_id="sum-two", status="fail")
                    for i in range(2)
                ])
            self.assertEqual(import_journal(raw, mode)["inserted"], 2)
            self.assertEqual(import_journal(raw, mode)["inserted"], 0)

    def test_csv_and_json_export_the_same_complete_history(self):
        create_student_session("Тест")
        with closing(sqlite3.connect(self.tmp.name)) as conn, conn:
            conn.executemany(
                """INSERT INTO attempts(ts, student, problem_id, status, passed, total, message, code)
                   VALUES (1700000000, 'Тест', 'sum-two', 'ok', 5, 5, ?, 'private')""",
                [(f"строка; {i}\nготово",) for i in range(4001)],
            )
        attempts = export_attempts()
        rows = list(csv.DictReader(io.StringIO(export_csv().lstrip("\ufeff")), delimiter=";"))
        self.assertEqual(len(rows), 4001)
        self.assertEqual([row["сообщение"] for row in rows], [row["message"] for row in attempts])
        self.assertEqual(rows[-1]["сообщение"], "строка; 0\nготово")
        self.assertNotIn("private", export_csv(limit=2))

    def test_import_csv_roundtrip(self):
        header = "\u0432\u0440\u0435\u043c\u044f;\u0443\u0447\u0435\u043d\u0438\u043a;\u0437\u0430\u0434\u0430\u0447\u0430;\u0441\u0442\u0430\u0442\u0443\u0441;\u043f\u0440\u043e\u0439\u0434\u0435\u043d\u043e;\u0432\u0441\u0435\u0433\u043e;\u0441\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u0435"
        csv_text = "\ufeff" + header + "\n2024-01-02 10:00:00;CSV User;sum-two;ok;5;5;ok\n"
        result = import_journal(csv_text, "csv")
        self.assertEqual(result["inserted"], 1)
        board = summarize()
        self.assertTrue(any(item["name"] == "CSV User" for item in board["students"]))


class ClassroomApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        cls.tmp.close()
        os.environ["CHECKER_DB"] = cls.tmp.name
        reset_ready()
        from app import Handler, _teacher_pin
        from checker.http_security import RateLimiter

        # This temporary server has its own clients. Do not spend the login
        # budget of unrelated API tests that also bind to the loopback IP.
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
        os.environ.pop("CHECKER_DB", None)
        Path(cls.tmp.name).unlink(missing_ok=True)
        for extra in (cls.tmp.name + "-wal", cls.tmp.name + "-shm"):
            Path(extra).unlink(missing_ok=True)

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

    def _student(self, name, password="test-pass"):
        status, headers, data = self._request(
            "POST", "/api/student/register", {"student": name, "password": password}
        )
        if status != 200:
            status, headers, data = self._request(
                "POST", "/api/student/login", {"student": name, "password": password}
            )
        self.assertEqual(status, 200)
        return self._cookie(headers, "student"), data["csrf"]

    def _login(self):
        status, headers, data = self._request("POST", "/api/teacher/login", {"pin": self.pin})
        self.assertEqual(status, 200)
        cookie = self._cookie(headers, "teacher")
        self.assertTrue(cookie)
        return cookie, data["csrf"]

    def test_topics_endpoint(self):
        status, _, data = self._request("GET", "/api/topics")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(data), 8)
        self.assertIn("steps", data[0])

    def test_exam_completion_and_stale_submission(self):
        cookie, csrf = self._student("Exam Retake")

        def post(path, body, expected=200):
            status, _, data = self._request("POST", path, body, cookie=cookie, csrf=csrf)
            self.assertEqual(status, expected, data)
            return data

        post("/api/exam", {"action": "start", "topic": "unknown"}, 400)
        start = {"action": "start", "topic": "ввод-вывод"}
        exam = post("/api/exam", start)
        ids = exam["problem_ids"]
        self.assertEqual(len(ids), 8)
        for index, pid in enumerate(ids, 1):
            submission = {"exam_id": exam["id"], "problem_id": pid, "code": solution_source(pid),
                          "submission_id": f"{index:032x}"}
            result = post("/api/check", submission)
            self.assertEqual(result["status"], "ok", pid)
            self.assertEqual(result["exam"]["solved_ids"], ids[:index])
            self.assertEqual(result["exam"]["status"], "live" if index < 8 else "done")
            replay = post("/api/check", submission)
            self.assertTrue(replay["replayed"])
            self.assertFalse(replay["practice_assist"])
            self.assertEqual(replay["attempt_id"], result["attempt_id"])
            self.assertEqual(replay["exam"], result["exam"])
            _, _, me = self._request("GET", "/api/student/me", cookie=cookie)
            self.assertTrue(me["student_id"])
            self.assertEqual(me["exam"], result["exam"] if index < 8 else None)

        retake = post("/api/exam", start)
        self.assertNotEqual(retake["id"], exam["id"])
        post("/api/check", submission, 409)
        self.assertEqual(post("/api/exam", start)["solved_ids"], [])

    def test_exam_status_is_private_read_only_and_resumes_original_topic(self):
        cookie, csrf = self._student("Экран зачёта")
        other, _ = self._student("Другой экран")

        def action(**body):
            status, _, reply = self._request("POST", "/api/exam", body, cookie=cookie, csrf=csrf)
            self.assertEqual(status, 200, reply)
            return reply

        exam = action(action="start", topic="ввод-вывод")
        eid, pid = exam["id"], exam["problem_ids"][0]
        first = action(action="skip", problem_id=pid, exam_id=eid)
        url = f"/api/site?exam_id={eid}"
        for visitor in ("", other):
            self.assertEqual(self._request("GET", url, cookie=visitor)[2], {"practice": True})
        state = self._request("GET", url, cookie=cookie)[2]
        self.assertEqual(state, {"practice": True, "exam": {
            "id": eid, "solved_ids": [], "skipped_ids": [pid], "status": "live"}})
        resumed = action(action="start", topic="ЕГЭ 7")
        self.assertEqual(resumed, first)
        action(action="leave", exam_id=eid)
        self.assertNotEqual(action(action="start", topic="ЕГЭ 7")["id"], eid)
        self.assertEqual(self._request("GET", url, cookie=cookie)[2]["exam"]["status"], "left")

    def test_exam_actions_share_a_school_address_without_spending_each_others_starts(self):
        from checker.http_security import RateLimiter
        from checker.config import get_config
        from dataclasses import replace

        def action(s, name, expected=200, **extra):
            status, _, reply = self._request("POST", "/api/exam", {"action": name, **extra},
                                             cookie="student=" + s["token"], csrf=s["csrf"])
            self.assertEqual(status, expected, reply)
            return reply

        pupils = [create_student_session(f"Сеть класса {n}") for n in range(31)]
        config = replace(get_config(), exam_limit=30)
        with patch("app._RATE", RateLimiter()), patch("app.get_config", return_value=config):
            active = [(s, action(s, "start", topic="ввод-вывод")) for s in pupils[:30]]
            action(pupils[-1], "start", expected=429, topic="ввод-вывод")
            for s, exam in active:
                action(s, "skip", exam_id=exam["id"], problem_id=exam["problem_ids"][0])
            # A burst from one pupil cannot consume the other pupils' exits.
            for _ in range(28):
                action(pupils[0], "progress")
            action(pupils[0], "progress", expected=429)
            for s, exam in active[1:]:
                self.assertEqual(action(s, "leave", exam_id=exam["id"])["status"], "left")

    def test_exam_exit_while_grading_never_creates_a_practice_attempt(self):
        cookie, csrf = self._student("Смена зачёта")

        def post(path, body):
            return self._request("POST", path, body, cookie=cookie, csrf=csrf)

        start = {"action": "start", "topic": "ввод-вывод"}
        exam = post("/api/exam", start)[2]
        sid = self._request("GET", "/api/student/me", cookie=cookie)[2]["student_id"]
        pid = exam["problem_ids"][0]
        answer = {"exam_id": exam["id"], "problem_id": pid, "code": solution_source(pid), "submission_id": "a" * 32}

        def grade_and_leave(*args, **kwargs):
            post("/api/exam", {"action": "leave", "exam_id": exam["id"]})
            post("/api/exam", start)
            return grade_solution(*args, **kwargs)

        with patch("app.grade_solution", side_effect=grade_and_leave):
            status, _, response = post("/api/check", answer)
        self.assertEqual(status, 409, response)
        self.assertTrue(response["exam_changed"])
        self.assertNotEqual(live_exam(sid)["id"], exam["id"])
        self.assertEqual(live_exam(sid)["solved_ids"], [])
        self.assertEqual(student_exam(sid, exam["id"])["solved_ids"], [])
        self.assertEqual(student_progress("Смена зачёта", student_id=sid)["attempts"], 0)

    def test_exam_start_and_tries(self):
        cookie, csrf = self._student("Exam User")
        status, _, exam = self._request(
            "POST",
            "/api/exam",
            {
                "action": "start",
                "topic": "\u0415\u0413\u042d 17",
                "ids": ["ege17-271"],
            },
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(status, 200)
        self.assertEqual(exam["status"], "live")
        self.assertEqual(exam["total"], 8)
        self.assertNotEqual(exam["problem_ids"], ["ege17-271"])
        status, _, fail = self._request(
            "POST",
            "/api/check",
            {"problem_id": "sum-two", "code": "a, b = input().split()\nprint(a + b)\n"},
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(status, 200)
        self.assertEqual(fail["tries"], 1)
        status, _, fail2 = self._request(
            "POST",
            "/api/check",
            {"problem_id": "sum-two", "code": "a, b = input().split()\nprint(a + b)\n"},
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(status, 200)
        self.assertEqual(fail2["tries"], 2)
        # The retry nudge sits beside the one step, not inside it: the card
        # shows it above the instruction, and `how` keeps a single next step.
        self.assertIn(
            "уже проверялась",
            fail2["explanation"]["retry"],
        )
        self.assertNotIn("Ты уже проверял", fail2["explanation"]["retry"])
        self.assertNotEqual(fail2["explanation"]["retry"], fail2["explanation"]["thought"])
        self.assertEqual(fail2["explanation"]["how"], fail["explanation"]["how"])

    def test_teacher_period_excludes_older_successes_and_counts_retries(self):
        path = "/api/teacher/summary"
        start = 2_500_000_000.5
        url = f"{path}?since={start}"
        self.assertEqual(self._request("GET", url)[0], 401)
        cookie, _ = self._login()
        for invalid in ("-1", "nan", "inf", "yesterday"):
            self.assertEqual(self._request("GET", f"{path}?since={invalid}", cookie=cookie)[0], 400)
        pid = "ege7-177"

        def save(name, status, delta):
            return record_attempt(name, pid, status, int(status == "ok"), 1, status, "", ts=start + delta)

        previous = save("Earlier", "ok", -0.01)
        save("Earlier", "fail", 0)
        save("Earlier", "syntax", 1)
        latest = save("Earlier", "fail", 1)
        save("Retried", "fail", 2)
        save("Retried", "ok", 3)
        save("Retried", "ok", 4)
        status, _, board = self._request("GET", url, cookie=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(board["total_attempts"], 6)
        self.assertEqual(board["total_students"], 2)
        self.assertEqual([s["student"] for s in board["stuck"]], ["Earlier"])
        self.assertNotIn(previous, [r["id"] for r in board["recent"]])
        cells = {s["name"]: s["problems"][pid] for s in board["students"]}
        self.assertEqual(cells["Earlier"]["best_attempt_id"], latest)
        self.assertEqual(cells["Retried"]["failures"], 1)
        task = board["hard_tasks"][0]
        self.assertEqual((task["solved"], task["successful_attempts"], task["fails"]), (1, 2, 4))
        self.assertEqual(task["success_rate"], 33)
        _, _, board = self._request("GET", path, cookie=cookie)
        cell = next(s for s in board["students"] if s["name"] == "Earlier")["problems"][pid]
        self.assertEqual((cell["best_attempt_id"], cell["attempts"], cell["failures"]), (previous, 4, 3))

    def test_control_history_and_export_keep_pupils_with_the_same_name_separate(self):
        teacher, csrf = self._login()
        name = "Тёзка"
        a = create_student_session(name)["student_id"]
        b = create_student_session(name)["student_id"]
        start = 2_499_000_000
        for sid, seconds, score in [(a, -1, 2), (a, 0, 3), (b, 1, 9), (a, 1, 5)]:
            code = json.dumps([{"id": "14-in-1", "answer": str(score), "code": f"print({score})"}])
            record_attempt(name, "control", "ok" if score >= 8 else "fail", score, 10, "", code,
                           ts=start + seconds, student_id=sid)
        status, _, board = self._request("GET", f"/api/teacher/summary?since={start}", cookie=teacher)
        self.assertEqual(status, 200)
        papers = {r["student_id"]: r for r in board["controls"]["latest"]}
        self.assertEqual((papers[a]["passed"], papers[a]["attempts"]), (5, 2))
        self.assertEqual((papers[b]["passed"], papers[b]["attempts"]), (9, 1))
        self.assertNotEqual(papers[a]["student"], papers[b]["student"])
        self.assertNotIn("print(", str(papers))
        status, _, history = self._request(
            "GET", f"/api/teacher/attempts?student_id={a}&problem_id=control&brief=1", cookie=teacher
        )
        self.assertEqual(status, 200)
        self.assertEqual({row["student_id"] for row in history}, {a})
        self.assertTrue(all("code" not in row for row in history))
        status, _, export = self._request("POST", f"/api/teacher/controls.txt?since={start}",
                                         cookie=teacher, csrf=csrf)
        self.assertEqual(status, 200)
        self.assertIn("print(5)", export)
        self.assertIn("print(9)", export)
        self.assertNotIn("print(3)", export)
        self.assertIn(papers[a]["student"], export)
        self.assertIn(papers[b]["student"], export)
        self.assertEqual(self._request("POST", "/api/teacher/controls.txt?since=nan",
                                       cookie=teacher, csrf=csrf)[0], 400)

    def test_teacher_import_json(self):
        cookie, csrf = self._login()
        payload = [
            {
                "student": "Restored",
                "problem_id": "sum-two",
                "status": "ok",
                "passed": 5,
                "total": 5,
                "message": "ok",
                "ts": 1_700_000_100,
            }
        ]
        status, _, data = self._request(
            "POST",
            "/api/teacher/import",
            {"format": "json", "text": json.dumps(payload)},
            cookie=cookie,
            csrf=csrf,
        )
        self.assertEqual(status, 200)
        self.assertGreaterEqual(data["inserted"], 1)
        status, _, summary = self._request("GET", "/api/teacher/summary", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertTrue(any(item["name"] == "Restored" for item in summary["students"]))
        self.assertIn("stuck", summary)
        self.assertIn("topics", summary)
        self.assertIn("hard_tasks", summary)
        self.assertIn("inactive", summary)
        self.assertIn("exams", summary)
        self.assertIn("solution_views", summary)


if __name__ == "__main__":
    unittest.main()
