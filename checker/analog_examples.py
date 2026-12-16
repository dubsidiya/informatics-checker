"""Small worked samples for topics whose statement has no separate example.

Each sample uses different numbers from the task and is computed here. It is
not the stored answer. Topics outside this set are left to the statement.
"""

from __future__ import annotations

import ast
import math
import re
from itertools import permutations, product

from checker.models import Problem

_NOTE = "Маленький пример того же приёма, с другими числами. Это не ответ задачи."
_TOPICS = {1, 2, 4, 6, 7, 10, 11, 12, 14, 15, 16, 23}
_CACHE: dict[str, dict[str, str] | None] = {}


def analogous_example(problem: Problem) -> dict[str, str] | None:
    number = _topic_number(problem)
    if number not in _TOPICS:
        return None
    if problem.id in _CACHE:
        return _CACHE[problem.id]
    builder = _BUILDERS.get(number)
    row = builder(problem) if builder else None
    if row and _hits_answer(problem, row["stdout"]):
        row = None
    _CACHE[problem.id] = row
    return row


def _topic_number(problem: Problem) -> int | None:
    match = re.fullmatch(r"ege(\d+)-.+", problem.id)
    if not match:
        return None
    return int(match.group(1))


def _flat(problem: Problem) -> str:
    return re.sub(r"\s+", " ", problem.statement or "")


def _hits_answer(problem: Problem, stdout: str) -> bool:
    out = " ".join(str(stdout).split())
    if not out:
        return True
    for case in problem.tests:
        if " ".join(case.stdout.split()) == out:
            return True
    return False


def _row(stdin: str, stdout: str) -> dict[str, str]:
    return {"stdin": stdin.strip(), "stdout": str(stdout).strip(), "note": _NOTE}


def _salt(problem: Problem, mod: int) -> int:
    total = 0
    for char in problem.id:
        total = (total * 33 + ord(char)) % 997
    return total % mod


def _ege1(problem: Problem) -> dict[str, str] | None:
    text = _flat(problem).lower()
    if any(word in text for word in ("расписан", "автобус", "рейс", "отправлен")):
        return _timetable(problem)
    if "кратчайш" in text:
        return _roads(problem)
    return None


def _roads(problem: Problem) -> dict[str, str]:
    hop = 3 + _salt(problem, 3)
    graph = {
        "A": {"B": hop, "C": 2},
        "B": {"D": 6},
        "C": {"B": 1, "D": 9},
        "D": {},
    }
    best = {"A": 0}
    heap = ["A"]
    while heap:
        node = min(heap, key=lambda item: best[item])
        heap.remove(node)
        for nxt, weight in graph[node].items():
            alt = best[node] + weight
            if alt < best.get(nxt, 10**9):
                best[nxt] = alt
                heap.append(nxt)
    lines = [
        f"A B {hop}",
        "A C 2",
        "C B 1",
        "B D 6",
        "C D 9",
    ]
    return _row("\n".join(lines), best["D"])


def _timetable(problem: Problem) -> dict[str, str]:
    shift = 10 * _salt(problem, 3)
    first = 9 * 60 + 10 + shift
    second = first + 40
    arrive = second + 30

    def clock(minutes: int) -> str:
        return f"{minutes // 60:02d}:{minutes % 60:02d}"

    text = "\n".join(
        [
            f"ЛЕС {clock(first)} ПОЛЕ {clock(first + 30)}",
            f"ПОЛЕ {clock(second)} РЕКА {clock(arrive)}",
            "Путешественник в ЛЕС в 09:00.",
        ]
    )
    return _row(text, clock(arrive))


def _implies(left: int, right: int) -> int:
    return int((not left) or right)


def _ege2(problem: Problem) -> dict[str, str] | None:
    text = _flat(problem).lower()
    if "сколькими способами" in text or "сколько способов" in text:
        return None
    if "столбц" not in text and "переменн" not in text:
        return None
    formulas = (
        ("(x → y) ∨ z", lambda env: _implies(env["x"], env["y"]) or env["z"]),
        ("(x → y) ∧ ¬z", lambda env: _implies(env["x"], env["y"]) and not env["z"]),
        ("x ∧ ¬y", lambda env: env["x"] and not env["y"]),
    )
    for title, func in formulas:
        names = tuple(sorted({name for name in ("x", "y", "z") if name in title}))
        order = _column_order(names, func)
        if order and not _hits_answer(problem, order):
            table = _truth_lines(names, func)
            return _row(f"F = {title}\n" + "\n".join(table), order)
    return None


