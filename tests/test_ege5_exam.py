# -*- coding: utf-8 -*-
"""The ЕГЭ 5 topic is the approved list of 30 exam tasks, each with one hidden answer."""
import os
import unittest

os.environ.setdefault("CHECKER_ENV", "test")
os.environ.setdefault("CHECKER_RUNNER", "local")

from checker.grade import grade_solution
from checker.problems import all_problems
from checker.solutions import solution_source

# Polyakov number -> answer checked by solving the algorithm in the statement.
ANSWERS = {
    "ege5-282": "23",
    "ege5-285": "65",
    "ege5-291": "8",
    "ege5-292": "24",
    "ege5-301": "16",
    "ege5-315": "15",
    "ege5-333": "141",
    "ege5-334": "20",
    "ege5-372": "19",
    "ege5-373": "24",
    "ege5-374": "109",
    "ege5-375": "78",
    "ege5-376": "126",
    "ege5-377": "109",
    "ege5-397": "176",
    "ege5-398": "64",
    "ege5-399": "16",
    "ege5-400": "21",
    "ege5-413": "26",
    "ege5-414": "243",
    "ege5-428": "31",
    "ege5-429": "84",
    "ege5-430": "64",
    "ege5-431": "567",
    "ege5-432": "12",
    "ege5-433": "8",
    "ege5-434": "108",
    "ege5-435": "17",
    "ege5-436": "82",
    "ege5-437": "8",
}

REMOVED = {
    "ege5-logic-table",
    "ege5-boolean-condition",
    "ege5-exclusive-or",
    "author-ege5-01",
    "author-ege5-10",
}


class Ege5ExamTests(unittest.TestCase):
    def test_topic_still_contains_the_thirty_exam_tasks(self):
        problems = all_problems()
        topic = [item for item in problems if item.topic == "ЕГЭ 5"]
        ids = [item.id for item in topic]
        self.assertGreaterEqual(len(ids), 40)
        for problem_id in ANSWERS:
            self.assertIn(problem_id, ids)
        kept = [item for item in topic if item.id in ANSWERS]
        self.assertTrue(all(not item.author_created for item in kept))
        self.assertTrue(REMOVED.isdisjoint({item.id for item in problems}))

    def test_hidden_answer_and_reference_solution(self):
        by_id = {item.id: item for item in all_problems()}
        for problem_id, answer in ANSWERS.items():
            problem = by_id[problem_id]
            self.assertEqual(problem.input_format, "Ввода нет. Все данные даны в условии.")
            self.assertEqual(len(problem.tests), 1)
            case = problem.tests[0]
            self.assertTrue(case.hidden)
            self.assertEqual(case.stdin, "")
            self.assertEqual(case.stdout, answer)
            self.assertIn("Полякова", problem.provenance)
            self.assertTrue(problem.statement.startswith("("))
            lines = [line for line in problem.statement.splitlines() if line.strip()]
            self.assertGreater(len(lines), 1, problem_id)
            self.assertTrue(
                any(line[:2] in {"1.", "1)"} or line.startswith("1)") for line in lines),
                problem_id,
            )
            self.assertTrue(
                any(line.startswith("Укажите") or line.startswith("В результате") for line in lines),
                problem_id,
            )
            result = grade_solution(problem, solution_source(problem_id))
            self.assertEqual(result.status, "ok", problem_id)

    def test_wrong_constant_does_not_pass(self):
        problem = next(item for item in all_problems() if item.id == "ege5-282")
        result = grade_solution(problem, "print(1)\n")
        self.assertEqual(result.status, "fail")


if __name__ == "__main__":
    unittest.main()
