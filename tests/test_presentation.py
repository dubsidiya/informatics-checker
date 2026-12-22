# -*- coding: utf-8 -*-
import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("CHECKER_ENV", "test")
os.environ.setdefault("CHECKER_RUNNER", "local")

from checker.grade import grade_solution
from checker.logic import _compare_numbers
from checker.models import TestResult
from checker.presentation import clear_input_format, clear_output_format, guiding_hints, open_examples
from checker.problems import all_problems, get_problem


def _norm(text: str) -> str:
    return " ".join((text or "").split())


class OpenExampleTests(unittest.TestCase):
    def test_statement_sample_is_not_the_hidden_answer(self):
        problem = get_problem("ege26-22")
        samples = open_examples(problem)
        self.assertTrue(samples, problem.id)
        hidden = _norm(next(case.stdout for case in problem.tests if case.hidden))
        self.assertIn("43", samples[0]["stdout"])
        self.assertIn("35", samples[0]["stdout"])
        self.assertNotEqual(_norm(samples[0]["stdout"]), hidden)
        self.assertTrue(samples[0]["note"])

    def test_no_public_example_repeats_a_single_hidden_oracle(self):
        leaked = []
        shown = 0
        for problem in all_problems():
            if not str(problem.topic).startswith("ЕГЭ"):
                continue
            samples = open_examples(problem)
            if not samples:
                continue
            shown += 1
            hidden = [case for case in problem.tests if case.hidden]
            if len(problem.tests) != 1 or not hidden:
                continue
            oracle = _norm(hidden[0].stdout)
            for sample in samples:
                if oracle and _norm(sample["stdout"]) == oracle:
                    leaked.append(problem.id)
        self.assertEqual(leaked, [])
        self.assertGreater(shown, 400)

    def test_analogous_samples_match_the_task_subtype(self):
        from checker.analog_examples import _image_kb, _mixed_smallest, _program_count, _record_bytes

        self.assertEqual(_image_kb(64, 256, 256), 16)
        self.assertEqual(_record_bytes(6, 29, 40), 160)
        self.assertEqual(_program_count(1, 16, (1,), (2,)), 36)
        self.assertEqual(_mixed_smallest(2, 6, 1, 1, 15), 9)

        def shown(problem_id):
            return open_examples(get_problem(problem_id))

        def blob(problem_id):
            return " ".join(item["stdin"] + " " + item["stdout"] for item in shown(problem_id))

        self.assertIn("оканчивается", blob("ege14-1"))
        self.assertNotIn("оканчивается", blob("ege14-212"))
        self.assertIn("сколько цифр", blob("ege14-212"))
        self.assertFalse(shown("ege15-150"))
        self.assertFalse(shown("ege15-290"))
        self.assertIn("ДЕЛ", blob("ege15-122"))
        self.assertNotIn("≥", blob("ege15-122"))
        for problem_id in ("ege15-499", "ege15-500", "ege15-501", "ege15-502", "ege15-503"):
            sample = blob(problem_id)
            self.assertIn("ДЕЛ", sample, problem_id)
            self.assertIn("≥", sample, problem_id)
            self.assertNotEqual(_norm(shown(problem_id)[0]["stdout"]), _norm(get_problem(problem_id).tests[0].stdout))
        self.assertIn("(A → P)", blob("ege15-105"))
        self.assertIn("(A → P)", blob("ege15-427"))
        self.assertIn("ПОЛЕ", blob("ege1-14"))
        self.assertNotIn("A B", blob("ege1-14"))
        self.assertFalse(shown("ege1-125"))
        self.assertIn("×2", blob("ege23-1"))
        self.assertFalse(shown("ege23-207"))
        self.assertFalse(shown("ege23-190"))
        self.assertNotIn("команды", blob("ege23-35"))
        self.assertFalse(shown("ege23-318"))
        self.assertIn("2·F", blob("ege16-1"))
        self.assertFalse(shown("ege16-34"))
        self.assertFalse(shown("ege7-96"))
        self.assertIn("пикселей", blob("ege7-4"))
        self.assertFalse(shown("ege2-211"))
        self.assertTrue(shown("ege4-170"))
        self.assertIn("АБВ", blob("ege4-170"))
        self.assertNotIn("ДОГ", blob("ege4-170"))
        self.assertNotEqual(
            _norm(shown("ege4-170")[0]["stdout"]),
            _norm(get_problem("ege4-170").tests[0].stdout),
        )
        self.assertFalse(shown("ege4-235"))
        self.assertIn("4 символа", blob("ege11-13"))
        self.assertNotIn("4 символов", blob("ege11-13"))

    def test_empty_examples_stay_empty_in_the_payload_shape(self):
        problem = get_problem("ege13-32")
        samples = open_examples(problem)
        for sample in samples:
            self.assertTrue(_norm(sample["stdout"]) or _norm(sample["stdin"]))
            self.assertNotEqual(_norm(sample["stdout"]), _norm(problem.tests[0].stdout))