def _column_order(names: tuple[str, ...], func) -> str:
    """Return the only column order that makes F true for the full table."""
    rows = []
    for bits in product((0, 1), repeat=len(names)):
        env = dict(zip(names, bits))
        rows.append((bits, int(bool(func(env)))))
    found: list[str] = []
    for order in permutations(names):
        good = True
        for values, expected in rows:
            env = {order[index]: values[index] for index in range(len(order))}
            if int(bool(func(env))) != expected:
                good = False
                break
        if good:
            found.append("".join(order))
    if len(found) != 1:
        return ""
    return found[0]


def _truth_lines(names: tuple[str, ...], func) -> list[str]:
    lines = [" ".join((*names, "F"))]
    for bits in product((0, 1), repeat=len(names)):
        env = dict(zip(names, bits))
        lines.append(" ".join(str(bit) for bit in (*bits, int(bool(func(env))))))
    return lines


# Unique Fano triples checked by brute force: one split of the encoded word.
_FANO_WORDS = (
    ("000110", "010010", "22"),
    ("000111", "010011", "23"),
)


def _ege4(problem: Problem) -> dict[str, str] | None:
    """A smaller Fano word, only when the task itself asks for a code."""
    text = _flat(problem)
    lowered = text.lower()
    if "фано" not in lowered and "началом другого" not in lowered and "не является началом" not in lowered:
        return None
    asks_code = any(
        phrase in lowered
        for phrase in ("какой код", "закодир", "соответствует слову", "кодовую последовательность")
    )
    if not asks_code:
        return None
    # A partly filled code table is a different task from recovering a code
    # from one encoded word. Do not show the word sample for that table.
    if "|" in text or re.search(r"[А-ЯA-Z]\s*[–—-]\s*[01]{2,}", text):
        return None
    octal = "восьмерич" in lowered
    for encoded, binary, octal_code in _FANO_WORDS:
        stdout = octal_code if octal else binary
        if _hits_answer(problem, stdout):
            continue
        system = " Запиши код в восьмеричной системе." if octal else ""
        return _row(
            f"Буквы А, Б, В. Код Фано, каждое слово от 2 до 3 знаков. "
            f"Слову АБВ соответствует {encoded}. Какой код у слова БАВ?{system}",
            stdout,
        )
    return None


def _ege6(problem: Problem) -> dict[str, str] | None:
    text = _flat(problem).lower()
    if "черепах" not in text or "точек" not in text:
        return None
    for side in (4, 5, 6):
        inside = (side - 1) ** 2
        if not _hits_answer(problem, inside):
            program = f"Повтори 4 раз\n  Вперёд {side}\n  Направо 90"
            return _row(program, inside)
    return None


def _image_kb(width: int, height: int, colors: int) -> int:
    bits = math.ceil(math.log2(colors))
    return width * height * bits // 8 // 1024


def _ege7(problem: Problem) -> dict[str, str] | None:
    text = _flat(problem)
    lowered = text.lower()
    if any(word in lowered for word in ("звук", "вокал", "частот", "канал", "квант")):
        return None
    direct = re.search(r"\d+\s+на\s+\d+\s+пиксел", lowered) or re.search(
        r"\d+\s*[×xх]\s*\d+\s*пиксел", lowered
    )
    if not direct:
        return None
    if "сколько" not in lowered or "цвет" not in lowered:
        return None
    if not any(unit in lowered for unit in ("кбайт", "мбайт", "байт")):
        return None
    if any(word in lowered for word in ("процент", "сжат", "карт", "гбайт", "кадр", "максимальн")):
        return None
    own = re.search(r"(\d+)\s+на\s+(\d+)\s+пиксел", lowered)
    colors = re.search(r"(\d+)\s+цвет", text)
    own_width = int(own.group(1)) if own else None
    own_height = int(own.group(2)) if own else None
    own_colors = int(colors.group(1)) if colors else None
    candidates = (
        (32, 64, 16),
        (64, 32, 8),
        (128, 32, 4),
        (64, 64, 4),
        (256, 16, 2),
    )
    for width, height, palette in candidates:
        if (width, height, palette) == (own_width, own_height, own_colors):
            continue
        answer = _image_kb(width, height, palette)
        if answer <= 0 or _hits_answer(problem, answer):
            continue
        return _row(
            f"{width} на {height} пикселей, {palette} цветов",
            answer,
        )
    return None


