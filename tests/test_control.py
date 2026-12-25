# -*- coding: utf-8 -*-
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

os.environ["CHECKER_ENV"] = "test"
os.environ["CHECKER_RUNNER"] = "local"
os.environ.setdefault("TEACHER_PIN", "test-teacher-pin")

from checker.control import (
    BY_ID,
    annotate_review,
    clean_progress,
    compare_output,
    expected_answer,
    grade_variant,
    new_variant,
    normalize_answer,
    papers_text,
    public_task,
    reject_bare_answers,
    review_program,
    tasks,
    validate_submission,
)
from checker.store import reset_ready


def _numbers(name: str) -> list[int]:
    raw = (Path(__file__).resolve().parents[1] / "data" / "control" / name).read_bytes()
    text = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n").decode("utf-8")
    return [int(part) for part in text.split() if part.strip()]


class ControlBankTests(unittest.TestCase):
    def test_compare_only_complete_numeric_output_with_the_pupils_fields(self):
        self.assertEqual(compare_output(" +0003, 11; 012\n19\n", "3 11 12 19"), "match")
        self.assertEqual(compare_output("12 11 19 3", "3 11 12 19"), "different")
        self.assertEqual(compare_output("12 13 14", "13 14"), "different")
        self.assertEqual(compare_output("42", ""), "incomplete")
        self.assertEqual(compare_output("  \n", "12"), "empty")
        for value in ("Ответ 42", "Ответ: 42", "42.0", "[42]", "4_2"):
            self.assertEqual(compare_output(value, "42"), "manual")

    def test_review_uses_archived_data_for_each_task_and_ignores_the_key(self):
        from checker.control import ControlError
        for task in tasks():
            question = public_task(task["id"])
            if task["file"]:
                question["file_version"] = "0" * 64
            parts = task.get("parts") or [{}]
            answers = task["answer"] if task.get("parts") else [task["answer"]]
            rows = [{"id": task["id"], "part": part.get("key"), "answer": value}
                    for part, value in zip(parts, answers)]
            rows[0].update(code="print(input())", stdin="\n42", grading={"expected": "999", "question": question})
            run, fields = review_program(json.dumps(rows), task["id"])
            self.assertEqual(fields, " ".join(answers))
            self.assertEqual(run["stdin"], "\n42")
            self.assertNotIn("expected", run)
            self.assertEqual(run["filename"], task["file"] or "")
            if task.get("parts"):
                rows[1]["answer"] = ""
                self.assertEqual(review_program(json.dumps(rows), task["id"])[1], "")
                with self.assertRaises(ControlError):
                    review_program(json.dumps(rows[:-1]), task["id"])
            del rows[0]["stdin"]
            with self.assertRaises(ControlError):
                review_program(json.dumps(rows), task["id"])

    def test_every_statement_is_readable(self):
        import re

        from checker.control import clarify_statement

        for item in tasks():
            shown = clarify_statement(item["statement"])
            public = public_task(item["id"])["statement"]
            self.assertNotRegex(shown, r"[0-9A-Za-z]_\d{1,2}\b")
            self.assertNotIn("^", shown)
            self.assertNotIn("соседней задаче", public)
            if re.search(r"[0-9A-Za-z]_\d{1,2}\b", item["statement"]):
                self.assertIn("основание системы счисления", shown)
                self.assertTrue(any(ch in shown for ch in "₀₁₂₃₄₅₆₇₈₉"))
            if "^" in item["statement"]:
                self.assertIn("степень", public)
            if item["file"]:
                self.assertIn(item["file"], public)
                self.assertIn("open(", public)
        self.assertIn("−3 // 2 = −2", public_task("16-2-2")["statement"])
        self.assertIn("дважды", public_task("17-1-3")["statement"])
        self.assertIn("за каждую", public_task("17-1-4")["statement"])
        titles = [item["title"] for item in tasks()]
        self.assertEqual(len(titles), len(set(titles)))
        task = BY_ID["14-in-1"]
        self.assertEqual(expected_answer({"title": task["title"]}), task["answer"])
        game = next(item for item in tasks() if item.get("parts"))
        part = game["parts"][1]
        self.assertEqual(
            expected_answer({"title": f"{game['title']} · {part['label']}"}),
            game["answer"][1],
        )
        self.assertEqual(papers_text([]), "Контрольных пока нет.\n")

        mixed = clarify_statement("4B3x1C7_14 + 5xG83F7_17")
        self.assertIn("(4B3x1C7)₁₄", mixed)
        self.assertIn("(5xG83F7)₁₇", mixed)
        self.assertIn("основанием 14", mixed)
        power = clarify_statement("7^170 + 7^100 - x")
        self.assertIn("7¹⁷⁰", power)
        self.assertIn("в степени 170", power)
        self.assertIn("основание уже 17", mixed)

    def test_review_uses_current_bank_statements_for_legacy_rows(self):
        task = BY_ID["17-1-3"]
        rows = [
            {"title": task["title"], "question": {"statement": "stale"}},
            {"title": "Из другого банка", "question": {"statement": "stale"}},
        ]
        existing, unknown = json.loads(annotate_review(json.dumps(rows)))
        self.assertEqual(existing["question"], public_task(task["id"]))
        self.assertNotIn("question", unknown)
        self.assertNotIn("expected", unknown)

    def test_variant_is_ten_balanced_tasks_without_answers(self):
        variant = new_variant("student-1")
        items = variant["tasks"]
        self.assertEqual(len(items), 10)
        self.assertEqual(len({item["id"] for item in items}), 10)
        groups = []
        for item in items:
            self.assertNotIn("answer", item)
            groups.append(BY_ID[item["id"]]["group"])
        self.assertEqual(sorted(groups), ["14", "14", "16", "16", "17", "17", "1921", "1921", "23", "23"])
        games = [BY_ID[item["id"]]["game"] for item in items if BY_ID[item["id"]]["group"] == "1921"]
        self.assertEqual(len(set(games)), 2)
        for item in items:
            task = BY_ID[item["id"]]
            if task["group"] != "1921":
                continue
            self.assertEqual(len(item["parts"]), 3)
            self.assertEqual([part["key"] for part in item["parts"]], ["19", "20", "21"])
            self.assertNotIn("answer", item)

    def test_pass_line_is_eighty_percent(self):
        variant = new_variant("student-2")
        ids = [item["id"] for item in variant["tasks"]]
        answers = {task_id: BY_ID[task_id]["answer"] for task_id in ids}
        full = grade_variant("student-2", variant["token"], answers)
        self.assertTrue(full["passed"])
        self.assertEqual(full["score"], 10)
        self.assertEqual(full["percent"], 100)
        for task_id in ids[:3]:
            answers[task_id] = "0"
        missed = grade_variant("student-2", variant["token"], answers)
        self.assertEqual(missed["score"], 7)
        self.assertEqual(missed["percent"], 70)
        self.assertFalse(missed["passed"])
        answers[ids[2]] = BY_ID[ids[2]]["answer"]
        edge = grade_variant("student-2", variant["token"], answers)
        self.assertEqual(edge["score"], 8)
        self.assertEqual(edge["percent"], 80)
        self.assertTrue(edge["passed"])

    def test_spaces_and_commas_match(self):
        self.assertEqual(normalize_answer(" 28,48 "), "28 48")
        self.assertEqual(normalize_answer("008"), "8")
        variant = new_variant("student-3")
        task_id = next(item["id"] for item in variant["tasks"] if " " in BY_ID[item["id"]]["answer"])
        answer = BY_ID[task_id]["answer"].replace(" ", ",")
        graded = grade_variant("student-3", variant["token"], {task_id: answer})
        self.assertEqual(sum(1 for item in graded["results"] if item["ok"]), 1)

    def test_numeric_zero_and_decimal_fields(self):
        self.assertEqual(normalize_answer(0), "0")
        saved = clean_progress({"answers": {"14-in-1": 0}})
        self.assertEqual(saved["answers"]["14-in-1"], "0")
        self.assertEqual(normalize_answer(None), "")
        self.assertEqual(normalize_answer(" -000 ; +008\u00a0-014 "), "0 8 -14")
        self.assertNotEqual(normalize_answer("1_2"), "12")
        variant = new_variant("decimal-input")
        task_id = next(item["id"] for item in variant["tasks"] if item.get("parts"))
        row = BY_ID[task_id]
        keys = [part["key"] for part in row["parts"]]
        parts = row["answer"].copy()
        parts[0] = "0_" + parts[0]
        for answer in (parts, dict(zip(keys, parts))):
            graded = grade_variant("decimal-input", variant["token"], {task_id: answer})
            mark = next(item for item in graded["results"] if item["id"] == task_id)
            self.assertFalse(mark["ok"])
            self.assertEqual(mark["parts"], [False, True, True])

    def test_foreign_token_is_rejected(self):
        variant = new_variant("student-4")
        with self.assertRaises(Exception):
            grade_variant("student-5", variant["token"], {})
        broken = variant["token"][:-4] + ("aaaa" if not variant["token"].endswith("aaaa") else "bbbb")
        with self.assertRaises(Exception):
            grade_variant("student-4", broken, {})

    def test_game_counts_only_when_all_three_answers_match(self):
        variant = new_variant("three-answers")
        game = next(BY_ID[item["id"]] for item in variant["tasks"] if BY_ID[item["id"]]["group"] == "1921")
        keys = [part["key"] for part in game["parts"]]
        full = {keys[index]: game["answer"][index] for index in range(3)}
        partial = dict(full)
        partial[keys[2]] = "0"
        missed = grade_variant("three-answers", variant["token"], {game["id"]: partial})
        row = next(item for item in missed["results"] if item["id"] == game["id"])
        self.assertEqual(row["parts"], [True, True, False])
        self.assertFalse(row["ok"])
        hit = grade_variant("three-answers", variant["token"], {game["id"]: full})
        row = next(item for item in hit["results"] if item["id"] == game["id"])
        self.assertEqual(row["parts"], [True, True, True])
        self.assertTrue(row["ok"])

    def test_field_check_accepts_all_published_formats_and_never_uses_the_answer_key(self):
        codes = {pid: {"code": "raise RuntimeError('must never run')"} for pid in BY_ID}
        correct = {pid: item["answer"] for pid, item in BY_ID.items()}
        other = {}
        for pid, task in BY_ID.items():
            other[pid] = ["-999", " -0999 ; +888 ", "777"] if task.get("parts") else (
                "00999, -888" if task["group"] == "17" else "+000999"
            )
        with patch("checker.control._open_token", return_value=(list(BY_ID), 0)):
            self.assertEqual(validate_submission("test", "", {"answers": correct, "drafts": codes}), {"issues": []})
            public = {key: {k: v for k, v in task.items() if k != "answer"} for key, task in BY_ID.items()}
            with patch("checker.control.BY_ID", public):
                result = validate_submission("test", "", {"answers": other, "drafts": codes})
                self.assertEqual(result, {"issues": []})

    def test_answer_without_code_does_not_count(self):
        variant = new_variant("bare")
        ids = [item["id"] for item in variant["tasks"]]
        answers = {task_id: BY_ID[task_id]["answer"] for task_id in ids}
        bare = reject_bare_answers(grade_variant("bare", variant["token"], answers), answers, {})
        self.assertEqual(bare["score"], 0)
        self.assertTrue(all(item.get("needs_code") for item in bare["results"]))
        drafts = {task_id: {"code": "print(1)\n"} for task_id in ids}
        kept = reject_bare_answers(grade_variant("bare", variant["token"], answers), answers, drafts)
        self.assertEqual(kept["score"], 10)
        drafts[ids[0]] = {"code": "# только комментарий\n"}
        dropped = reject_bare_answers(grade_variant("bare", variant["token"], answers), answers, drafts)
        self.assertEqual(dropped["score"], 9)
        missed = next(item for item in dropped["results"] if item["id"] == ids[0])
        self.assertTrue(missed["needs_code"])
        self.assertFalse(missed["ok"])

    def test_invalid_python_does_not_count_even_with_the_right_answer(self):
        variant = new_variant("syntax")
        answers = {task["id"]: BY_ID[task["id"]]["answer"] for task in variant["tasks"]}
        for code, issue in [("if (", "syntax"), ("return 42", "syntax"), ("pass", "missing"),
                            ("# only a comment", "missing"), ("42", "missing")]:
            with self.subTest(code=code):
                result = grade_variant("syntax", variant["token"], answers)
                drafts = {key: {"code": code} for key in answers}
                checked = reject_bare_answers(result, answers, drafts)
                self.assertEqual(checked["score"], 0)
                self.assertTrue(all(row["code_issue"] == issue for row in checked["results"]))
                self.assertTrue(all(not any(row.get("parts", [])) for row in checked["results"]))

    def test_late_body_loses_to_the_saved_draft(self):
        from checker.control import submission_for_grade

        old = {"answers": {"14-in-1": "0"}}
        new = {"answers": {"14-in-1": "1"}}
        self.assertEqual(submission_for_grade(old, new, 100, 110)[0], new["answers"])
        self.assertEqual(submission_for_grade(old, new, 100, 130)[0], old["answers"])
        new["drafts"] = {"14-in-1": {"code": "a" * 30001}}
        self.assertEqual(submission_for_grade(old, new, 100, 130)[0], old["answers"])
        ahead = int(__import__("time").time() * 1000) + 10**12
        self.assertLessEqual(clean_progress({"savedAt": ahead})["savedAt"], int(__import__("time").time() * 1000))

    def test_one_student_cannot_spend_the_shared_request_budget(self):
        from checker.http_security import RateLimiter

        limiter = RateLimiter()
        self.assertTrue(limiter.allow_many([("person", 1), ("room", 1)]))
        self.assertFalse(limiter.allow_many([("person", 1), ("room", 10)]))
        self.assertTrue(limiter.allow("room", 2))
        for index in range(30):
            self.assertTrue(limiter.allow_many([(f"student-{index}", 5), ("class", 30)]))
        self.assertFalse(limiter.allow_many([("student-extra", 5), ("class", 30)]))

    def test_clock_starts_at_four_hours(self):
        variant = new_variant("timer-student")
        left = (variant["deadline"] - variant["now"]) / 1000
        self.assertAlmostEqual(left, 4 * 60 * 60, delta=2)
        self.assertFalse(variant["expired"])

    def test_demo_game_and_file_answer_stay_put(self):
        self.assertEqual(BY_ID["1921-up1"]["answer"], ["29", "28 48", "44"])
        self.assertEqual([part["key"] for part in BY_ID["1921-up1"]["parts"]], ["19", "20", "21"])
        values = _numbers("1_1.txt")
        smallest = min(values)
        totals = [
            values[i] + values[i + 1]
            for i in range(len(values) - 1)
            if values[i] % 33 == smallest or values[i + 1] % 33 == smallest
        ]
        self.assertEqual(BY_ID["17-1-1"]["answer"], f"{len(totals)} {max(totals)}")
        for item in tasks():
            self.assertTrue(item["answer"])
            self.assertTrue(item["statement"])
            if item["file"]:
                self.assertTrue((Path(__file__).resolve().parents[1] / "data" / "control" / item["file"]).is_file())


