# -*- coding: utf-8 -*-
import json
import os
import unittest

os.environ.setdefault("CHECKER_ENV", "test")
os.environ.setdefault("CHECKER_RUNNER", "local")

from checker.explain import deepen_explanation, reconcile_saved_explanation
from checker.grade import grade_solution
from checker.problems import get_problem


def _blob(result) -> str:
    exp = result.explanation
    return " ".join(
        [
            exp.headline,
            exp.what,
            exp.why,
            exp.how,
            exp.intent,
            exp.thought,
            exp.question,
            exp.retry,
        ]
    )


class PedagogyPortTests(unittest.TestCase):
    def test_range_n_names_the_bug(self):
        result = grade_solution(
            get_problem("sum-1-n"),
            "n = int(input())\ns = 0\nfor i in range(n):\n    s += i\nprint(s)\n",
        )
        self.assertEqual(result.status, "fail")
        self.assertIn("range не включает N", result.explanation.headline)
        self.assertNotIn("Сделай именно это", result.explanation.how)
        self.assertNotIn("Число на этом тесте другое", result.explanation.headline)

    def test_range_hint_survives_a_comment(self):
        result = grade_solution(
            get_problem("sum-1-n"),
            "n = int(input())\ns = 0\nfor i in range(n):  # range(1, n+1)\n    s += i\nprint(s)\n",
        )
        self.assertEqual(result.status, "fail")
        self.assertIn("range не включает N", result.explanation.headline)

    def test_unique_count_without_set(self):
        result = grade_solution(
            get_problem("unique-count"),
            "n = int(input())\na = list(map(int, input().split()))\nprint(len(a))\n",
        )
        self.assertEqual(result.status, "fail")
        self.assertIn("уникальн", result.explanation.headline.lower())

    def test_two_pointer_palindrome_does_not_claim_self_compare(self):
        source = (
            "s = input()\n"
            "i, j = 0, len(s) - 1\n"
            "ok = True\n"
            "while i < j:\n"
            "    if s[i] != s[j]:\n"
            "        ok = False\n"
            "    i += 1\n"
            "    j -= 1\n"
            "print('YES' if ok else 'NO')\n"
        )
        result = grade_solution(get_problem("palindrome"), source)
        self.assertEqual(result.status, "fail")
        blob = _blob(result).lower()
        self.assertNotIn("с собой всегда", blob)
        self.assertIn("регистр", result.explanation.headline.lower())

    def test_ege5_zero_one_is_not_range(self):
        result = grade_solution(
            get_problem("ege5-exclusive-or"),
            "a, b = map(int, input().split())\nprint(int(a % 2 == 0 or b % 3 == 0))\n",
        )
        self.assertEqual(result.status, "fail")
        blob = _blob(result).lower()
        self.assertNotIn("range не включает", blob)
        self.assertTrue("ровно одно" in blob or "хотя бы" in blob)

    def test_second_max_forgot_n_is_not_empty_output(self):
        result = grade_solution(
            get_problem("second-max"),
            "a = list(map(int, input().split()))\nprint(sorted(set(a))[-2])\n",
        )
        self.assertEqual(result.status, "fail")
        self.assertNotIn("ничего не вывела", result.explanation.headline.lower())
        self.assertIn("перв", result.explanation.headline.lower())