def _word_count(text: str, word: str) -> int:
    pattern = r"(?<![А-Яа-яЁёA-Za-z])" + re.escape(word) + r"(?![А-Яа-яЁёA-Za-z])"
    return len(re.findall(pattern, text, flags=re.IGNORECASE))


def _ege10(problem: Problem) -> dict[str, str] | None:
    text = _flat(problem).lower()
    if "сколько раз" not in text:
        return None
    if "слово" not in text and "«" not in text:
        return None
    samples = (
        ("Портрет висел. Этот портрет старый, а портреты не считаются.", "портрет"),
        ("Татьяна молчала. Татьяна вышла, а Татьяне слово не подходит.", "Татьяна"),
        ("Море шумит. У моря нет второго моря.", "море"),
    )
    for text, word in samples:
        count = _word_count(text, word)
        if count and not _hits_answer(problem, count):
            return _row(f"слово {word}\n{text}", count)
    return None


def _ru_noun(count: int, one: str, few: str, many: str) -> str:
    rest = abs(count) % 100
    if 11 <= rest <= 14:
        return many
    last = rest % 10
    if last == 1:
        return one
    if 2 <= last <= 4:
        return few
    return many


def _record_bytes(length: int, alphabet: int, copies: int) -> int:
    bits = math.ceil(math.log2(alphabet))
    per = math.ceil(length * bits / 8)
    return copies * per


def _ege11(problem: Problem) -> dict[str, str] | None:
    text = _flat(problem)
    lowered = text.lower()
    if "два поля" in lowered or "пользовател" in lowered:
        return None
    if _ege11_forward(lowered):
        return _ege11_forward_row(problem, lowered)
    return _ege11_alphabet(problem, lowered)


def _ege11_forward(lowered: str) -> bool:
    has_length = re.search(r"состоит из\s+\d+\s+символ", lowered) is not None
    return has_length and "алфавите" in lowered and "байт" in lowered


def _ege11_forward_row(problem: Problem, lowered: str) -> dict[str, str] | None:
    length = re.search(r"из\s+(\d+)\s+символ", lowered)
    alphabet = re.search(r"алфавите\s+(\d+)\s+символ", lowered)
    own = (
        int(length.group(1)) if length else None,
        int(alphabet.group(1)) if alphabet else None,
    )
    for item in ((4, 10, 3), (3, 9, 2), (5, 6, 4), (4, 17, 2)):
        if item[:2] == own:
            continue
        answer = _record_bytes(*item)
        if answer <= 0 or _hits_answer(problem, answer):
            continue
        noun = _ru_noun(item[0], "символ", "символа", "символов")
        return _row(
            f"{item[0]} {noun}, алфавит {item[1]}, записей {item[2]}",
            answer,
        )
    return None


def _min_alphabet(length: int, copies: int, limit: int) -> int | None:
    """Smallest alphabet whose minimal encoding needs more than ``limit`` bytes."""
    for alphabet in range(2, 4096):
        bits = math.ceil(math.log2(alphabet))
        per = math.ceil(length * bits / 8)
        if copies * per > limit:
            return alphabet
    return None


def _ege11_alphabet(problem: Problem, lowered: str) -> dict[str, str] | None:
    """Inverse of the record formula: smallest alphabet that exceeds a byte budget."""
    if "сколько байт" in lowered or "сколько кбайт" in lowered:
        return None
    if "не больше" in lowered or "не более" in lowered or "не превышает" in lowered:
        return None
    if "больше" not in lowered:
        return None
    if "мощность" not in lowered and not ("алфавит" in lowered and "наименьш" in lowered):
        return None
    answer = _min_alphabet(4, 3, 6)
    if not answer or _hits_answer(problem, answer):
        answer = _min_alphabet(5, 2, 4)
    if not answer or _hits_answer(problem, answer):
        return None
    if answer == _min_alphabet(4, 3, 6):
        stdin = "4 символа, 3 записи, на хранение отведено больше 6 байт. Наименьшая мощность алфавита?"
    else:
        stdin = "5 символов, 2 записи, на хранение отведено больше 4 байт. Наименьшая мощность алфавита?"
    return _row(stdin, answer)


