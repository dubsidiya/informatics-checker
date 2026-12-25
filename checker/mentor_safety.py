"""Checks shared by the tutor and asynchronous reviews, including saved replies."""
from __future__ import annotations

import re
from functools import lru_cache

from checker.models import Problem
from checker.solutions import solution_source

# A single number may be a useful loop bound. Only reject a private output
# shown on its own or explicitly presented as the answer.
_ANSWER = re.compile(
    r"\b(?:(?:ответ(?:е|ы)?|результат|вывод|answer|output)\b"
    r"(?:\s+(?:будет|равен|должен быть|запиши(?:те)?|укажи(?:те)?|is)\b)?"
    r"|(?:выведи|выведите|напечатай(?:те)?|получится|получилось|в итоге получим|ожидалось)\b"
    r"|(?P<call>print\s*\())\s*(?:[:=—–]|-(?=\s))?\s*|(?P<alone>^)",
    re.MULTILINE,
)
_LINE_END = re.compile(r"[\])} .!]*(?:\n|$)")
_CALL_END = re.compile(r"[\]} ]*(?:\)|, *(?:sep|end) *=)")
_WORD_END = re.compile(r"$|[.,](?!\d)|[!?:;)\]}\n]| (?![+*/%×]|- )")
_STYLE = str.maketrans("", "", "`*\"'«»“”")


def _normal(text: str) -> str:
    return " ".join(text.translate(_STYLE).split()).casefold()


@lru_cache(maxsize=512)
def _literal(output: str) -> re.Pattern:
    # Match the entire expected tuple or table. A single cell is often
    # just a bound or a counter that belongs in a useful explanation.
    def field(token: str) -> str:
        if re.fullmatch(r"-?\d{4,}", token):
            return re.sub(r"(?<=\d)(?=(?:\d{3})+$)", "[ _]?", token)
        return re.escape(token)

    separator = r"(?: +и +|[ ,;|\n]+)"
    if len(output) == 4 and set(output) == set("wxyz"):
        # A truth table's column order can be written as "x, y, z, w".
        value = r"[ ,;|]*".join(output)
    else:
        value = separator.join(map(field, output.split()))
    return re.compile(r"[\[({ ]*" + value)


def _has_private_output(text: str, problem: Problem) -> bool:
    private = {_normal(t.stdout) for t in problem.tests if t.hidden}
    if not private:
        return False
    private.difference_update(_normal(t.stdout) for t in problem.tests if not t.hidden)
    private.difference_update(_normal(t.stdout) for t in problem.examples)
    private.discard("")
    if not private:
        return False
    # Keep line boundaries for standalone replies and Markdown quotations.
    # Normalisation is confined to this comparison, never the displayed text.
    text = text.replace("−", "-").replace(r"\boxed", "").replace(r"\(", "(").replace(r"\)", ")").replace("$", "")
    text = re.sub(r"(?<=\d) \* ", " × ", text)
    lines = (_normal(line).lstrip("> ") for line in text.splitlines())
    flat = "\n".join(line for line in lines if line)
    literals = [_literal(value) for value in private]
    for marker in _ANSWER.finditer(flat):
        end = _CALL_END if marker["call"] else _WORD_END
        if marker["alone"] is not None:
            end = _LINE_END
        for pattern in literals:
            found = pattern.match(flat, marker.end())
            if found and end.match(flat, found.end()):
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
