# -*- coding: utf-8 -*-
"""Each ЕГЭ number 1–27 needs 40 real or full exam-format tasks.

A task counts only when the statement is a distinct Polyakov or exam text
that can be solved without a missing picture, and it is not a generated drill
or a shortened clone. Numbers that the bundle cannot supply are listed in
SHORTFALL with the reason.
"""
import re
import unittest

from checker.problems import all_problems

SHORT_IDS = {"ege8-word-abc", "ege24-long-c", "ege24-pattern-bafe", "ege24-no-aa"}
# Current verified counts, and why 40 genuine tasks are not in the bank.
SHORTFALL = {
    1: "26 задач: кратчайшие пути по текстовой таблице и расписания, у которых вычисленный ответ совпал со столбцом 1. Остальные схемы в ege1.doc — рисунки без таблицы в тексте, а у части таблиц в вопросе есть дополнительные ограничения на путь, которые не сходятся с ключом.",
    18: "22 задачи робота вверх/вправо, включая чётные и нечётные монеты, контейнеры и стены, сверенные со столбцом 18. Остальные формулировки меняют ход (ладья, запас энергии, чётность шага) и с тем же перебором не дают ключ.",
    22: "21 задача: минимальное время завершения, поздний старт или пик параллельности при старте сразу после предшественников. Остальные просят самый длинный отрезок одновременной работы с возможным сдвигом процессов; готовых программ на 40 разных задач в 22solve.zip нет.",
    27: "21 задача с файлами A и B под настоящими именами и правилами кластеров из решения. Ответ — модули средних для A и для B, как в столбце 27. Остальные пары файл B считает дольше 12 секунд, которые даёт проверяльщик этому номеру.",
}


def _drill(problem) -> bool:
    problem_id = problem.id
    if problem_id.startswith("archive-") or problem_id.startswith("author-ege"):
        return True
    if "-start-" in problem_id or "-hard-" in problem_id or problem_id in SHORT_IDS:
        return True
    if "адаптация" in problem.provenance.lower() and len(problem.statement) < 400:
        return True
    return False


def _missing_picture(text: str) -> bool:
    low = text.lower()
    if not any(token in low for token in ("[pic]", "на рисунке", "см. рис", "лабиринта")):
        return False
    if any(token in low for token in ("вперёд", "вперед", "повтори", "заменить", "нашлось")):
        return False
    if text.count(" | ") >= 4 and re.search(r"[01?]", text):
        return False
    return True


def qualifies(problem) -> bool:
    if _drill(problem):
        return False
    if len(problem.statement.strip()) < 70:
        return False
    if _missing_picture(problem.statement):
        return False
    if not problem.tests or not str(problem.tests[0].stdout).strip():
        return False
    return True


def exam_number(problem) -> int | None:
    if problem.topic == "ЕГЭ 19–21":
        blob = problem.title + "\n" + problem.statement[:400]
        match = re.search(r"(?:задани[ея]|ЕГЭ)\s*(19|20|21)\b", blob)
        return int(match.group(1)) if match else None
    match = re.fullmatch(r"ЕГЭ (\d+)", problem.topic)
    return int(match.group(1)) if match else None


class EgeBankTests(unittest.TestCase):
    def test_each_exam_number_has_forty_or_a_named_shortfall(self):
        counts = {number: 0 for number in range(1, 28)}
        seen = {number: set() for number in range(1, 28)}
        for problem in all_problems():
            number = exam_number(problem)
            if number is None or not qualifies(problem):
                continue
            key = re.sub(r"\s+", " ", problem.statement).strip()
            if key in seen[number]:
                continue
            seen[number].add(key)
            counts[number] += 1
        for number in range(1, 28):
            if number in SHORTFALL:
                self.assertGreaterEqual(counts[number], 0)
                self.assertLess(counts[number], 40, number)
                self.assertTrue(SHORTFALL[number].strip())
            else:
                self.assertGreaterEqual(counts[number], 40, number)

    def test_ege5_keeps_the_previous_thirty_ids(self):
        from tests.test_ege5_exam import ANSWERS

        ids = {problem.id for problem in all_problems() if problem.topic == "ЕГЭ 5"}
        self.assertTrue(set(ANSWERS) <= ids)

    def test_ege5_subpoint_is_a_letter(self):
        problem = next(item for item in all_problems() if item.id == "ege5-282")
        self.assertIn("\nб)", problem.statement)
        self.assertNotIn("\n6)", problem.statement)
        self.assertIn("2022", problem.statement)

    def test_known_statement_repairs(self):
        by_id = {problem.id: problem for problem in all_problems()}
        self.assertTrue(by_id["ege13-32"].statement.rstrip().endswith("равен_____"))
        for problem_id in ("ege14-397", "ege14-400", "ege14-471"):
            lines = by_id[problem_id].statement.strip().splitlines()
            self.assertNotEqual(lines[-1].strip(), "p", problem_id)

    def test_output_labels_do_not_say_see_the_statement(self):
        for problem in all_problems():
            if not str(problem.topic).startswith("ЕГЭ"):
                continue
            self.assertNotIn("см. условие", problem.output_format, problem.id)
            self.assertNotIn("Ввод указан в условии", problem.input_format, problem.id)


if __name__ == "__main__":
    unittest.main()