class LabelAndHintTests(unittest.TestCase):
    def test_vague_output_label_names_the_shape_not_the_answer(self):
        problem = next(item for item in all_problems() if item.output_format.strip() == "Ответ по условию.")
        label = clear_output_format(problem)
        self.assertNotIn("по условию", label.lower())
        answer = _norm(problem.tests[0].stdout)
        if len(answer) > 2:
            self.assertNotIn(answer, label)

    def test_vague_input_label_describes_stdin(self):
        problem = next(item for item in all_problems() if item.input_format.strip() == "Ввод указан в условии.")
        label = clear_input_format(problem)
        self.assertNotIn("указан в условии", label.lower())
        self.assertTrue(label.strip())

    def test_repeated_hint_names_this_task(self):
        problem = next(
            item
            for item in all_problems()
            if [hint.get("title") for hint in item.mistake_hints][:2]
            == ["В ответ попало не то число", "Граница отрезка не та"]
        )
        hints = guiding_hints(problem)
        blob = json.dumps(hints, ensure_ascii=False)
        self.assertNotIn("В ответ попало не то число", blob)
        self.assertNotIn("Замени", blob)
        self.assertGreaterEqual(len(hints), 2)
        self.assertIn("Вопрос этой задачи", hints[0]["detail"])
        self.assertTrue(hints[0]["detail"].endswith("?"))

    def test_hint_questions_do_not_carry_a_table(self):
        bad = [
            problem.id
            for problem in all_problems()
            if problem.id.startswith("ege")
            for hint in guiding_hints(problem)
            if "|" in hint["detail"]
        ]
        self.assertEqual(bad, [])

    def test_every_ege_number_has_a_method_note(self):
        from checker.topics import topic_brief

        for number in range(1, 28):
            topic = "ЕГЭ 19–21" if number in {19, 20, 21} else f"ЕГЭ {number}"
            note = topic_brief(topic)["method"]
            self.assertTrue(note.strip(), topic)
            self.assertNotIn("ege", note.lower())
            self.assertNotRegex(note, r"\d{4,}")

    def test_public_page_hides_empty_example_block_and_waits_a_minute(self):
        root = Path(__file__).resolve().parent.parent
        js = (root / "web" / "app.js").read_text(encoding="utf-8")
        html = (root / "web" / "index.html").read_text(encoding="utf-8")
        teacher = (root / "web" / "teacher.html").read_text(encoding="utf-8")
        control = (root / "web" / "control.html").read_text(encoding="utf-8")
        playground = (root / "web" / "playground.html").read_text(encoding="utf-8")
        self.assertIn("samples.length === 0", js)
        self.assertIn("const ANS_WAIT_MS = 60 * 1000", js)
        self.assertIn("function showAnsReview", js)
        self.assertIn("function watchAnsReview", js)
        self.assertIn("Объяснение проверяльщика", js)
        for page in (html, teacher, control, playground):
            self.assertIn("v=20261216q97", page)
        teacher_js = (root / "web" / "teacher.js").read_text(encoding="utf-8")
        self.assertIn("Работа над ошибками", teacher_js)
        self.assertIn("пар «ученик и задача»", teacher_js)
        self.assertIn("data-trend", teacher_js)
        self.assertIn("/api/teacher/trend", teacher_js)
        self.assertNotIn("попыток учеников", teacher_js)
        self.assertIn("Проверяльщик занят другими работами", js)
        self.assertIn("response.status !== 503", js)
        self.assertIn('response.headers.get("Retry-After")', js)
        self.assertIn("data-collapse-review", js)
        self.assertIn("Решение можно проверять и без группы", js)
        self.assertNotIn("Не удалось войти в группу", js)
        self.assertNotIn("не откроет этот прогресс, пока сессия", js)
        self.assertIn("спросить у учителя", js)
        self.assertIn("response.status === 403", js)
        self.assertIn("response.status === 429", js)
        self.assertIn("ignoredRecoveryCode", js)
        self.assertIn("heldRecoveryCode", js)
        self.assertIn("Слишком много попыток", js)
        self.assertIn("текущей историей", js)
        control_js = (root / "web" / "control.js").read_text(encoding="utf-8")
        self.assertIn("response.status === 429", control_js)
        self.assertIn("showControlCodeNote", control_js)
        self.assertIn("showSignedInCode", control_js)
        self.assertIn("/api/student/me", control_js)
        self.assertIn("heldRecoveryCode", control_js)
        self.assertIn("Контрольная идёт с текущей историей.", control_js)
        self.assertNotIn('setStatus("Введённый код не подошёл', control_js)
        app = (root / "app.py").read_text(encoding="utf-8")
        self.assertIn("retry_after=3", app)