def _editor_sum(start: str) -> int:
    text = start
    guard = 0
    while ("11" in text or "22" in text) and guard < 20:
        if "11" in text:
            text = text.replace("11", "2", 1)
        else:
            text = text.replace("22", "1", 1)
        guard += 1
    return sum(int(char) for char in text if char.isdigit())


def _ege12(problem: Problem) -> dict[str, str] | None:
    text = _flat(problem).lower()
    if "заменить" not in text and "нашлось" not in text:
        return None
    for start in ("1112", "11112", "1122", "111112"):
        answer = _editor_sum(start)
        if answer and not _hits_answer(problem, answer):
            return _row(
                f"старт {start}; пока есть 11 заменить на 2, иначе 22 заменить на 1",
                answer,
            )
    return None


def _ending_bases(number: int, digit: int) -> str:
    bases = [base for base in range(digit + 1, 37) if number % base == digit]
    return ", ".join(str(base) for base in bases)


def _base_digits(number: int, base: int) -> list[int]:
    if number <= 0:
        return [0]
    digits: list[int] = []
    while number:
        digits.append(number % base)
        number //= base
    return digits


def _ege14(problem: Problem) -> dict[str, str] | None:
    text = _flat(problem)
    lowered = text.lower()
    if "оканчивается на" in lowered:
        own = re.search(r"числа\s+(\d+)\s+оканчивается на\s+(\d+)", lowered)
        pairs = ((13, 3), (17, 2), (23, 5), (31, 4))
        for number, digit in pairs:
            if own and (number, digit) == (int(own.group(1)), int(own.group(2))):
                continue
            answer = _ending_bases(number, digit)
            if answer and not _hits_answer(problem, answer):
                return _row(f"число {number} оканчивается на {digit}", answer)
        return None
    one_base = "основанием" in lowered and "основаниями" not in lowered
    if one_base and "сколько цифр" in lowered:
        for number, base, digit in ((42, 6, 0), (216, 6, 0), (64, 8, 0)):
            answer = str(sum(1 for item in _base_digits(number, base) if item == digit))
            if answer != "0" and not _hits_answer(problem, answer):
                return _row(
                    f"число {number} в основании {base}, сколько цифр {digit}",
                    answer,
                )
        return None
    if one_base and ("сумму цифр" in lowered or "сумма цифр" in lowered):
        for number, base in ((42, 6), (216, 6), (64, 8)):
            answer = str(sum(_base_digits(number, base)))
            if not _hits_answer(problem, answer):
                return _row(f"число {number} в основании {base}, сумма цифр", answer)
        return None
    return None


def _segment_length() -> int:
    best = 0
    for left in range(0, 12):
        for right in range(left, 12):
            holds = True
            for point in range(0, 12):
                inside_a = left <= point <= right
                inside_p = 3 <= point <= 6
                inside_q = 1 <= point <= 8
                if not ((not inside_a or inside_p) or inside_q):
                    holds = False
                    break
            if holds:
                best = max(best, right - left)
    return best


def _divisor_a(left: int, right: int) -> int:
    best = 0
    for candidate in range(1, 40):
        holds = True
        for value in range(1, left * right + 1):
            divides = value % candidate == 0
            formula = divides or (value % left != 0 and value % right != 0)
            if not formula:
                holds = False
                break
        if holds:
            best = candidate
    return best


def _mixed_smallest(left: int, right: int, coef_x: int, coef_a: int, limit: int) -> int | None:
    """Smallest natural A for (ДЕЛ(x, left) → ¬ДЕЛ(x, right)) ∨ (coef_x·x + coef_a·A ≥ limit)."""
    if min(left, right, coef_x, coef_a, limit) < 1:
        return None

    def holds(candidate: int, xmax: int) -> bool:
        for value in range(1, xmax + 1):
            implication = (value % left != 0) or (value % right != 0)
            inequality = coef_x * value + coef_a * candidate >= limit
            if not (implication or inequality):
                return False
        return True

    span = max(limit, left * right) * 2
    for candidate in range(1, limit + 2):
        if holds(candidate, span) and holds(candidate, span * 4):
            if candidate == 1 or not holds(candidate - 1, span):
                return candidate
    return None


