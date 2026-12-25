"""Checks shared by the tutor and asynchronous reviews, including saved replies."""
from __future__ import annotations

import re

from checker.models import Problem
from checker.solutions import solution_source

# A single number may be a useful loop bound. Only reject a private output
# shown on its own or explicitly presented as the answer.
_ANSWER = re.compile(
    r"\b(?:(?:ответ|результат|вывод|answer|output)\b(?:\s+(?:будет|равен|is)\b)?"
    r"|(?:выведи|выведите|напечатай|напечатайте|получится|ожидалось)\b|print\s*\()\s*(?:[:=—–]|-(?=\s))?\s*",
    re.IGNORECASE,
)
_STYLE = str.maketrans("", "", "`*\"'«»“”")


def _normal(text: str) -> str:
    return " ".join(text.translate(_STYLE).split()).casefold()


def _has_private_output(text: str, problem: Problem) -> bool:
    private = {_normal(t.stdout) for t in problem.tests if t.hidden}
    if not private:
        return False
    private.difference_update(_normal(t.stdout) for t in problem.tests if not t.hidden)
    private.difference_update(_normal(t.stdout) for t in problem.examples)
    private.discard("")
    if not private:
        return False
    flat = _normal(text)
    if flat.rstrip(".!") in private or any(_normal(line).rstrip(".!") in private for line in text.splitlines()):
        return True
    for match in _ANSWER.finditer(flat):
        value = flat[match.end():]
        if match.group().startswith("print"):
            value = re.sub(r",\s*", " ", value.partition(")")[0]).strip()
        for output in private:
            if value.startswith(output) and (len(value) == len(output) or value[len(output)] in " .!?,:;)"):
                # Don't mistake the first digit of a decimal for an integer answer.
                if re.match(r"[.,]\d", value[len(output):]):
                    continue
                return True
    return False


def exposes_answer(text: str, problem: Problem) -> bool:
    source = solution_source(problem.id)
    if source:
        compact = "".join(source.split())
        if compact and compact in "".join(text.split()):
            return True
        lines = [line.strip() for line in source.splitlines() if line.strip() and not line.lstrip().startswith("#")]
        hits = sum(1 for line in lines if len(line) >= 8 and line in text)
        if lines and hits >= (len(lines) if len(lines) <= 3 else max(3, len(lines) // 2)):
            return True
    return _has_private_output(text, problem)


def safe_hint(problem: Problem) -> str:
    if problem.guide and not exposes_answer(problem.guide.start, problem):
        return problem.guide.start
    return "Разбери небольшой пример вручную. Сравни промежуточные значения с программой и найди первый шаг, где они расходятся."