class StatementAndExampleTests(unittest.TestCase):
    def test_ege_lines_are_wrapped_without_new_words(self):
        from checker.statement_lines import (
            _FUNCTION_WORDS,
            _SUBPOINT,
            _previous_word,
            _words,
            awkward_new_breaks,
            break_long_lines,
        )

        long_lines = 0
        function_breaks = 0
        for problem in all_problems():
            if not problem.id.startswith("ege"):
                continue
            again = break_long_lines(problem.statement)
            self.assertEqual(again, problem.statement, problem.id)
            self.assertEqual(_words(again), _words(problem.statement), problem.id)
            self.assertEqual(awkward_new_breaks(problem.statement, again), [], problem.id)
            lines = problem.statement.splitlines()
            for index, line in enumerate(lines):
                if len(line) > 180:
                    long_lines += 1
                if index == 0 or not line or not lines[index - 1]:
                    continue
                if _previous_word(lines[index - 1]) in _FUNCTION_WORDS and _SUBPOINT.match(line) is None:
                    function_breaks += 1
        # A line with no sentence, step, or table boundary stays long.
        self.assertGreater(long_lines, 40)
        self.assertEqual(function_breaks, 0)

    def test_cited_phrases_are_not_split(self):
        by_id = {problem.id: problem.statement for problem in all_problems()}

        def pairs(problem_id):
            lines = by_id[problem_id].splitlines()
            return list(zip(lines, lines[1:]))

        for problem_id in (
            "ege13-165",
            "ege13-170",
            "ege13-177",
            "ege13-180",
            "ege13-187",
            "ege13-191",
            "ege13-197",
            "ege13-200",
            "ege13-202",
        ):
            self.assertFalse(
                any(left.endswith(" в") and right.startswith("этой") for left, right in pairs(problem_id)),
                problem_id,
            )
        self.assertFalse(any(left.endswith(" на") and right == "15." for left, right in pairs("ege17-379")))
        self.assertFalse(any(left.endswith(" и") and right.startswith("44") for left, right in pairs("ege8-229")))
        for problem_id in ("ege13-39", "ege13-53"):
            self.assertFalse(any(right.startswith("–") for _, right in pairs(problem_id)), problem_id)
        for problem_id, orphan in (
            ("ege5-414", "числа."),
            ("ege26-90", "160 185."),
            ("ege7-130", "цветов."),
        ):
            self.assertNotIn(orphan, by_id[problem_id].splitlines(), problem_id)

    def test_game_move_example_is_not_the_answer(self):
        problem = get_problem("ege19-95")
        samples = open_examples(problem)
        self.assertTrue(samples)
        hidden = _norm(problem.tests[0].stdout)
        self.assertNotEqual(_norm(samples[0]["stdout"]), hidden)
        self.assertIn("4", samples[0]["stdout"])
        self.assertNotIn(hidden, samples[0]["stdout"])