def _ege15(problem: Problem) -> dict[str, str] | None:
    text = _flat(problem)
    lowered = text.lower()
    has_div = re.search(r"дел\s*\(", lowered) is not None
    has_segment = "отрезк" in lowered
    has_bits = "&" in text
    has_inequality = any(mark in text for mark in ("≥", ">=", "⩾"))
    if has_div and has_inequality and not has_segment and not has_bits:
        formulas = (
            (2, 6, 1, 1, 15),
            (2, 4, 1, 1, 12),
            (3, 6, 1, 1, 18),
        )
        for left, right, coef_x, coef_a, limit in formulas:
            answer = _mixed_smallest(left, right, coef_x, coef_a, limit)
            if not answer or _hits_answer(problem, answer):
                continue
            return _row(
                f"(ДЕЛ(x, {left}) → ¬ДЕЛ(x, {right})) ∨ (x + A ≥ {limit})",
                answer,
            )
        return None
    if has_div and not has_segment and not has_bits:
        for left, right in ((6, 10), (8, 12), (9, 15), (4, 6)):
            answer = _divisor_a(left, right)
            if answer and not _hits_answer(problem, answer):
                return _row(
                    f"¬ДЕЛ(x, A) → (¬ДЕЛ(x, {left}) ∧ ¬ДЕЛ(x, {right}))",
                    answer,
                )
        return None
    if not has_segment or has_div or has_bits:
        return None
    answer = _segment_length()
    if not answer or _hits_answer(problem, answer):
        return None
    return _row("P = [3; 6], Q = [1; 8], (A → P) ∨ Q", answer)


def _safe_int(expr: str, n_value: int, previous: int) -> int:
    text = expr.replace("·", "*").replace("–", "-").replace("−", "-").replace("×", "*")
    text = re.sub(r"F\s*\(\s*n\s*-\s*1\s*\)", str(previous), text, flags=re.IGNORECASE)
    text = re.sub(r"\bn\b", str(n_value), text)
    if not re.fullmatch(r"[0-9+\-*/()\s]+", text):
        raise ValueError(expr)
    tree = ast.parse(text, mode="eval")
    allowed = (
        ast.Expression,
        ast.BinOp,
        ast.UnaryOp,
        ast.Constant,
        ast.Add,
        ast.Sub,
        ast.Mult,
        ast.FloorDiv,
        ast.Div,
        ast.USub,
        ast.UAdd,
    )
    for node in ast.walk(tree):
        if not isinstance(node, allowed):
            raise ValueError(expr)
    value = eval(compile(tree, "<recurrence>", "eval"), {"__builtins__": {}}, {})
    return int(value)


def _small_recurrence(base: int, expr: str, target: int) -> int:
    value = base
    for current in range(2, target + 1):
        value = _safe_int(expr, current, value)
    return value


def _ege16(problem: Problem) -> dict[str, str] | None:
    text = _flat(problem)
    lowered = text.lower()
    if "g(n)" in lowered or any(word in lowered for word in ("сколько", "количеств", "последн", "цифр")):
        return None
    norm = (
        text.replace("·", "*")
        .replace("–", "-")
        .replace("−", "-")
        .replace("≥", ">=")
        .replace("≤", "<=")
    )
    if re.search(r"F\([^)]*\)\s*/", norm):
        return None
    simple = _ege16_simple(problem, text)
    if simple:
        return simple
    if "чёт" in lowered or "четн" in lowered or "кратн" in lowered:
        return None
    return _ege16_down(problem, norm)


def _ege16_simple(problem: Problem, text: str) -> dict[str, str] | None:
    base = re.search(r"F\(n\)\s*=\s*(\d+)\s*,?\s*(?:при|если)\s+n\s*(?:=|>=)\s*1\b", text)
    expr = re.search(
        r"F\(n\)\s*=\s*([^,=]+?)\s*,?\s*(?:если|при)\s+n\s*>\s*1\b",
        text,
    )
    if not (base and expr):
        return None
    if "F(n+" in expr.group(1).replace(" ", "") or "F(n +" in expr.group(1):
        return None
    for target in (4, 5, 6):
        try:
            answer = _small_recurrence(int(base.group(1)), expr.group(1), target)
        except (ValueError, SyntaxError, ZeroDivisionError, OverflowError):
            break
        if answer and not _hits_answer(problem, answer):
            return _row(f"F(1) = {base.group(1)}; F(n) = {expr.group(1)}; F({target})", answer)
    return None


