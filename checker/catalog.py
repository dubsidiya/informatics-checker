from __future__ import annotations

import re
from collections import Counter

from checker.models import Problem
from checker.problems import all_problems, canonical_id, exam_bank


class CatalogError(RuntimeError):
    pass


def _norm(text: str) -> str:
    return " ".join((text or "").split())


def validate_problem(problem: Problem) -> list[str]:
    errors: list[str] = []
    if not problem.tests:
        errors.append(f"{problem.id}: нет тестов")
        return errors
    hidden = [case for case in problem.tests if case.hidden]
    examples = {(_norm(item.stdin), _norm(item.stdout)) for item in problem.examples}
    if len(problem.tests) == 1 and problem.tests[0].hidden:
        oracle = (_norm(problem.tests[0].stdin), _norm(problem.tests[0].stdout))
        if oracle in examples and oracle[1]:
            errors.append(f"{problem.id}: единственный скрытый oracle совпадает с публичным примером")
    for item in problem.examples:
        for case in hidden:
            if _norm(item.stdout) and _norm(item.stdout) == _norm(case.stdout) and _norm(item.stdin) == _norm(case.stdin):
                if len(problem.tests) == 1:
                    errors.append(f"{problem.id}: пример повторяет единственный скрытый тест")
    return errors


def validate_catalog(problems: list[Problem] | None = None) -> list[str]:
    items = problems if problems is not None else all_problems()
    errors: list[str] = []
    for problem in items:
        errors.extend(validate_problem(problem))
    return errors


def validate_exam_bank() -> list[str]:
    """The eight tasks for a new exam must come from the published set."""
    errors = []
    by_id = {p.id: p for p in all_problems()}
    counts = Counter()
    for pid, number in exam_bank().items():
        problem = by_id.get(pid)
        topic = "ЕГЭ 19–21" if 19 <= number <= 21 else f"ЕГЭ {number}"
        if not problem or problem.topic != topic or not 1 <= number <= 27:
            errors.append(f"{pid}: проверь номер и тему {number}")
            continue
        if canonical_id(pid) != pid:
            errors.append(f"{pid}: дубликат {canonical_id(pid)}")
        if not problem.guide or len(problem.mistake_hints) < 2:
            errors.append(f"{pid}: нужны шаги решения, разбор ошибки и самопроверка")
        elif not all(item.get("detail", "").strip() for item in problem.mistake_hints[:2]):
            errors.append(f"{pid}: пустое пояснение к задаче")
        if any(case.stdin.strip() for case in problem.tests):
            errors.append(f"{pid}: вариант ЕГЭ не должен требовать ввода с клавиатуры")
        # A visible test exposes its expected output on the first attempt.
        # Only a separate sample already shown in the statement may be public.
        examples = {_norm(item.stdout) for item in problem.examples}
        if any(not case.hidden and (
            not case.file or case.file in problem.files or _norm(case.stdout) not in examples
        ) for case in problem.tests):
            errors.append(f"{pid}: открытый тест выдаёт ответ к заданию ЕГЭ")
        if re.search(r"[\ue000-\uf8ff\ufffd]|\(cid:\d+\)", problem.statement):
            errors.append(f"{pid}: повреждён символ в условии")
        if number in {5, 9, 14, 15, 16, 27} and re.search(r"^([a-z0-9]+ )*[a-z0-9]+$", problem.statement, re.M):
            errors.append(f"{pid}: проверь индексы и основания систем счисления")
        if number in {1, 3, 9, 10, 17, 18, 22, 24, 26, 27} and not problem.files:
            errors.append(f"{pid}: отсутствует приложение к заданию")
        if number in {2, 12} and "|---|" not in problem.statement:
            errors.append(f"{pid}: нет таблицы с сохранёнными ячейками")
        if number == 12 and "turing" not in problem.tags:
            errors.append(f"{pid}: требуется задание с машиной Тьюринга")
        if number in {19, 20, 21} and re.search(r"Задание\s+(19|20|21)\b", problem.statement):
            errors.append(f"{pid}: оставьте в карточке один игровой вопрос")
        if number == 27 and len(problem.files) != 1:
            errors.append(f"{pid}: для этой версии задачи требуется один файл координат")
        if number in {19, 20, 21, 27}:
            pattern = r"-?\d+ -?\d+" if number in {20, 27} else r"\d+"
            if any(not re.fullmatch(pattern, case.stdout.strip()) for case in problem.tests):
                errors.append(f"{pid}: проверьте число ответов, пробелы и переносы строк")
        counts[number] += 1
    for number in range(1, 28):
        if counts[number] < 8:
            errors.append(f"№{number}: для зачёта нужно не менее восьми разных задач")
    return errors


def main() -> None:
    errors = validate_catalog() + validate_exam_bank()
    if errors:
        raise SystemExit("\n".join(errors))
    print("catalog ok", len(all_problems()), "published EGE", len(exam_bank()))


if __name__ == "__main__":
    main()