class RemainingExplanationTests(unittest.TestCase):
    def test_leap_year_and_instead_of_or(self):
        result = grade_solution(
            get_problem("leap-year"),
            "y = int(input())\n"
            "if y % 4 == 0 and y % 100 != 0 and y % 400 == 0:\n"
            "    print('YES')\n"
            "else:\n"
            "    print('NO')\n",
        )
        self.assertEqual(result.status, "fail")
        blob = _blob(result).lower()
        self.assertIn("високосн", result.explanation.headline.lower())
        self.assertNotIn("наоборот", blob)
        self.assertNotIn("готовое число", blob)

    def test_print_inside_loop_is_not_a_prompt(self):
        result = grade_solution(
            get_problem("sum-1-n"),
            "n = int(input())\n"
            "s = 0\n"
            "for i in range(1, n + 1):\n"
            "    s += i\n"
            "    print(s)\n",
        )
        self.assertEqual(result.status, "fail")
        blob = _blob(result).lower()
        self.assertIn("цикл", result.explanation.headline.lower())
        self.assertNotIn("введите n", blob)

    def test_nameerror_accumulator_does_not_suggest_input(self):
        result = grade_solution(
            get_problem("sum-1-n"),
            "n = int(input())\nfor i in range(1, n + 1):\n    s += i\nprint(s)\n",
        )
        self.assertEqual(result.status, "fail")
        how = result.explanation.how.lower()
        self.assertIn("s=0", how.replace(" ", ""))
        self.assertNotIn("int(input())", how)

    def test_factorial_started_at_zero(self):
        result = grade_solution(
            get_problem("factorial"),
            "n = int(input())\nf = 0\nfor i in range(1, n + 1):\n    f *= i\nprint(f)\n",
        )
        self.assertEqual(result.status, "fail")
        self.assertIn("нуля", result.explanation.headline.lower())
        self.assertNotIn("Число на этом тесте другое", result.explanation.headline)

    def test_second_max_keeps_duplicates(self):
        result = grade_solution(
            get_problem("second-max"),
            "n = int(input())\na = list(map(int, input().split()))\nprint(sorted(a)[-2])\n",
        )
        self.assertEqual(result.status, "fail")
        self.assertIn("дубликат", result.explanation.headline.lower())
        self.assertNotIn("Число на этом тесте другое", result.explanation.headline)

    def test_boundary_recipe_is_not_the_headline(self):
        result = grade_solution(
            get_problem("palindrome"),
            "print(input())\n",
        )
        self.assertEqual(result.status, "fail")
        self.assertNotEqual(result.explanation.headline, "Граница проверена не отдельно")
        blob = _blob(result)
        self.assertNotIn("Граница проверена не отдельно", blob)

    def test_crash_headline_is_specific(self):
        result = grade_solution(get_problem("sum-two"), "print(xyz)\n")
        self.assertEqual(result.status, "fail")
        self.assertNotIn("Я вижу, на какой команде", result.explanation.headline)
        self.assertTrue(result.explanation.headline.strip())

    def test_tle_on_sum_does_not_mention_lru_cache(self):
        result = grade_solution(
            get_problem("sum-1-n"),
            "n = int(input())\ns = 0\ni = 0\nwhile i < n:\n    s += i\nprint(s)\n",
        )
        self.assertEqual(result.status, "fail")
        first = next((item for item in result.tests if item.verdict != "OK"), None)
        if first is None or first.verdict != "TLE":
            self.skipTest("loop finished before the time limit on this machine")
        blob = _blob(result).lower()
        self.assertNotIn("lru_cache", blob)
        self.assertNotIn("№16", blob)

    def test_retry_does_not_overwrite_thought(self):
        problem = get_problem("sum-two")
        result = grade_solution(problem, "a, b = input().split()\nprint(a + b)\n")
        thought = result.explanation.thought
        deepen_explanation(problem, result, 2)
        self.assertEqual(result.explanation.thought, thought)
        self.assertIn("проверялась", result.explanation.retry)
        self.assertNotIn("Ты уже проверял", result.explanation.retry)

    def test_advice_does_not_hand_the_fix(self):
        result = grade_solution(
            get_problem("sum-two"),
            "a, b = input().split()\nprint(a - b)\n",
        )
        self.assertEqual(result.status, "fail")
        how = result.explanation.how
        self.assertNotIn("Замени `-` на `+`", how)
        self.assertNotIn("Сделай именно это", how)

    def test_conditions_27_is_not_nine_or_nine(self):
        problem = get_problem("author-conditions-27")
        self.assertNotIn("9 или 9", problem.statement)
        self.assertIn("9 или 11", problem.statement)
        result = grade_solution(problem, "x=int(input())\nprint(int(x==9 or x==11))\n")
        self.assertEqual(result.status, "ok")

    def test_no_hidden_leak_or_corruption(self):
        cases = [
            ("sum-1-n", "n = int(input())\ns = 0\nfor i in range(n):\n    s += i\nprint(s)\n"),
            ("palindrome", "s = input()\nprint('YES' if s == s[::-1] else 'NO')\n"),
            ("leap-year", "y = int(input())\nif y % 4 == 0 and y % 100 != 0 and y % 400 == 0:\n    print('YES')\nelse:\n    print('NO')\n"),
            ("factorial", "n = int(input())\nf = 0\nfor i in range(1, n + 1):\n    f *= i\nprint(f)\n"),
        ]
        for problem_id, source in cases:
            with self.subTest(problem_id=problem_id):
                problem = get_problem(problem_id)
                result = grade_solution(problem, source)
                payload = json.dumps(result.to_dict(), ensure_ascii=False)
                self.assertNotIn("нскрытый ответор", payload)
                self.assertNotIn("рскрытый ответотаешь", payload)
                for case in problem.tests:
                    if not case.hidden:
                        continue
                    secret = (case.stdout or "").strip()
                    if len(secret) >= 4:
                        self.assertNotIn(secret, payload)


