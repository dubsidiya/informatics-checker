# -*- coding: utf-8 -*-
"""Наводки для ЕГЭ 19. Короткий кусок строки и замена, без готовой программы."""

import json

_GUIDE_CORE = """
Короткие правила этого номера.
dead_end запрещён, если в коде есть def game или разбор ходов. Это одна правка, не тупик.
return 1 сразу под if 0 in moves — победа в один ход. Не меняй её на return 0.
return 1 меняй на return 0 только на строке сразу под концом партии, где выигрывает сделавший ход.
Формулу -max(...) не заменяй на -min и не используй её как место правки хода.
max меняй на min только в print, и только если в условии сказано «минимальное». Если сказано «максимальное», в print оставляй max.
any и all не меняй местами, если квантор уже совпадает с фразой: неудачный ход — any, при любом ответе — all.
Ход «прибавь 2»: на строке с game чужое + 1 меняй на + 2. Строку с -max не трогай.
Ход меняет одну кучу, не обе сразу.
Если ветка min(moves) < 0 заканчивается на 0) без + 1, look — 0), instead — 0) + 1. Терминальный return 0 не трогай.
Если ниже названы look и instead, скопируй их буквально. Другие строки не меняй.
"""

# @@GUIDE_EXTRA@@
_GUIDE_EXTRA: list[str] = ['Если ветка min(moves) < 0 кончается на 0) без + 1, look — 0), instead — 0) + 1. Терминальный return 0 не трогай.', 'Если строка if a >= 1: moves.append, look — = 1, instead —  1. Другие = 1 не трогай.']
# @@END GUIDE_EXTRA@@

# @@RULES@@
RULES: list[tuple[str, str, str, str]] = [('    if min(moves) < 0:\n        return -max(x for x in moves if x < 0)\n    return -max(moves)', '0)', '0) + 1', ''), ('    if a >= 1: moves.append(game(ceil(a / 2), b))', '= 1', ' 1', ''), ('    if min(moves) < 0:\n        return -max(x for x in moves if x < 0)\n    return -max(moves)', '< 0)', '< 0) + 1', 'if s >= 1000:')]
# @@END RULES@@

def _guide_text() -> str:
    extra = "\n".join(line for line in _GUIDE_EXTRA if line.strip())
    if not extra:
        return _GUIDE_CORE
    return _GUIDE_CORE.rstrip() + "\n" + extra + "\n"


GUIDE = _guide_text()


def _diff_region(ref: str, source: str) -> tuple[int, str, str] | None:
    if not ref or ref == source:
        return None
    limit = min(len(ref), len(source))
    start = 0
    while start < limit and ref[start] == source[start]:
        start += 1
    suffix = 0
    while (
        suffix < len(ref) - start
        and suffix < len(source) - start
        and ref[-1 - suffix] == source[-1 - suffix]
    ):
        suffix += 1
    old = ref[start : len(ref) - suffix if suffix else len(ref)]
    new = source[start : len(source) - suffix if suffix else len(source)]
    if old == new:
        return None
    return start, old, new


def _line_bounds(source: str, start: int, end: int) -> tuple[int, int]:
    line_start = source.rfind("\n", 0, start) + 1
    if end < len(source) and source[end] == "\n":
        return line_start, end
    line_end = source.find("\n", end)
    if line_end < 0:
        line_end = len(source)
    return line_start, line_end


def _word(char: str) -> bool:
    return char.isalnum() or char == "_"


def _snap_token(source: str, left: int, right: int, line_start: int, line_end: int) -> tuple[int, int]:
    """Do not cut an identifier or a number in half."""
    while left > line_start and _word(source[left - 1]) and (left == right or _word(source[left])):
        left -= 1
    while right < line_end and right > line_start and _word(source[right - 1]) and _word(source[right]):
        right += 1
    return left, right


def _grow_token(source: str, left: int, right: int, line_start: int, line_end: int, side: str) -> tuple[int, int]:
    if side == "right":
        pos = right
        while pos < line_end and source[pos] == " ":
            pos += 1
        if pos >= line_end:
            return left, right
        end = pos + 1
        if _word(source[pos]):
            while end < line_end and _word(source[end]):
                end += 1
        else:
            while end < line_end and not _word(source[end]) and source[end] != " ":
                end += 1
        return left, end
    pos = left
    while pos > line_start and source[pos - 1] == " ":
        pos -= 1
    if pos <= line_start:
        return left, right
    begin = pos - 1
    if _word(source[begin]):
        while begin > line_start and _word(source[begin - 1]):
            begin -= 1
    else:
        while begin > line_start and not _word(source[begin - 1]) and source[begin - 1] != " ":
            begin -= 1
    return begin, right