class ControlApiTests(unittest.TestCase):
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

    def _request(self, method, path, body=None, cookie="", csrf=""):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=30)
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
        conn.request(method, path, body=payload, headers=headers)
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

    def test_page_grade_and_file(self):
        status, _, page = self._request("GET", "/control")
        self.assertEqual(status, 200)
        self.assertIn("Собрать вариант", page)
        status, headers, session = self._request("POST", "/api/student/register", {"student": "Контрольная", "password": "test-pass"})
        self.assertEqual(status, 200)
        cookie = self._cookie(headers, "student")
        csrf = session["csrf"]
        status, _, variant = self._request("POST", "/api/control/start", {}, cookie, csrf)
        self.assertEqual(status, 200)
        self.assertEqual(len(variant["tasks"]), 10)
        self.assertNotIn("answer", json.dumps(variant))
        self.assertGreater(variant["deadline"] - variant["now"], 3 * 60 * 60 * 1000)
        task_id = variant["tasks"][2]["id"]
        status, _, saved = self._request(
            "POST",
            "/api/control/progress",
            {
                "token": variant["token"],
                "answers": {task_id: "42"},
                "current": 2,
                "savedAt": 10,
                "drafts": {task_id: {"code": "print(42)\n", "stdin": "1"}},
            },
            cookie,
            csrf,
        )
        self.assertEqual(status, 200)
        self.assertTrue(saved["ok"])
        status, _, resumed = self._request("POST", "/api/control/resume", {"token": variant["token"]}, cookie, csrf)
        self.assertEqual(resumed["progress"]["answers"][task_id], "42")
        self.assertEqual(resumed["progress"]["current"], 2)
        self.assertIn("print(42)", resumed["progress"]["drafts"][task_id]["code"])
        answers = {item["id"]: BY_ID[item["id"]]["answer"] for item in variant["tasks"]}
        answers[variant["tasks"][0]["id"]] = "0"
        answers[variant["tasks"][1]["id"]] = ""
        drafts = {item["id"]: {"code": "print(1)\n"} for item in variant["tasks"]}
        drafts[task_id] = {"code": "print(42)\n"}
        status, _, graded = self._request(
            "POST",
            "/api/control/grade",
            {"token": variant["token"], "answers": answers, "drafts": drafts},
            cookie,
            csrf,
        )
        self.assertEqual(status, 200)
        self.assertEqual(graded["score"], 8)
        self.assertEqual(graded["percent"], 80)
        self.assertTrue(graded["passed"])
        self.assertNotIn("answer", json.dumps(graded))
        marks = {item["id"]: item["ok"] for item in graded["results"]}
        self.assertFalse(marks[variant["tasks"][0]["id"]])
        self.assertFalse(marks[variant["tasks"][1]["id"]])
        status, headers, login = self._request("POST", "/api/teacher/login", {"pin": "test-teacher-pin"})
        self.assertEqual(status, 200)
        teacher = self._cookie(headers, "teacher")
        status, _, summary = self._request("GET", "/api/teacher/summary", cookie=teacher, csrf=login["csrf"])
        self.assertEqual(status, 200)
        saved = [item for item in summary["controls"]["latest"] if item["student"] == "Контрольная"]
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["passed"], 8)
        self.assertEqual(saved[0]["percent"], 80)
        self.assertEqual(saved[0]["status"], "ok")
        status, _, attempt = self._request("GET", f"/api/teacher/attempts/{saved[0]['id']}", cookie=teacher, csrf=login["csrf"])
        self.assertEqual(status, 200)
        review = json.loads(attempt["code"])
        self.assertTrue(any(item.get("code") == "print(42)\n" for item in review))
        self.assertTrue(review)
        self.assertEqual([row["question"] for row in review if "question" in row], variant["tasks"])
        self.assertNotIn("question", json.dumps(saved))
        self.assertNotIn("expected", json.dumps(saved))
        for item in review:
            task = BY_ID[item["id"]]
            if item.get("part"):
                index = next(i for i, part in enumerate(task["parts"]) if part["key"] == item["part"])
                self.assertEqual(item["expected"], task["answer"][index])
            else:
                self.assertEqual(item["expected"], task["answer"])
            if item.get("part") and item.get("ok"):
                self.assertTrue(str(item.get("answer") or "").strip())
        for item in graded["results"]:
            self.assertNotIn("expected", item)
            self.assertNotIn("question", item)
        status, _, denied = self._request("POST", "/api/teacher/controls.txt")
        self.assertEqual(status, 401)
        status, _, exported = self._request("POST", "/api/teacher/controls.txt", cookie=teacher, csrf=login["csrf"])
        self.assertEqual(status, 200)
        self.assertIn("Контрольная", exported)
        self.assertIn("Верный ответ", exported)
        self.assertIn("print(42)", exported)
        status, _, future = self._request(
            "POST",
            "/api/teacher/controls.txt?since=9999999999",
            cookie=teacher,
            csrf=login["csrf"],
        )
        self.assertEqual(status, 200)
        self.assertIn("пока нет", future)
        self.assertTrue(any(item["items"] for item in saved))
        file_name = next(item["file"] for item in variant["tasks"] if item["file"]) if any(item["file"] for item in variant["tasks"]) else "1_1.txt"
        status, _, body = self._request("GET", f"/api/control/file/{file_name}", cookie=cookie)
        self.assertEqual(status, 200)
        self.assertTrue(str(body).split()[0].lstrip("-").isdigit())
        status, _, teacher_copy = self._request("GET", f"/api/control/file/{file_name}", cookie=teacher)
        self.assertEqual(status, 200)
        self.assertEqual(teacher_copy, body)
        self.assertEqual(self._request("GET", f"/api/control/file/{file_name}")[0], 401)
        self.assertEqual(self._request("GET", "/api/control/file/unknown.txt", cookie=teacher)[0], 404)

    def test_paper_survives_bank_changes_retirement_and_replacement_files(self):
        from checker.control import task_file
        from checker.store import export_attempts, export_backup_json, latest_control_records

        _, headers, session = self._request("POST", "/api/student/register",
                                            {"student": "Первое издание", "password": "test-pass"})
        pupil = self._cookie(headers, "student"), session["csrf"]
        sid = session["student_id"]

        def post(action, body):
            status, _, reply = self._request("POST", "/api/control/" + action, body, *pupil)
            self.assertEqual(status, 200)
            return reply

        paper = post("start", {})
        token = {"token": paper["token"]}
        tasks = paper["tasks"]
        files = [t for t in tasks if t["file"]]
        retired = next(t for t in tasks if t.get("parts"))
        game_id = retired["id"]
        original = {t["id"]: BY_ID[t["id"]]["answer"] for t in tasks}
        code = {key: {"code": "print(2)", "stdin": ""} for key in original}
        submission = dict(token, answers=original, drafts=code, savedAt=10)
        file = files[0]
        name, version = file["file"], file["file_version"]
        path = "/api/control/file/" + name
        data = task_file(name).read_text(encoding="utf-8")
        with patch.dict(BY_ID), patch.dict(os.environ, CHECKER_CONTROL_SECONDS="1"), \
                tempfile.TemporaryDirectory() as tmp:
            replacement = Path(tmp) / name
            replacement.write_text("66\n77\n", encoding="utf-8")
            del BY_ID[game_id]
            BY_ID[file["id"]] = dict(BY_ID[file["id"]], answer="900001 900002",
                                      title="Новое издание", statement="Текст изменился.")
            with patch("app.task_file", return_value=replacement):
                self.assertEqual(self._request("GET", path, cookie=pupil[0])[2], "66\n77\n")
                self.assertEqual(self._request("GET", path + "?v=" + version, cookie=pupil[0])[2], data)
                self.assertEqual(self._request("GET", path + "?v=other", cookie=pupil[0])[0], 404)
                self.assertEqual(self._request("GET", path + "?v=" + version)[0], 401)
            self.assertTrue(post("progress", submission)["ok"])
            self.assertEqual(post("validate", submission), {"issues": []})
            live = post("resume", token)
            self.assertEqual(live["deadline"], paper["deadline"])
            self.assertEqual(live["tasks"], tasks)
            self.assertEqual(live["progress"]["drafts"], code)
            with patch("app.schedule_control_mail") as mail:
                result = post("grade", submission)
                self.assertEqual(result["score"], 10)
                self.assertEqual(result["deadline"], paper["deadline"])
                self.assertIn(retired["title"], mail.call_args.args[1])
                self.assertNotIn("Новое издание", mail.call_args.args[1])
            again = post("grade", token)
            self.assertEqual(result, again)
            restored = post("resume", token)
            self.assertEqual(restored["tasks"], tasks)
            self.assertEqual(restored["score"], 10)
            for view in (paper, live, result, again, restored):
                raw = json.dumps(view)
                for private in ('"answer":', '"grading"', '"expected"', '"bank_json"'):
                    self.assertNotIn(private, raw)
            saved = next(r for r in latest_control_records() if r["student_id"] == sid)
            review_path = f"/api/teacher/attempts/{saved['id']}"
            self.assertEqual(self._request("GET", review_path, cookie=pupil[0])[0], 401)
            _, headers, login = self._request("POST", "/api/teacher/login", {"pin": "test-teacher-pin"})
            teacher = self._cookie(headers, "teacher")
            _, _, attempt = self._request("GET", review_path, cookie=teacher)
            rows = json.loads(attempt["code"])
            self.assertEqual([r["question"] for r in rows if "question" in r], tasks)
            self.assertTrue(all(r["archived"] and "grading" not in r and r["ok"] for r in rows))
            for row in rows:
                answer = original[row["id"]]
                if row.get("part"):
                    answer = answer[int(row["part"]) - 19]
                self.assertEqual(row["expected"], answer)
            with patch("app.task_file", return_value=None):
                self.assertEqual(self._request("GET", path + "?v=" + version, cookie=teacher)[2], data)
            _, _, text = self._request("POST", "/api/teacher/controls.txt", cookie=teacher, csrf=login["csrf"])
            self.assertIn("Верный ответ: " + original[file["id"]], text)
            self.assertNotIn("900001 900002", text)
            self.assertNotIn("grading", json.dumps(export_attempts()))
            backup = next(r for r in export_backup_json()["attempts"] if r["student_id"] == sid)
            self.assertEqual(json.loads(annotate_review(backup["code"])), rows)

        # A new sitting replaces only the live definition. The teacher keeps the old one.
        self.assertNotEqual(post("start", {"restart": True})["token"], token["token"])
        _, _, history = self._request("GET", review_path, cookie=teacher)
        self.assertEqual(json.loads(history["code"]), rows)

    def test_expiry_grades_the_first_edition_and_legacy_papers_still_open(self):
        import time

        _, headers, session = self._request("POST", "/api/student/register",
                                            {"student": "История варианта", "password": "test-pass"})
        pupil = self._cookie(headers, "student"), session["csrf"]
        _, _, paper = self._request("POST", "/api/control/start", {}, *pupil)
        sid = session["student_id"]
        token = {"token": paper["token"]}
        answers = {t["id"]: BY_ID[t["id"]]["answer"] for t in paper["tasks"]}
        _, _, saved = self._request("POST", "/api/control/progress", dict(
            token, answers=answers, drafts={k: {"code": "print(1)"} for k in answers},
        ), *pupil)
        self.assertTrue(saved["ok"])
        with closing(sqlite3.connect(self.tmp.name)) as conn, conn:
            conn.execute("UPDATE control_sittings SET deadline = ? WHERE student_id = ?", (time.time() - 60, sid))
        with patch.dict(BY_ID, {}, clear=True):
            status, _, expired = self._request("POST", "/api/control/resume", token, *pupil)
        self.assertEqual(status, 200)
        self.assertTrue(expired["expired"])
        self.assertEqual(expired["score"], 10)
        self.assertEqual(expired["tasks"], paper["tasks"])
        self.assertNotIn('"expected"', json.dumps(expired))
        with closing(sqlite3.connect(self.tmp.name)) as conn, conn:
            conn.execute("UPDATE control_variants SET bank_json = 'broken' WHERE student_id = ?", (sid,))
        self.assertEqual(self._request("POST", "/api/control/resume", token, *pupil)[0], 400)
        with closing(sqlite3.connect(self.tmp.name)) as conn, conn:
            conn.execute("DELETE FROM control_variants WHERE student_id = ?", (sid,))
        status, _, fallback = self._request("POST", "/api/control/resume", token, *pupil)
        self.assertEqual(status, 200)
        self.assertEqual(fallback["score"], 10)
        self.assertEqual([t["id"] for t in fallback["tasks"]], list(answers))

    def test_parallel_tabs_and_journal_failure_do_not_lose_a_paper(self):
        from checker.store import get_control_sitting, list_attempts

        status, headers, session = self._request(
            "POST", "/api/student/register", {"student": "Две вкладки", "password": "test-pass"}
        )
        self.assertEqual(status, 200)
        sid = session["student_id"]
        cookie = self._cookie(headers, "student")

        def submit(action, payload):
            return self._request("POST", "/api/control/" + action, payload, cookie, session["csrf"])

        def simultaneous(action, payload, fn):
            barrier = threading.Barrier(2, timeout=5)

            def rendezvous(*args):
                barrier.wait()
                return fn(*args)

            with patch("app." + fn.__name__, rendezvous), ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: submit(action, payload), range(2)))
            self.assertEqual([status for status, _, _ in results], [200, 200])
            return [body for _, _, body in results]

        first, second = simultaneous("start", {}, new_variant)
        self.assertEqual(first["token"], second["token"])
        self.assertEqual(first["tasks"], second["tasks"])
        self.assertEqual(first["deadline"], second["deadline"])
        payload = {"token": first["token"], "answers": {}}
        with patch("checker.store._insert_attempt", side_effect=sqlite3.OperationalError("simulated")):
            self.assertEqual(submit("grade", payload)[0], 503)
        self.assertIsNone(get_control_sitting(sid)["finished_at"])
        self.assertFalse(list_attempts(student_id=sid))
        with patch("app.schedule_control_mail") as mail:
            results = simultaneous("grade", dict(payload, sync_submission=True), grade_variant)
            self.assertEqual(sum("progress" in result for result in results), 1)
            for result in results:
                if "progress" in result:
                    self.assertEqual(result.pop("progress")["answers"], {})
            self.assertEqual(results[0], results[1])
            mail.assert_called_once()
        self.assertTrue(get_control_sitting(sid)["finished_at"])
        self.assertEqual(len(list_attempts(student_id=sid)), 1)
        restarted, other = simultaneous("start", {"restart": True}, new_variant)
        self.assertEqual(restarted["token"], other["token"])
        self.assertNotEqual(first["token"], restarted["token"])
        self.assertEqual(submit("grade", payload)[0], 400)
        self.assertIsNone(get_control_sitting(sid)["finished_at"])
        self.assertEqual(len(list_attempts(student_id=sid)), 1)

    def test_autosave_during_grading_cannot_be_overwritten_by_the_older_tab(self):
        from checker.store import list_attempts

        status, headers, session = self._request(
            "POST", "/api/student/register", {"student": "Вторая версия", "password": "test-pass"}
        )
        self.assertEqual(status, 200)
        cookie = self._cookie(headers, "student")

        def send(action, body, expected=200):
            status, _, reply = self._request("POST", "/api/control/" + action, body, cookie, session["csrf"])
            self.assertEqual(status, expected)
            return reply

        paper = send("start", {})
        pid = next(t["id"] for t in paper["tasks"] if not t.get("parts"))
        base = {"token": paper["token"]}
        old = dict(base, savedAt=10, answers={pid: "-1"}, drafts={pid: {"code": "print(-1)"}})
        new = dict(base, savedAt=20, answers={pid: BY_ID[pid]["answer"]}, drafts={pid: {"code": "print(2)"}})
        self.assertTrue(send("progress", old)["ok"])
        grading, resume = threading.Event(), threading.Event()

        def pause_grading(*args):
            grading.set()
            if not resume.wait(5):
                raise TimeoutError
            return grade_variant(*args)

        with patch("app.grade_variant", pause_grading), patch("app.schedule_control_mail") as mail, \
                ThreadPoolExecutor(max_workers=1) as pool:
            delayed = pool.submit(send, "grade", old, 400)
            try:
                self.assertTrue(grading.wait(5))
                self.assertEqual(send("progress", new)["state"], "saved")
            finally:
                resume.set()
            self.assertIn("свежий черновик", delayed.result()["detail"])
            mail.assert_not_called()
        self.assertFalse(list_attempts(student_id=session["student_id"]))
        restored = send("resume", base)
        self.assertFalse(restored.get("finished"))
        self.assertEqual(restored["progress"]["drafts"][pid]["code"], "print(2)")
        self.assertEqual(send("grade", new)["score"], 1)
        self.assertEqual(len(list_attempts(student_id=session["student_id"])), 1)

    def test_field_check_is_private_read_only_and_independent_of_grading(self):
        from checker.store import get_control_sitting, list_attempts

        _, headers, session = self._request(
            "POST", "/api/student/register", {"student": "Проверка полей", "password": "test-pass"}
        )
        cookie, csrf = self._cookie(headers, "student"), session["csrf"]
        sid = session["student_id"]
        _, _, paper = self._request("POST", "/api/control/start", {}, cookie, csrf)
        game = next(t["id"] for t in paper["tasks"] if t.get("parts"))
        solo = next(t["id"] for t in paper["tasks"] if t["topic"] == "ЕГЭ 14")
        pair = next(t["id"] for t in paper["tasks"] if t["topic"] == "ЕГЭ 17")
        body = {
            "token": paper["token"],
            "answers": {game: {"19": "10", "20": "9 1"}, solo: "1_2", pair: "7"},
            "drafts": {solo: {"code": "# первая строка\nreturn 2"}, game: {"code": "# только комментарий"}},
        }
        before = get_control_sitting(sid)
        route = "/api/control/validate"
        self.assertEqual(self._request("POST", route, body)[0], 401)
        self.assertEqual(self._request("POST", route, body, cookie)[0], 403)
        self.assertEqual(self._request("POST", route, dict(body, token="other"), cookie, csrf)[0], 400)
        with patch("app.grade_variant", side_effect=AssertionError), patch("app.schedule_control_mail") as mail:
            status, _, info = self._request("POST", route, body, cookie, csrf)
            self.assertEqual(status, 200)
            mail.assert_not_called()
        self.assertEqual(set(info), {"issues"})
        issues = info["issues"]
        self.assertIn({"id": game, "field": "20", "reason": "order"}, issues)
        self.assertIn({"id": game, "field": "21", "reason": "empty"}, issues)
        self.assertIn({"id": game, "field": "code", "reason": "missing"}, issues)
        self.assertIn({"id": solo, "field": "value", "reason": "integer"}, issues)
        self.assertIn({"id": solo, "field": "code", "reason": "syntax", "line": 2}, issues)
        self.assertIn({"id": pair, "field": "value", "reason": "pair"}, issues)
        self.assertTrue(all(set(item) <= {"id", "field", "reason", "line"} for item in issues))
        self.assertEqual(before, get_control_sitting(sid))
        self.assertFalse(list_attempts(student_id=sid))
        self.assertEqual(self._request("POST", "/api/control/grade", body, cookie, csrf)[0], 200)
        self.assertEqual(self._request("POST", route, body, cookie, csrf)[0], 400)

    def test_over_limit_input_cannot_be_truncated_or_end_a_paper(self):
        _, headers, session = self._request(
            "POST", "/api/student/register", {"student": "Размер работы", "password": "test-pass"}
        )
        cookie = self._cookie(headers, "student")

        def send(action, payload, expected=200):
            status, _, data = self._request("POST", "/api/control/" + action, payload, cookie, session["csrf"])
            self.assertEqual(status, expected)
            return data

        paper = send("start", {})
        self.assertEqual(paper["limits"], {"code": 30000, "field": 200, "stdin": 8000})
        pid = next(t["id"] for t in paper["tasks"] if not t.get("parts"))
        game = next(t["id"] for t in paper["tasks"] if t.get("parts"))
        base = {"token": paper["token"]}
        valid = dict(base, answers={pid: BY_ID[pid]["answer"]}, drafts={pid: {"code": "print(42)"}})
        self.assertTrue(send("progress", valid)["ok"])
        for bad, label in [
            (dict(valid, drafts={pid: {"code": "print(1)\n".ljust(30000) + "if ("}}), "Код"),
            (dict(valid, drafts={pid: {"stdin": "Я" * 8001}}), "Ввод"),
            (dict(valid, answers={pid: "1" * 201}), "Ответ"),
            (dict(valid, answers={game: {"20": "1" * 201}}), "Ответ"),
            (dict(valid, answers={pid: "\ud800"}), "символ"),
        ]:
            for action in ("progress", "grade"):
                with self.subTest(field=label, action=action):
                    self.assertIn(label, send(action, bad, expected=400)["detail"])
        self.assertEqual(send("resume", base)["progress"]["drafts"][pid]["code"], "print(42)")
        self.assertEqual(send("grade", valid)["score"], 1)

    def test_review_and_resume_retain_all_ten_full_size_programs(self):
        from checker.store import list_attempts

        _, headers, session = self._request(
            "POST", "/api/student/register", {"student": "Длинные решения", "password": "test-pass"}
        )
        cookie = self._cookie(headers, "student")

        def send(action, body):
            status, _, data = self._request("POST", "/api/control/" + action, body, cookie, session["csrf"])
            self.assertEqual(status, 200)
            return data

        paper = send("start", {})
        base = {"token": paper["token"]}
        code = ("#" + '"' * 29980 + "\nprint(0)").ljust(30000)
        drafts = {item["id"]: {"code": code, "stdin": "я" * 8000} for item in paper["tasks"]}
        answers = {item["id"]: BY_ID[item["id"]]["answer"] for item in paper["tasks"]}
        submitted = dict(base, drafts=drafts, answers=answers)
        self.assertTrue(send("progress", submitted)["ok"])
        self.assertEqual(send("grade", submitted)["score"], 10)
        self.assertTrue(send("resume", base)["progress"]["drafts"] == drafts)
        attempt_id = list_attempts(student_id=session["student_id"])[0]["id"]
        _, headers, login = self._request("POST", "/api/teacher/login", {"pin": "test-teacher-pin"})
        status, _, attempt = self._request(
            "GET", f"/api/teacher/attempts/{attempt_id}", cookie=self._cookie(headers, "teacher"), csrf=login["csrf"]
        )
        self.assertEqual(status, 200)
        review = json.loads(attempt["code"])
        self.assertEqual(len(review), 14)
        self.assertEqual([len(row["code"]) for row in review if "code" in row], [30000] * 10)
        self.assertTrue(all(row["code"] == code for row in review if "code" in row))
        self.assertEqual([row["stdin"] for row in review if "stdin" in row], ["я" * 8000] * 10)
        self.assertEqual(papers_text([attempt]).count("Ввод для input():\n" + "я" * 8000), 10)
        from checker.store import export_attempts, export_backup_json
        self.assertNotIn("я" * 8000, json.dumps(export_attempts(), ensure_ascii=False))
        restored = next(r for r in export_backup_json()["attempts"] if r["id"] == attempt_id)
        self.assertEqual(json.loads(annotate_review(restored["code"])), review)

    def test_teacher_can_compare_a_saved_control_run_without_regrading(self):
        from checker.store import list_attempts
        _, headers, account = self._request("POST", "/api/student/register",
                                            {"student": "Сверка вывода", "password": "test-pass"})
        pupil = self._cookie(headers, "student"), account["csrf"]
        _, _, paper = self._request("POST", "/api/control/start", {}, *pupil)
        simple = [t["id"] for t in paper["tasks"] if not t.get("parts") and not t["file"]]
        game = next(t["id"] for t in paper["tasks"] if t.get("parts"))
        file = next(t for t in paper["tasks"] if t["file"])
        name = file["file"]
        programs = {
            simple[0]: {"code": "print(int(input()) + 1)", "stdin": BY_ID[simple[0]]["answer"]},
            simple[1]: {"code": "print(1 // 0)"},
            simple[2]: {"code": "print("},
            simple[3]: {"code": "print(4)"},
            file["id"]: {"code": f"print(len(open('{name}').read().split()), input())", "stdin": "1"},
            game: {"code": "print(3, 11)\nprint(12, 19)"},
        }
        answers = {key: BY_ID[key]["answer"] for key in simple[:3]}
        answers[game] = ["03", "11,12", "19"]
        answers[file["id"]] = f"{len(_numbers(name))} 1"
        with patch("app.run_playground") as run:
            status, _, grade = self._request("POST", "/api/control/grade",
                {"token": paper["token"], "answers": answers, "drafts": programs}, *pupil)
            self.assertEqual(status, 200)
            self.assertTrue(next(r for r in grade["results"] if r["id"] == simple[0])["ok"])
            run.assert_not_called()
        before = list_attempts(student_id=account["student_id"])
        _, headers, login = self._request("POST", "/api/teacher/login", {"pin": "test-teacher-pin"})
        teacher = self._cookie(headers, "teacher"), login["csrf"]
        path = "/api/teacher/control-run"
        body = {"attempt_id": before[0]["id"], "task_id": simple[0]}

        def replay(key):
            status, _, result = self._request("POST", path, dict(body, task_id=key), *teacher)
            self.assertEqual(status, 200, result)
            self.assertNotIn("expected", result)
            return result

        with patch("app.run_playground") as run:
            self.assertEqual(self._request("POST", path, body, *pupil)[0], 401)
            self.assertEqual(self._request("POST", path, body, teacher[0])[0], 403)
            self.assertEqual(self._request("POST", path, dict(body, code="print(1)"), *teacher)[0], 400)
            self.assertEqual(self._request("POST", path, dict(body, task_id="other"), *teacher)[0], 409)
            with patch("app.control_file_copy", return_value=b"123\n"):
                self.assertEqual(self._request("POST", path, dict(body, task_id=file["id"]), *teacher)[0], 409)
            with patch("app._PLAY_GATE") as gate, patch("app.get_teacher_session") as read:
                from checker.auth import hash_token
                read.side_effect = [{"session_id": "test", "csrf_hash": hash_token(teacher[1])}, None]
                gate.acquire.side_effect = [False, True]
                self.assertEqual(self._request("POST", path, body, *teacher)[0], 401)
                gate.release.assert_called_once_with()
            run.assert_not_called()
        with patch("app.practice_open", return_value=False), patch("app.task_file", side_effect=AssertionError):
            self.assertEqual(replay(simple[0])["comparison"], "different")
            error = replay(simple[1])
            self.assertEqual(error["status"], "error")
            self.assertNotIn("comparison", error)
            self.assertEqual(replay(simple[2])["status"], "syntax")
            self.assertEqual(replay(simple[3])["comparison"], "incomplete")
            self.assertEqual(replay(file["id"])["comparison"], "match")
            self.assertEqual(replay(game)["comparison"], "match")
        self.assertEqual(list_attempts(student_id=account["student_id"]), before)
        self.assertEqual(self._request("POST", "/api/control/grade", {"token": paper["token"]}, *pupil)[2], grade)

    def test_parallel_question_edits_keep_both_programs_and_grade_the_combined_paper_once(self):
        from checker.store import list_attempts

        _, headers, session = self._request(
            "POST", "/api/student/register", {"student": "Вкладки контрольной", "password": "test-pass"}
        )
        cookie = self._cookie(headers, "student")

        def send(action, body, expected=200):
            status, _, data = self._request("POST", "/api/control/" + action, body, cookie, session["csrf"])
            self.assertEqual(status, expected, data)
            return data

        paper = send("start", {})
        base = {"token": paper["token"]}
        a, b, c, d = [t["id"] for t in paper["tasks"] if not t.get("parts")][:4]
        game = next(t["id"] for t in paper["tasks"] if t.get("parts"))

        def edit(key, stamp):
            return dict(base, savedAt=stamp, editedAt={key: stamp}, answers={key: BY_ID[key]["answer"]},
                        drafts={key: {"code": f"print({stamp})", "stdin": str(stamp)}})

        # A legacy paper can be resumed by the newer UI without losing its first answer.
        original = edit(a, 200)
        original.pop("editedAt")
        self.assertTrue(send("progress", original)["ok"])
        later = edit(b, 300)
        later["answers"][a] = ""
        later["drafts"][a] = {"code": "# no edit in this tab"}
        updated = send("progress", later)
        self.assertEqual(set(updated["updates"]), {a})
        self.assertEqual(updated["updates"][a]["draft"], original["drafts"][a])
        self.assertNotIn("expected", json.dumps(updated))
        # An older edit to a different question must still be kept.
        delayed = edit(game, 100)
        self.assertEqual(set(send("progress", delayed)["updates"]), {a, b})
        same = edit(b, 300)
        same["drafts"][b]["code"] = "print(-1)"
        for stale in (edit(b, 50), same):
            self.assertEqual(send("progress", stale)["updates"][b]["draft"]["code"], "print(300)")
        before = send("resume", base)["progress"]
        self.assertEqual(before["savedAt"], 300)
        self.assertEqual(before["editedAt"], {a: 200, b: 300, game: 100})
        self.assertEqual(set(before["answers"][game]), {"19", "20", "21"})
        invalid = next(key for key in BY_ID if key not in {q["id"] for q in paper["tasks"]})
        for bad in ([a], {a: True}, {a: -1}, {a: 0.1}, {invalid: 500}, {d: 10}):
            for action in ("progress", "grade"):
                send(action, dict(original, editedAt=bad), 400)
        self.assertEqual(send("resume", base)["progress"], before)
        # Grade even if the last autosave was lost and the browser has an old copy of b.
        final = dict(edit(c, 210), sync_submission=True)
        final["drafts"][b] = {"code": "# outdated"}
        final["answers"][b] = ""
        result = send("grade", final)
        self.assertTrue(result["submitted"])
        self.assertEqual(result["score"], 4)
        saved = result["progress"]
        for key, stamp in ((a, 200), (b, 300), (c, 210), (game, 100)):
            self.assertEqual(saved["drafts"][key], edit(key, stamp)["drafts"][key])
        self.assertEqual(send("grade", dict(edit(d, 410), sync_submission=True))["progress"], saved)
        self.assertEqual(send("resume", base)["progress"], saved)
        self.assertEqual(len(list_attempts(student_id=session["student_id"])), 1)

    def test_parallel_edits_do_not_mix_code_and_answers_at_the_deadline(self):
        from checker.control import submission_for_grade

        a, b = [key for key, q in BY_ID.items() if not q.get("parts")][:2]
        previous = {"answers": {a: "1"}, "drafts": {a: {"code": "print(1)"}}, "savedAt": 20, "editedAt": {a: 20}}
        sent = {"answers": {a: "", b: "2"}, "drafts": {a: {"code": "# old"}, b: {"code": "print(2)"}},
                "savedAt": 15, "editedAt": {a: 7, b: 15}}
        given, used = submission_for_grade(previous, sent, deadline=50, now=51)
        self.assertEqual(given, {a: "1", b: "2"})
        self.assertEqual(used[a]["code"], "print(1)")
        self.assertEqual(used[b]["code"], "print(2)")
        given, used = submission_for_grade(previous, sent, deadline=50, now=90)
        self.assertEqual(given, {a: "1"})
        self.assertEqual(set(used), {a})
        cleared = {"answers": {a: ""}, "drafts": {a: {"code": "", "stdin": ""}},
                   "savedAt": 30, "editedAt": {a: 30}}
        given, used = submission_for_grade(previous, cleared, deadline=50, now=45)
        self.assertEqual((given[a], used[a]["code"]), ("", ""))

    def test_late_autosave_does_not_replace_a_newer_draft(self):
        status, headers, session = self._request(
            "POST", "/api/student/register", {"student": "Очередь сохранения", "password": "test-pass"}
        )
        self.assertEqual(status, 200)
        cookie = self._cookie(headers, "student")

        def send(action, body):
            status, _, data = self._request("POST", "/api/control/" + action, body, cookie, session["csrf"])
            self.assertEqual(status, 200)
            return data

        paper = send("start", {})
        pid = next(t["id"] for t in paper["tasks"] if not t.get("parts"))
        base = {"token": paper["token"]}
        newest = dict(base, savedAt=200, current=4, answers={pid: "0"}, drafts={pid: {"code": "print(0)"}})
        self.assertTrue(send("progress", newest)["ok"])
        self.assertTrue(send("progress", newest)["ok"])
        for older in (dict(base, savedAt=100), base):
            late = send("progress", older)
            self.assertFalse(late["ok"])
            self.assertEqual(late["state"], "stale")
        restored = send("resume", base)["progress"]
        self.assertEqual(restored["current"], 4)
        self.assertEqual(restored["answers"][pid], "0")
        self.assertEqual(restored["drafts"][pid]["code"], "print(0)")
        status, _, error = self._request(
            "POST", "/api/control/grade", dict(base, savedAt=100), cookie, session["csrf"]
        )
        self.assertEqual(status, 400)
        self.assertIn("свежий черновик", error["detail"])
        from checker.control import submission_for_grade

        # A second tab's countdown must not hand in its empty fields.
        given, used = submission_for_grade(restored, {"savedAt": 100}, deadline=50, now=51)
        self.assertEqual(given, restored["answers"])
        self.assertEqual(used, restored["drafts"])
        send("grade", newest)
        self.assertEqual(send("progress", newest)["state"], "finished")

    def test_resume_shows_the_graded_version_after_missed_autosave(self):
        status, headers, session = self._request(
            "POST", "/api/student/register", {"student": "Версия сдачи", "password": "test-pass"}
        )
        self.assertEqual(status, 200)
        cookie = self._cookie(headers, "student")

        def send(action, body):
            status, _, data = self._request("POST", "/api/control/" + action, body, cookie, session["csrf"])
            self.assertEqual(status, 200)
            return data

        paper = send("start", {})
        token = paper["token"]
        pid = next(t["id"] for t in paper["tasks"] if not t.get("parts"))
        game = next(t["id"] for t in paper["tasks"] if t.get("parts"))
        old = {"token": token, "answers": {pid: "-1"}, "current": 3,
               "drafts": {pid: {"code": "print(-1)"}}}
        self.assertTrue(send("progress", old)["ok"])
        drafts = {pid: {"code": "print(2)", "stdin": "0"}, game: {"code": "print(3)"}}
        final = send("grade", {
            "token": token, "answers": {pid: "0", game: [0, "1 2", "3"]}, "drafts": drafts,
        })
        self.assertNotIn("progress", final)
        self.assertFalse(send("progress", old)["ok"])
        self.assertEqual(send("grade", old), final)
        replay = send("grade", dict(old, sync_submission=True))
        accepted = replay.pop("progress")
        self.assertEqual(replay, final)
        self.assertEqual(accepted["drafts"][pid], drafts[pid])
        self.assertEqual(accepted["answers"][pid], "0")
        resumed = send("resume", {"token": token})
        self.assertEqual(resumed["progress"]["answers"][pid], "0")
        self.assertEqual(resumed["progress"]["answers"][game], {"19": "0", "20": "1 2", "21": "3"})
        self.assertEqual(resumed["progress"]["drafts"][pid], drafts[pid])
        self.assertEqual(resumed["progress"]["current"], 3)
        self.assertEqual(resumed["results"], final["results"])
        self.assertFalse(resumed["expired"])
        self.assertNotIn("expected", json.dumps(resumed))

    def test_timer_does_not_reset_and_finish_sticks(self):
        import time

        status, headers, session = self._request("POST", "/api/student/register", {"student": "Таймер", "password": "test-pass"})
        self.assertEqual(status, 200)
        cookie = self._cookie(headers, "student")
        csrf = session["csrf"]
        status, _, first = self._request("POST", "/api/control/start", {"restart": True}, cookie, csrf)
        self.assertEqual(status, 200)
        status, _, second = self._request("POST", "/api/control/start", {}, cookie, csrf)
        self.assertEqual(second["token"], first["token"])
        self.assertEqual(second["deadline"], first["deadline"])
        status, _, graded = self._request(
            "POST",
            "/api/control/grade",
            {"token": first["token"], "answers": {first["tasks"][0]["id"]: "0"}},
            cookie,
            csrf,
        )
        self.assertEqual(status, 200)
        self.assertTrue(graded["finished"])
        status, _, again = self._request(
            "POST",
            "/api/control/grade",
            {"token": first["token"], "answers": {}},
            cookie,
            csrf,
        )
        self.assertEqual(again["score"], graded["score"])
        status, _, kept = self._request("POST", "/api/control/start", {}, cookie, csrf)
        self.assertEqual(kept["token"], first["token"])
        self.assertTrue(kept["finished"])
        self.assertEqual(kept["score"], graded["score"])
        status, _, again = self._request("POST", "/api/control/start", {"restart": True}, cookie, csrf)
        self.assertEqual(status, 200)
        self.assertNotEqual(again["token"], first["token"])
        self.assertNotIn("finished", again)
        self.assertGreater(again["deadline"] - again["now"], 3 * 60 * 60 * 1000)
        os.environ["CHECKER_CONTROL_SECONDS"] = "1"
        try:
            status, headers, short = self._request("POST", "/api/student/register", {"student": "Короткий", "password": "test-pass"})
            self.assertEqual(status, 200)
            short_cookie = self._cookie(headers, "student")
            status, _, fresh = self._request("POST", "/api/control/start", {}, short_cookie, short["csrf"])
            self.assertEqual(status, 200)
            self.assertLess(fresh["deadline"] - fresh["now"], 3000)
            time.sleep(1.2)
            status, _, expired = self._request("POST", "/api/control/start", {"restart": True}, short_cookie, short["csrf"])
            self.assertEqual(expired["token"], fresh["token"])
            self.assertTrue(expired["expired"])
            self.assertNotIn("finished", expired)
        finally:
            os.environ.pop("CHECKER_CONTROL_SECONDS", None)

    def test_same_browser_isolates_control_papers_by_account(self):
        def register(name):
            status, headers, session = self._request(
                "POST", "/api/student/register", {"student": name, "password": "test-pass"}
            )
            self.assertEqual(status, 200)
            # Old deployments may still have the shared browser cookie.
            return self._cookie(headers, "student") + "; control_client=" + "a" * 24, session["csrf"]

        first_user = register("Первый ученик")
        status, _, first = self._request("POST", "/api/control/start", {}, *first_user)
        self.assertEqual(status, 200)
        task = first["tasks"][0]["id"]
        payload = {"token": first["token"], "answers": {task: "777"}, "savedAt": 5}
        status, _, saved = self._request("POST", "/api/control/progress", payload, *first_user)
        self.assertTrue(saved["ok"])

        second_user = register("Второй ученик")
        status, _, second = self._request("POST", "/api/control/start", {}, *second_user)
        self.assertEqual(status, 200)
        self.assertNotEqual(second["token"], first["token"])
        self.assertNotIn("777", json.dumps(second.get("progress")))
        for route in ("grade", "resume"):
            status, _, _ = self._request("POST", "/api/control/" + route, payload, *second_user)
            self.assertEqual(status, 400)
        status, _, rejected = self._request(
            "POST", "/api/control/progress", dict(payload, answers={task: "0"}), *second_user
        )
        self.assertFalse(rejected["ok"])
        status, _, restored = self._request("POST", "/api/control/start", {"restart": True}, *first_user)
        self.assertEqual(restored["token"], first["token"])
        self.assertEqual(restored["progress"]["answers"][task], "777")

    def test_answers_after_the_deadline_stay_as_saved(self):
        import time

        status, headers, session = self._request("POST", "/api/student/register", {"student": "Опоздавший", "password": "test-pass"})
        cookie = self._cookie(headers, "student")
        csrf = session["csrf"]
        status, _, variant = self._request("POST", "/api/control/start", {}, cookie, csrf)
        bound = cookie
        task_id = variant["tasks"][0]["id"]
        status, _, saved = self._request(
            "POST",
            "/api/control/progress",
            {"token": variant["token"], "answers": {task_id: "0"}, "current": 0, "savedAt": 5},
            bound,
            csrf,
        )
        self.assertTrue(saved["ok"])
        with closing(sqlite3.connect(self.tmp.name)) as conn, conn:
            conn.execute(
                "UPDATE control_sittings SET deadline = ? WHERE token = ?",
                (time.time() - 5, variant["token"]),
            )
        correct = {}
        for item in variant["tasks"]:
            answer = BY_ID[item["id"]]["answer"]
            correct[item["id"]] = {part["key"]: answer[index] for index, part in enumerate(item["parts"])} if item.get("parts") else answer
        drafts = {item["id"]: {"code": "print(1)\n"} for item in variant["tasks"]}
        status, _, graded = self._request(
            "POST",
            "/api/control/grade",
            {"token": variant["token"], "answers": correct, "drafts": drafts, "sync_submission": True},
            bound,
            csrf,
        )
        self.assertEqual(status, 200)
        self.assertEqual(graded["score"], 10)
        self.assertEqual(graded["progress"]["drafts"][task_id]["code"], "print(1)\n")
        # A new paper starts with no answers. The first paper now retains
        # its submitted answers even if the autosave had different contents.
        status, _, variant = self._request("POST", "/api/control/start", {"restart": True}, bound, csrf)
        self.assertEqual(status, 200)
        correct = {item["id"]: BY_ID[item["id"]]["answer"] for item in variant["tasks"]}
        drafts = {item["id"]: {"code": "print(1)\n"} for item in variant["tasks"]}
        with closing(sqlite3.connect(self.tmp.name)) as conn, conn:
            conn.execute(
                "UPDATE control_sittings SET deadline = ? WHERE token = ?",
                (time.time() - 120, variant["token"]),
            )
        status, _, late_save = self._request(
            "POST",
            "/api/control/progress",
            {"token": variant["token"], "answers": correct, "drafts": drafts, "current": 0, "savedAt": 9},
            bound,
            csrf,
        )
        self.assertFalse(late_save["ok"])
        self.assertTrue(late_save["expired"])
        status, _, late = self._request(
            "POST",
            "/api/control/grade",
            {"token": variant["token"], "answers": correct, "drafts": drafts},
            bound,
            csrf,
        )
        self.assertEqual(late["score"], 0)
        self.assertFalse(late["passed"])
