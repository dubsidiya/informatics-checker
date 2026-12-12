# -*- coding: utf-8 -*-
"""A slow server-only ans review must not hide the automatic explanation."""

import os
import sys
import time
import types
import unittest

os.environ.setdefault("CHECKER_ENV", "test")
os.environ.setdefault("CHECKER_RUNNER", "local")

from checker.models import Explanation, GradeResult
from checker.problems import get_problem
from checker.review_hooks import apply_ans_review


def _result() -> GradeResult:
    return GradeResult(
        status="fail",
        message="нет",
        passed=0,
        total=1,
        explanation=Explanation(
            headline="Напечатано 1, нужно 5",
            what="Программа напечатала 1, а нужно 5.",
            why="автоматический разбор: ответ на 4 меньше",
            how="Сверь пример из условия.",
        ),
    )


class AnsReviewBudgetTests(unittest.TestCase):
    def tearDown(self):
        sys.modules.pop("checker.ans_review", None)

    def test_missing_module_keeps_the_automatic_explanation(self):
        result = _result()
        started = time.monotonic()
        done = apply_ans_review(get_problem("sum-two"), result, "print(1)\n", timeout=1)
        self.assertFalse(done)
        self.assertLess(time.monotonic() - started, 0.5)
        self.assertIn("автоматический разбор", result.explanation.why)

    def test_slow_ans_does_not_block_and_automatic_text_stays(self):
        module = types.ModuleType("checker.ans_review")

        def add_ans_review(problem, result, source):
            time.sleep(1.2)
            result.explanation.why = "поздний разбор ans"
            result.explanation.mentor = "ans"

        module.add_ans_review = add_ans_review
        sys.modules["checker.ans_review"] = module
        result = _result()
        frozen_why = result.explanation.why
        started = time.monotonic()
        done = apply_ans_review(get_problem("sum-two"), result, "print(1)\n", timeout=0.2)
        elapsed = time.monotonic() - started
        self.assertFalse(done)
        self.assertLess(elapsed, 0.8)
        self.assertEqual(result.explanation.why, frozen_why)
        self.assertEqual(result.explanation.mentor, "")

    def test_fast_ans_is_kept_on_top_of_the_automatic_explanation(self):
        module = types.ModuleType("checker.ans_review")

        def attach_ans_review(problem, result, source):
            result.explanation.mentor = "Разбор наставника: сверь формат ввода со строками input()."

        module.attach_ans_review = attach_ans_review
        sys.modules["checker.ans_review"] = module
        result = _result()
        done = apply_ans_review(get_problem("sum-two"), result, "print(1)\n", timeout=1)
        self.assertTrue(done)
        self.assertIn("формат ввода", result.explanation.mentor)
        self.assertIn("автоматический разбор", result.explanation.why)


if __name__ == "__main__":
    unittest.main()