def _window(ref: str, source: str, start: int, old: str, new: str) -> tuple[str, str] | None:
    """Token-aligned window. look is the student's text, instead restores the reference."""
    region_end = start + len(new)
    line_start, line_end = _line_bounds(source, start, region_end)
    left, right = _snap_token(source, start, region_end, line_start, line_end)
    if left == right:
        left, right = _grow_token(source, left, right, line_start, line_end, "left")
        left, right = _grow_token(source, left, right, line_start, line_end, "right")
        left, right = _snap_token(source, left, right, line_start, line_end)
    best: tuple[str, str] | None = None
    for step in range(40):
        look = source[left:right]
        ref_right = start + len(old) + (right - region_end)
        instead = ref[left:ref_right]
        aligned = (
            look.strip()
            and instead.strip()
            and look != instead
            and "\n" not in look
            and "\n" not in instead
            and len(look) <= 110
            and len(instead) <= 110
        )
        if aligned and source.count(look) == 1:
            return look, instead
        if aligned:
            best = (look, instead)
        if left <= line_start and right >= line_end:
            break
        if step % 2 == 0 and right < line_end:
            left, right = _grow_token(source, left, right, line_start, line_end, "right")
        elif left > line_start:
            left, right = _grow_token(source, left, right, line_start, line_end, "left")
        elif right < line_end:
            left, right = _grow_token(source, left, right, line_start, line_end, "right")
        else:
            break
    return best


def _banned_growth(look: str, instead: str) -> bool:
    if ("for " in instead or "while " in instead) and ("for " not in look and "while " not in look):
        return True
    if "import " in instead.lower() and "import " not in look.lower():
        return True
    if "lambda " in instead and "lambda " not in look:
        return True
    if "def " in instead and "def " not in look:
        return True
    return False


def _diff_note(problem, source: str) -> str:
    try:
        from checker.solutions import solution_source
    except Exception:
        return ""
    ref = solution_source(getattr(problem, "id", "")) or ""
    found = _diff_region(ref, source)
    if found is None:
        return ""
    start, old, new = found
    window = _window(ref, source, start, old, new)
    if window is None:
        return ""
    look, instead = window
    if look not in source or _banned_growth(look, instead):
        return ""
    try:
        from checker.mentor import _unknown_names
    except Exception:
        _unknown_names = None
    if _unknown_names is not None and _unknown_names(instead, source):
        return ""
    line_no = source[:start].count("\n") + 1
    payload = json.dumps(
        {"path": "fixable", "line": line_no, "look": look, "instead": instead},
        ensure_ascii=False,
    )
    return (
        f"Строка {line_no}. Если в коде написано {look}, look — {look}, instead — {instead}. "
        "Это единственная правка. Другие строки не меняй. dead_end не пиши. "
        f"Ответ только так: {payload}"
    )


def notes(problem, source: str) -> str:
    """Одна фраза, только если в этом коде виден конкретный промах."""
    hits: list[str] = []
    ordered = sorted(RULES, key=lambda item: len(item[0]), reverse=True)
    for needle, look, instead, dont in ordered:
        if not needle or needle not in source or not look or look not in source:
            continue
        phrase = f"Если в коде написано {look}, look — {look}, instead — {instead}."
        if dont:
            phrase += f" Не трогай {dont}."
        phrase += " Это единственная правка. Другие строки не меняй."
        at = source.find(needle)
        spot = source.find(look, at if at >= 0 else 0)
        line_no = source[: max(spot, 0)].count("\n") + 1
        phrase += " Ответ только так: " + json.dumps(
            {"path": "fixable", "line": line_no, "look": look, "instead": instead},
            ensure_ascii=False,
        )
        hits.append(phrase)
        break
    diff = _diff_note(problem, source)
    if diff and diff not in hits:
        hits.append(diff)
    return "\n".join(hits[:2])