class ExplanationAccuracyTests(unittest.TestCase):
    def test_range_1_n_is_not_described_as_range_n(self):
        result = grade_solution(
            get_problem("sum-1-n"),
            "n = int(input())\ns = 0\nfor i in range(1, n):\n    s += i\nprint(s)\n",
        )
        self.assertEqual(result.status, "fail")
        shown = f"{result.explanation.why}\n{result.explanation.how}"
        self.assertNotIn("Замени `range(n)`", shown)
        self.assertNotIn("range(n) даёт", shown)
        self.assertIn("range(1, n)", shown)
        self.assertIn("range не включает N", result.explanation.headline)

    def test_teaching_words_survive_hidden_tests(self):
        palindrome = grade_solution(
            get_problem("palindrome"),
            "s = input()\nprint('YES' if s == s[::-1] else 'NO')\n",
        )
        text = json.dumps(palindrome.to_dict(), ensure_ascii=False)
        self.assertIn("Анна", text)
        self.assertNotIn("Abba", text)
        self.assertNotIn("скрытый ответ", text)

        leap = grade_solution(
            get_problem("leap-year"),
            "y = int(input())\n"
            "if y % 4 == 0 and y % 100 != 0 and y % 400 == 0:\n"
            "    print('YES')\n"
            "else:\n"
            "    print('NO')\n",
        )
        leap_text = json.dumps(leap.to_dict(), ensure_ascii=False)
        self.assertIn("1600", leap_text)
        self.assertIn("1900", leap_text)
        self.assertNotIn("2000", leap_text)
        self.assertNotIn("скрытый ответ", leap_text)

    def test_hidden_samples_stay_out_of_real_reviews(self):
        import re

        for problem_id, source in (
            ("palindrome", "s = input()\nprint('YES' if s == s[::-1] else 'NO')\n"),
            ("leap-year", "y = int(input())\nprint('NO')\n"),
            ("sum-1-n", "print(0)\n"),
            ("ege17-271", "print(0)\n"),
            ("pair-sum", "print(0)\n"),
            ("even-odd", "print(0)\n"),
            ("count-vowels", "print(0)\n"),
        ):
            problem = get_problem(problem_id)
            result = grade_solution(problem, source)
            blob = json.dumps(result.to_dict(), ensure_ascii=False)
            visible = "\n".join(
                [
                    problem.statement,
                    problem.input_format,
                    problem.output_format,
                    problem.title,
                ]
                + [example.stdin + "\n" + example.stdout for example in problem.examples]
                + [
                    (case.stdin or "") + "\n" + (case.stdout or "")
                    for case in problem.tests
                    if not case.hidden
                ]
            )
            for case in problem.tests:
                if not case.hidden:
                    continue
                for secret in ((case.stdin or "").strip(), (case.stdout or "").strip()):
                    if len(secret) < 2 or secret in visible or "\n" in secret:
                        continue
                    with self.subTest(problem_id=problem_id, secret=secret[:40]):
                        if secret.lstrip("-").isdigit() and len(secret.lstrip("-")) <= 2:
                            self.assertNotIn(f"«{secret}»", blob)
                            self.assertNotIn(f"нужно {secret}", blob.lower())
                        else:
                            self.assertIsNone(
                                re.search(rf"(?<![\w]){re.escape(secret)}(?![\w])", blob),
                                blob,
                            )

    def test_named_school_mistakes(self):
        cases = [
            ("count-vowels", "s = input().lower()\nprint(sum(ch in 'aeiou' for ch in s))\n", "латин"),
            ("digit-sum", "n = int(input())\nprint(n % 10)\n", "цифр"),
            ("last-digit", "n = int(input())\nprint(n // 10)\n", "10"),
            ("gcd-two", "a, b = map(int, input().split())\nprint(min(a, b))\n", "нод"),
            ("to-binary", "n = int(input())\nprint(bin(n))\n", "0b"),
            ("reverse-digits", "n = int(input())\nprint(str(n)[::-1])\n", "строк"),
            ("prefix-sum", "n = int(input())\na = list(map(int, input().split()))\nprint(sum(a))\n", "префикс"),
            ("repeat-string", "s = input()\nk = int(input())\nprint(s + str(k))\n", "повтор"),
            ("min-of-n", "n = int(input())\na = list(map(int, input().split()))\nprint(max(a))\n", "минимум"),
            ("count-even", "n = int(input())\na = list(map(int, input().split()))\nprint(sum(x % 2 for x in a))\n", "нечёт"),
            ("abs-diff", "a, b = map(int, input().split())\nprint(a - b)\n", "модул"),
            (
                "school-grade",
                "n = int(input())\nprint(2 if n < 51 else 3 if n < 70 else 4 if n < 90 else 5)\n",
                "50",
            ),
        ]
        for problem_id, source, needle in cases:
            with self.subTest(problem_id=problem_id):
                result = grade_solution(get_problem(problem_id), source)
                self.assertEqual(result.status, "fail")
                blob = _blob(result).lower()
                self.assertIn(needle, blob)
                self.assertNotIn("на этом тесте получается другое число", blob)
                self.assertNotIn("пройди пример из условия вручную", blob)
                self.assertNotIn("скрытый ответ", json.dumps(result.to_dict(), ensure_ascii=False))

    def test_factorial_names_the_accumulator(self):
        result = grade_solution(
            get_problem("factorial"),
            "n = int(input())\nf = 0\nfor i in range(1, n + 1):\n    f *= i\nprint(f)\n",
        )
        self.assertIn("`f`", result.explanation.how)
        self.assertNotIn("`p`", result.explanation.how)

    def test_saved_range_line_is_rewritten_for_the_real_code(self):
        saved = {
            "headline": "range не включает N",
            "why": "Замени `range(n)` на `range(1, n + 1)`.",
            "how": "range(n) даёт 0 … n-1. Если само N должно войти, какой второй аргумент нужен?",
        }
        fixed = reconcile_saved_explanation(
            "n = int(input())\nfor i in range(1, n):\n    pass\n",
            saved,
        )
        self.assertNotIn("Замени `range(n)`", fixed["why"])
        self.assertIn("range(1, n)", fixed["why"])
        self.assertNotIn("range(n) даёт", fixed["how"])

        unrelated = reconcile_saved_explanation("print(1)\n", dict(saved))
        self.assertNotIn("range(n)", unrelated["why"])
        self.assertNotIn("range(n)", unrelated["how"])
        self.assertNotEqual(unrelated["headline"], "range не включает N")

        kept = reconcile_saved_explanation("for i in range(n):\n    pass\n", dict(saved))
        self.assertIn("Замени `range(n)`", kept["why"])


if __name__ == "__main__":
    unittest.main()
