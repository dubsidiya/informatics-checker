# -*- coding: utf-8 -*-
import json
import os
import unittest

os.environ.setdefault("CHECKER_ENV", "test")
os.environ.setdefault("CHECKER_RUNNER", "local")

from checker.grade import grade_solution
from checker.problems import all_problems, get_problem


class ExplainTests(unittest.TestCase):
    def test_ok_headline_is_russian(self):
        result = grade_solution(get_problem("sum-two"), "a, b = map(int, input().split())\nprint(a + b)\n")
        self.assertEqual(result.status, "ok")
        self.assertTrue(
            "Задача сдана" in result.explanation.headline
            or "сдана" in (result.explanation.headline + result.explanation.what).lower()
            or "получилось" in result.explanation.headline.lower()
        )
        self.assertTrue(result.explanation.next_step.strip())
        self.assertIn("быстр", result.explanation.next_step.lower())

    def test_accepted_ege15_gets_faster_method_without_answer(self):
        result = grade_solution(
            get_problem("ege15-105"),
            "best = 0\nfor a in range(20, 60):\n    for b in range(a, 60):\n        ok = True\n        for x in range(20, 60):\n            A = a <= x <= b\n            P = 44 <= x <= 49\n            Q = 28 <= x <= 53\n            if not ((not A or P) or Q):\n                ok = False\n        if ok:\n            best = max(best, b - a)\nprint(best)\n",
        )
        self.assertEqual(result.status, "ok")
        tip = result.explanation.next_step.lower()
        self.assertIn("импликац", tip)
        self.assertNotIn("25", tip)

    def test_string_concat_has_what_why_how(self):
        result = grade_solution(
            get_problem("sum-two"),
            "a, b = input().split()\nprint(a + b)\n",
        )
        self.assertEqual(result.status, "fail")
        exp = result.explanation
        self.assertIsNotNone(exp)
        blob = (exp.what + exp.why + exp.how).lower()
        self.assertTrue("int" in blob or "\u0441\u0442\u0440\u043e\u043a" in blob or "23" in blob)
        self.assertIn("what", result.to_dict()["explanation"])
        self.assertTrue(exp.how.strip())
        self.assertTrue((exp.intent or "").strip())
        self.assertTrue((exp.thought or "").strip())
        self.assertTrue((exp.question or "").strip())
        self.assertTrue((exp.self_check or "").strip())
        self.assertIn("'2' + '3'", exp.question)
        self.assertTrue(
            "\u0441\u043b\u043e\u0436" in exp.intent.lower()
            or "\u0447\u0438\u0441" in exp.intent.lower()
            or "\u0441\u0442\u0440\u043e\u043a" in exp.intent.lower()
        )

    def test_syntax_colon_tells_what_to_do(self):
        result = grade_solution(get_problem("sum-two"), "if True\n    print(1)\n")
        self.assertEqual(result.status, "syntax")
        exp = result.explanation
        self.assertEqual(exp.kind, "syntax")
        self.assertIn(":", exp.how)
        self.assertTrue((exp.intent or "").strip())

    def test_name_error_mentions_name(self):
        result = grade_solution(get_problem("sum-two"), "print(xyz)\n")
        self.assertEqual(result.status, "fail")
        blob = (result.explanation.what + result.explanation.why + result.explanation.how)
        self.assertIn("xyz", blob)

    def test_hidden_ege_answer_not_in_explanation(self):
        problem = get_problem("ege17-271")
        hidden = next(case.stdout for case in problem.tests if case.hidden)
        result = grade_solution(problem, "print(2, -13)\n")
        payload = json.dumps(result.to_dict(), ensure_ascii=False)
        self.assertNotIn(hidden, payload)
        self.assertNotIn("-587", payload)

    def test_ege5_how_explains_algorithm(self):
        result = grade_solution(get_problem("ege5-282"), "print(1)\n")
        how = (result.explanation.how or "").lower()
        self.assertTrue("двоич" in how or "троич" in how or "алгоритм" in how)
        self.assertNotIn("ровно одно", how)

    def test_ege24_how_explains_string_scan(self):
        result = grade_solution(get_problem("ege24-265"), "print(4)\n")
        how = (result.explanation.how or "").lower()
        self.assertIn("файл", how)
        self.assertIn("24.txt", result.explanation.how)
        self.assertTrue("строк" in how or "цепоч" in how)

    def test_game_how_explains_position_codes(self):
        result = grade_solution(get_problem("ege20-petya-second"), "print(24)\n")
        how = (result.explanation.how or "").lower()
        self.assertTrue("стратег" in how or "переб" in how)
        self.assertNotIn("сосед", how)

    def test_ege17_range_how_is_not_about_pairs(self):
        result = grade_solution(get_problem("ege17-1"), "print(1)\n")
        how = (result.explanation.how or "").lower()
        self.assertNotIn("\u0441\u043e\u0441\u0435\u0434", how)
        self.assertTrue(
            "%" in how
            or "\u0434\u0435\u043b" in how
            or "\u043a\u043e\u043d\u0441\u0442\u0430\u043d" in how
            or "\u0433\u043e\u0442\u043e\u0432" in how
            or "\u0434\u0432\u0430 \u0447\u0438\u0441\u043b" in how
            or "\u043a\u043e\u043b\u0438\u0447" in how
        )

    def test_intent_sees_hardcoded_answer(self):
        result = grade_solution(get_problem("ege17-1"), "print(1)\n")
        intent = (result.explanation.intent or "").lower()
        self.assertTrue(intent)
        self.assertIn("intent", result.to_dict()["explanation"])
        self.assertTrue(
            "\u043d\u0430\u043f\u0435\u0447\u0430\u0442" in intent
            or "\u0433\u043e\u0442\u043e\u0432" in intent
            or "\u043f\u0440\u0438\u043c\u0435\u0440" in intent
        )

    def test_intent_sees_range_filter(self):
        code = (
            "k = 0\n"
            "m = 0\n"
            "for x in range(1012, 9639):\n"
            "    if x % 3 == 0:\n"
            "        k += 1\n"
            "        m = x\n"
            "print(k, m)\n"
        )
        result = grade_solution(get_problem("ege17-1"), code)
        self.assertEqual(result.status, "fail")
        intent = (result.explanation.intent or "").lower()
        self.assertTrue(
            "\u043e\u0442\u0440\u0435\u0437" in intent
            or "\u0446\u0438\u043a\u043b" in intent
            or "\u0447\u0438\u0441\u043b" in intent
        )

    def test_name_error_intent_mentions_xyz(self):
        result = grade_solution(get_problem("sum-two"), "print(xyz)\n")
        self.assertIn("xyz", result.explanation.intent or "")


