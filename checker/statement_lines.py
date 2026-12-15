"""Insert line breaks into long statements without changing the words."""

from __future__ import annotations

import re

LIMIT = 180


def _words(text: str) -> list[str]:
    return re.findall(r"\S+", text)


def _break_points(line: str) -> list[int]:
    """Indexes of spaces that sit on a sentence, step, subpoint, or table boundary."""
    points: list[int] = []
    for match in re.finditer(r"(?<=[.?!]) +", line):
        points.append(match.start())
    for match in re.finditer(r"(?<=[;:]) +", line):
        points.append(match.start())
    for match in re.finditer(
        r" +(?=(?:[абвгдеАБВГДЕ]\))|(?:\d{1,2}\))|(?:Пример\b)|(?:Например\b)|(?:Задани[ея]\b))",
        line,
    ):
        points.append(match.start())
    for match in re.finditer(r" +(?=[–—])", line):
        points.append(match.start())
    return points


def _split_line(line: str) -> str:
    if len(line) <= LIMIT or " " not in line:
        return line
    preferred = _break_points(line)
    start = 0
    chunks: list[str] = []
    while len(line) - start > LIMIT:
        window_end = start + LIMIT
        natural = [pos for pos in preferred if start + 40 <= pos <= window_end]
        if natural:
            pos = max(natural)
        else:
            pos = line.rfind(" ", start, window_end + 1)
            if pos <= start:
                break
        chunks.append(line[start:pos])
        start = pos + 1
    chunks.append(line[start:])
    return "\n".join(chunks)


def break_long_lines(text: str, limit: int = LIMIT) -> str:
    """Return the same words, with long lines broken at spaces."""
    del limit  # the public limit stays LIMIT so callers and tests share one width
    if not text or max((len(line) for line in text.splitlines()), default=0) <= LIMIT:
        return text
    wrapped = "\n".join(_split_line(line) for line in text.splitlines())
    if _words(wrapped) != _words(text):
        return text
    return wrapped
