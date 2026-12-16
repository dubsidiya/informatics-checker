"""Insert line breaks into long statements without changing the words.

A break is allowed only after a sentence or question, or before a step,
subpoint, example, or table row. A line that cannot be broken cleanly stays
long: the wrapper does not split a phrase on a preposition, a conjunction, or
a dash, and it does not leave a short fragment alone on the next line.
"""

from __future__ import annotations

import re

LIMIT = 180
MIN_TAIL = 32

_FUNCTION_WORDS = frozenset(
    """
    в во на и а но или с со к ко о об обо от до по из за не ни что как то
    для при без над под про же ли бы у да либо
    """.split()
)
_SUBPOINT = re.compile(
    r"(?:[абвгдеАБВГДЕ]\))|(?:\d{1,2}\))|(?:Пример\b)|(?:Например\b)|(?:Задани[ея]\b)"
)


def _words(text: str) -> list[str]:
    return re.findall(r"\S+", text)


def _previous_word(left: str) -> str:
    parts = left.split()
    if not parts:
        return ""
    return parts[-1].strip("«»\"'()[]").lower().rstrip(".,;:!?")


def _sentence_boundary(line: str, index: int) -> bool:
    """index points at a space that follows . ? or ! and is not an abbreviation."""
    if index <= 0 or index >= len(line) or line[index] != " ":
        return False
    if line[index - 1] not in ".!?":
        return False
    token = line[:index].split()[-1]
    if re.fullmatch(r"[А-Яа-яA-Za-z]\.", token):
        return False
    if re.fullmatch(r"[Тт]\.[екдпЕКПД]\.", token):
        return False
    return True


def _subpoint_boundary(line: str, index: int) -> bool:
    if line[index] != " ":
        return False
    return _SUBPOINT.match(line[index + 1 :]) is not None


def _table_boundary(line: str, index: int) -> bool:
    """A markdown row break: the space before a pipe that starts another cell row."""
    return line[index] == " " and line[index + 1 : index + 3] == "| "


def _tail_is_whole(right: str) -> bool:
    if len(right) >= MIN_TAIL:
        return True
    return _SUBPOINT.match(right) is not None


def _clean_points(line: str) -> list[int]:
    points: list[int] = []
    for index, char in enumerate(line):
        if char != " " or index + 1 >= len(line):
            continue
        right = line[index + 1 :]
        if right[0] in "–—-":
            continue
        if not (_sentence_boundary(line, index) or _subpoint_boundary(line, index) or _table_boundary(line, index)):
            continue
        left_word = _previous_word(line[:index])
        if left_word in _FUNCTION_WORDS:
            continue
        if not _tail_is_whole(right):
            continue
        points.append(index)
    return points


def _split_line(line: str) -> str:
    if len(line) <= LIMIT or " " not in line:
        return line
    points = _clean_points(line)
    start = 0
    chunks: list[str] = []
    while len(line) - start > LIMIT:
        candidates = [pos for pos in points if start + 40 <= pos <= start + LIMIT]
        if not candidates:
            chunks.append(line[start:])
            start = len(line)
            break
        pos = max(candidates)
        chunks.append(line[start:pos])
        start = pos + 1
    if start < len(line):
        chunks.append(line[start:])
    return "\n".join(chunk for chunk in chunks if chunk != "")


def join_split_phrases(text: str) -> str:
    """Pull a continuation back onto a line that ended on a function word.

    The bank and the earlier wrapper both sometimes left «на» / «в» / «и»
    at the end of a line. Joining that space does not change the words.
    """
    lines = text.splitlines()
    if len(lines) < 2:
        return text
    merged: list[str] = [lines[0]]
    for line in lines[1:]:
        previous = merged[-1]
        if previous and line and _previous_word(previous) in _FUNCTION_WORDS and _SUBPOINT.match(line) is None:
            merged[-1] = f"{previous} {line}"
        else:
            merged.append(line)
    return "\n".join(merged)


def break_long_lines(text: str, limit: int = LIMIT) -> str:
    """Return the same words, with long lines broken only at clean boundaries."""
    del limit
    if not text:
        return text
    text = join_split_phrases(text)
    if max((len(line) for line in text.splitlines()), default=0) <= LIMIT:
        return text
    wrapped = "\n".join(_split_line(line) for line in text.splitlines())
    if _words(wrapped) != _words(text):
        return text
    return wrapped


def awkward_new_breaks(original: str, wrapped: str) -> list[str]:
    """Breaks introduced inside one original line that split a phrase or left a fragment."""
    if _words(original) != _words(wrapped):
        return ["words-changed"]
    source_lines = original.splitlines()
    lines = wrapped.splitlines()
    found: list[str] = []
    for index in range(1, len(lines)):
        previous, current = lines[index - 1], lines[index]
        if not previous or not current:
            continue
        joined = f"{previous} {current}"
        if not any(joined in source for source in source_lines):
            continue
        if _previous_word(previous) in _FUNCTION_WORDS:
            found.append(f"function:{_previous_word(previous)}|{current[:40]}")
        if current[0] in "–—-":
            found.append(f"dash:{current[:40]}")
        if len(current) < MIN_TAIL and _SUBPOINT.match(current) is None:
            found.append(f"orphan:{current}")
    return found