def _fields(result) -> str:
    exp = result.explanation
    return " ".join([exp.headline, exp.what, exp.why, exp.how, exp.intent, exp.thought])


class ConcreteDifferenceTests(unittest.TestCase):
    def test_visible_mismatch_names_printed_value_and_gap(self):
        result = grade_solution(get_problem("sum-two"), "print(1)\n")
        self.assertEqual(result.status, "fail")
        blob = _fields(result)
        self.assertNotIn("Число на этом тесте другое", blob)
        self.assertIn("1", result.explanation.why)
        self.assertIn("5", result.explanation.why)
        self.assertIn("меньше", result.explanation.why)
        self.assertIn("Напечатано", result.explanation.headline)
        payload = json.dumps(result.to_dict(), ensure_ascii=False)
        self.assertNotIn("100 250", payload)
        self.assertNotIn("350", payload)
        self.assertNotIn("-15", payload)

    def test_hidden_mismatch_does_not_quote_answer_or_input(self):
        from checker.logic import _compare_numbers
        from checker.models import TestResult

        hidden = TestResult(
            index=0,
            hidden=True,
            verdict="WA",
            stdin="100 250",
            expected="350",
            got="1",
        )
        text = _compare_numbers(1, 350, hidden, "print(1)\n")
        self.assertNotIn("350", text)
        self.assertNotIn("100 250", text)
        self.assertNotIn("Число на этом тесте другое", text)
        self.assertIn("меньше", text)
        self.assertIn("скрыт", text)

    def test_eof_two_inputs_explains_one_line_format(self):
        result = grade_solution(
            get_problem("sum-two"),
            "a = input()\nb = input()\nprint(a + b)\n",
        )
        self.assertEqual(result.status, "fail")
        first = next(item for item in result.tests if item.verdict != "OK")
        self.assertEqual(first.error_type, "EOFError")
        blob = _fields(result)
        self.assertIn("одной строке", blob.lower())
        self.assertIn("EOFError", blob)
        self.assertIn("2 3", blob)
        self.assertNotIn("input() вернул строку", blob)
        self.assertNotIn("«2» + «3»", blob)
        self.assertNotIn("склеи", blob.lower())
        payload = json.dumps(result.to_dict(), ensure_ascii=False)
        self.assertNotIn("input() вернул строку", payload)
        self.assertNotIn("100 250", payload)
        self.assertNotIn("350", payload)

    def test_eof_after_separate_int_calls_is_still_the_format(self):
        result = grade_solution(
            get_problem("sum-two"),
            "a = input()\nb = input()\nprint(int(a) + int(b))\n",
        )
        first = next(item for item in result.tests if item.verdict != "OK")
        self.assertEqual(first.error_type, "EOFError")
        blob = _fields(result)
        self.assertEqual(result.explanation.headline, "Числа стоят в одной строке")
        self.assertIn("одной строке", blob.lower())
        self.assertNotIn("input() вернул строку", result.explanation.headline)
        self.assertNotIn("input() вернул строку", result.explanation.why)
        self.assertNotIn("input() вернул строку", result.explanation.how)

    def test_multiplication_is_not_called_an_off_by_one(self):
        result = grade_solution(
            get_problem("sum-two"),
            "a, b = map(int, input().split())\nprint(a * b)\n",
        )
        blob = _fields(result)
        self.assertIn("6", result.explanation.headline + result.explanation.why)
        self.assertIn("5", result.explanation.why)
        self.assertIn("умнож", blob.lower())
        self.assertNotIn("Отличие на 1", blob)
        self.assertNotIn("Замени", result.explanation.how)

    def test_zero_division_is_not_a_passed_example(self):
        result = grade_solution(get_problem("sum-two"), "print(1/0)\n")
        self.assertEqual(result.explanation.headline, "Деление на ноль")
        blob = _fields(result)
        self.assertIn("ZeroDivisionError", blob)
        self.assertNotIn("примеры прошли", blob.lower())
        self.assertNotIn("Примеры проходят", result.explanation.headline)

    def test_ready_made_edit_becomes_a_question(self):
        from checker.explain import _as_student_step

        repeat = _as_student_step("Допиши `repeat=5`.")
        self.assertNotIn("Допиши", repeat)
        self.assertIn("repeat", repeat)
        self.assertIn("?", repeat)
        sign = _as_student_step("Замени `or` на `and`.")
        self.assertNotIn("Замени", sign)
        self.assertIn("`or`", sign)
        self.assertIn("`and`", sign)
        kept = _as_student_step("Между числами стоит минус. Условие просит сложить их или вычесть?")
        self.assertIn("минус", kept)

    def test_strict_implication_is_not_called_equality(self):
        from checker.solutions import solution_source

        source = solution_source("ege2-180")
        self.assertTrue(source)
        result = grade_solution(get_problem("ege2-180"), source.replace("<=", "<", 1))
        self.assertNotIn("равенство", result.explanation.headline.lower())
        self.assertIn("<", result.explanation.why)
        self.assertNotIn("Замени", result.explanation.how)

    def test_constant_print_names_the_output(self):
        problem = next(
            item
            for item in all_problems()
            if item.id.startswith("ege")
            and not item.files
            and any(hint.get("title") == "Граница отрезка не та" for hint in item.mistake_hints)
        )
        result = grade_solution(problem, "print(0)\n")
        if result.status == "ok":
            self.skipTest("print(0) happens to be the answer")
        blob = _fields(result)
        self.assertIn("0", result.explanation.headline)
        self.assertNotIn("Граница отрезка не та", blob)
        self.assertNotIn("Считался не тот набор объектов", blob)


if __name__ == "__main__":
    unittest.main()