def _ege16_down(problem: Problem, text: str) -> dict[str, str] | None:
    """One base and one downward step. A small argument, not the task's n."""
    base = re.search(
        r"F\(n\)\s*=\s*(\d+)\s*,?\s*(?:если|при)\s+n\s*<\s*(\d+)",
        text,
    )
    step = re.search(
        r"F\(n\)\s*=\s*([^,]+F\([^)]+\)[^,]*),\s*(?:если|при)\s+n\s*(?:>=|>)\s*(\d+)",
        text,
    )
    if not (base and step):
        return None
    expr = step.group(1).strip(" ,")
    expr = re.sub(r"(\d)\s*([nN])", r"\1*\2", expr)
    compact = expr.replace(" ", "")
    if "F(n+" in compact or not re.search(r"F\(n-[123]\)", compact):
        return None
    limit = int(base.group(2))
    value = int(base.group(1))
    if limit < 2 or limit > 12:
        return None
    asks_difference = re.search(r"F\(\d+\)\s*-\s*F\(\d+\)", text) is not None
    try:
        if asks_difference:
            left, right = limit + 2, limit
            answer = _down_value(value, limit, expr, left) - _down_value(value, limit, expr, right)
            shown = f"F({left}) - F({right})"
        else:
            left = limit + 2
            answer = _down_value(value, limit, expr, left)
            shown = f"F({left})"
    except (ValueError, SyntaxError, ZeroDivisionError, OverflowError, RecursionError):
        return None
    if not answer or _hits_answer(problem, answer):
        return None
    return _row(f"F(n) = {value} при n < {limit}; F(n) = {expr}; {shown}", answer)


def _down_value(base: int, limit: int, expr: str, n_value: int, seen: dict[int, int] | None = None) -> int:
    if n_value < limit:
        return base
    cache = seen if seen is not None else {}
    if n_value in cache:
        return cache[n_value]
    if n_value > limit + 12:
        raise ValueError(expr)

    def replace(match: re.Match[str]) -> str:
        delta = int(match.group(1))
        return str(_down_value(base, limit, expr, n_value - delta, cache))

    local = re.sub(r"F\(\s*n\s*-\s*([123])\s*\)", replace, expr, flags=re.IGNORECASE)
    local = re.sub(r"\bn\b", str(n_value), local)
    if not re.fullmatch(r"[0-9+\-*/()\s]+", local):
        raise ValueError(expr)
    cache[n_value] = _safe_int(local, n_value, 0)
    return cache[n_value]


def _program_count(start: int, goal: int, adds: tuple[int, ...], muls: tuple[int, ...]) -> int:
    if goal < start or goal > 30:
        return 0
    ways = [0] * (goal + 1)
    ways[start] = 1
    for value in range(start, goal):
        if not ways[value]:
            continue
        for add in adds:
            nxt = value + add
            if nxt <= goal:
                ways[nxt] += ways[value]
        for mul in muls:
            nxt = value * mul
            if nxt <= goal:
                ways[nxt] += ways[value]
    return ways[goal]


def _ege23(problem: Problem) -> dict[str, str] | None:
    text = _flat(problem)
    lowered = text.lower()
    if any(word in lowered for word in ("вычти", "вычест", "делен", "подели", "припиш", "чётн", "четн", "букв", "цепоч", "пропуст")):
        return None
    adds = tuple(dict.fromkeys(int(item) for item in re.findall(r"прибав\w*\s+(\d+)", text, flags=re.IGNORECASE)))
    muls = tuple(dict.fromkeys(int(item) for item in re.findall(r"умнож\w*\s+на\s+(\d+)", text, flags=re.IGNORECASE)))
    ends = re.search(r"число\s+(\d+)\s+преобразу\w*\s+в\s+число\s+(\d+)", text)
    own = (int(ends.group(1)), int(ends.group(2))) if ends else None
    adds = tuple(item for item in adds if item > 0)
    muls = tuple(item for item in muls if item > 1)
    if not adds and not muls:
        return None
    goals = (6, 7, 8, 9, 10, 12)
    for goal in goals:
        if own == (1, goal):
            continue
        answer = _program_count(1, goal, adds, muls)
        if answer and not _hits_answer(problem, answer):
            commands = ", ".join(
                [*(f"+{item}" for item in adds), *(f"×{item}" for item in muls)]
            )
            return _row(f"из 1 в {goal}, команды {commands}", answer)
    return None


_BUILDERS = {
    1: _ege1,
    2: _ege2,
    4: _ege4,
    6: _ege6,
    7: _ege7,
    10: _ege10,
    11: _ege11,
    12: _ege12,
    14: _ege14,
    15: _ege15,
    16: _ege16,
    23: _ege23,
}