class ExplanationTests(unittest.TestCase):
    def test_visible_mismatch_names_the_gap_without_a_ready_fix(self):
        result = grade_solution(get_problem("sum-two"), "print(1)\n")
        blob = " ".join(
            [
                result.explanation.headline,
                result.explanation.what,
                result.explanation.why,
                result.explanation.how,
            ]
        )
        self.assertNotIn("Число на этом тесте другое", blob)
        self.assertNotIn("На этом тесте получается другое число", blob)
        self.assertIn("Напечатано", result.explanation.headline)
        self.assertIn("1", result.explanation.why)
        self.assertIn("5", result.explanation.why)
        self.assertNotIn("Замени `-` на `+`", blob)
        self.assertNotIn("Замени в строке", blob)

    def test_hidden_mismatch_stays_hidden(self):
        hidden = TestResult(index=0, hidden=True, verdict="WA", stdin="100 250", expected="350", got="1")
        text = _compare_numbers(1, 350, hidden, "print(1)\n")
        self.assertNotIn("350", text)
        self.assertNotIn("100 250", text)
        self.assertIn("меньше", text)
        self.assertIn("скрыт", text)
        self.assertNotIn("Число на этом тесте другое", text)


class TeacherWeakTopicTests(unittest.TestCase):
    def setUp(self):
        self.prev = os.environ.get("CHECKER_DB")
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        os.environ["CHECKER_DB"] = self.tmp.name
        from checker.store import reset_ready

        reset_ready()

    def tearDown(self):
        from checker.store import reset_ready

        reset_ready()
        if self.prev is None:
            os.environ.pop("CHECKER_DB", None)
        else:
            os.environ["CHECKER_DB"] = self.prev
        Path(self.tmp.name).unlink(missing_ok=True)

    def test_summary_groups_unsolved_work(self):
        from checker.store import record_attempt, summarize

        record_attempt("Аня", "sum-two", "fail", 0, 5, "fail", "print(0)")
        record_attempt("Аня", "sum-two", "fail", 0, 5, "fail", "print(1)")
        summary = summarize()
        topic = next(item for item in summary["topics"] if item["topic"] == "ввод-вывод")
        self.assertGreaterEqual(topic["unsolved"], 1)
        self.assertIn("weak_topics", summary)
        self.assertTrue(any(item["topic"] == "ввод-вывод" for item in summary["weak_topics"]))
        task = next(item for item in summary["hard_tasks"] if item["problem_id"] == "sum-two")
        self.assertGreaterEqual(task["stuck_students"], 1)
        self.assertIn("unsolved", topic)

    def test_one_student_trend_shows_days_and_failures(self):
        from checker.store import record_attempt, student_trend, summarize

        record_attempt("Боря", "sum-two", "fail", 0, 1, "fail", "print(0)", ts=1_700_000_000)
        record_attempt("Боря", "sum-two", "ok", 1, 1, "ok", "print(5)", ts=1_700_086_400)
        summary = summarize()
        student = next(item for item in summary["students"] if item["name"] == "Боря")
        trend = student_trend(student["id"])
        self.assertTrue(trend["ok"])
        self.assertGreaterEqual(len(trend["days"]), 1)
        self.assertGreaterEqual(trend["days"][-1]["solved"], 1)
        self.assertTrue(any(item["problem_id"] == "sum-two" for item in trend["tasks"]))
        self.assertTrue(trend["topics"])


if __name__ == "__main__":
    unittest.main()
