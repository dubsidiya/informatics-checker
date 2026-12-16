"""Student-facing labels, open examples, and task-specific hints.

The stored bank keeps its statements, answers, and tests. What the student
sees is assembled here: a public example that is not a hidden test, a clear
input/output label, and hints that name this task instead of a shared template.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from checker.models import Problem

ROOT = Path(__file__).resolve().parent.parent
OPEN_EXAMPLES = ROOT / "data" / "open_examples.json"

_REPEATED_HINTS = {
    ("В ответ попало не то число", "Граница отрезка не та"),
    (
        "Считался не тот набор объектов",
        "Граница или формат потеряны",
        "Перебор сделан шире, чем нужно",
    ),
    (
        "Ввод прочитан не тем типом",
        "Граница проверена не отдельно",
        "Ответ напечатан не в формате задачи",
    ),
}

_VAGUE_OUTPUT = {
    "ответ по условию",
    "ответ указан в условии",
    "одно целое число или 0/1 по условию",
    "см. условие",
    "смотри условие",
}
_VAGUE_INPUT = {
    "ввод указан в условии",
    "данные указаны в условии",
}

_SAMPLE_HEAD = re.compile(r"Пример входного файла[^\n]*\n", re.IGNORECASE)
_ANSWER_PAIR = (
    re.compile(r"Ответ(?:\s+для\s+приведённого\s+примера)?\s*:\s*(-?\d+)\s+(-?\d+)"),
    re.compile(r"числа\s*[–—-]\s*(-?\d+)\s+и\s+(-?\d+)"),
    re.compile(r"записать числа\s+(-?\d+)\s+и\s+(-?\d+)", re.IGNORECASE),
)
_ANSWER_ONE = (
    re.compile(r"надо записать число\s+(-?\d+)", re.IGNORECASE),
    re.compile(r"Ответ\s*:\s*(-?\d+)\s*\."),
)
_ALGORITHM = re.compile(
    r"для исходного числа\s+(\d+)\s*=\s*\S+\s+результатом является число\s+\S+\s*=\s*(\d+)"
)
_BLOCK = re.compile(
    r"для входных данных\s*\n((?:[^\n]+\n){1,12}?)максимально возможная сумма[^\n]*?записать число\s+(\d+)",
    re.IGNORECASE,
)
_ARROW = re.compile(
    r"Пример(?:\s+из\s+условия)?\s*:\s*([0-9][0-9\s-]{0,80}?)\s*(?:→|->)\s*([0-9][0-9\s-]{0,40})",
    re.IGNORECASE,
)
_FORMAT_SAMPLE = re.compile(
    r"если бы[^.\n]{0,160}?(?:равен|равна|равно)\s+([0-9][0-9.]*)[^.\n]{0,140}?записать\s+([0-9]+)",
    re.IGNORECASE,
)
_MASK = re.compile(
    r"маске\s+(\S+)\s+соответствуют числа\s+(\d+)\s+и\s+(\d+)",
    re.IGNORECASE,
)
_REPLACE = re.compile(r"Замени\s+`([^`]+)`\s+на\s+`([^`]+)`")


def _norm(text: str) -> str:
    return " ".join((text or "").replace("\u00a0", " ").split())


def _hidden_pairs(problem: Problem) -> set[tuple[str, str]]:
    return {
        (_norm(case.stdin), _norm(case.stdout))
        for case in problem.tests
        if case.hidden and _norm(case.stdout)
    }


def _leaks(problem: Problem, stdin: str, stdout: str) -> bool:
    """A public example must not be the hidden answer of this task."""
    out = _norm(stdout)
    if not out:
        return True
    pair = (_norm(stdin), out)
    hidden = _hidden_pairs(problem)
    if pair in hidden:
        return True
    if len(problem.tests) == 1 and problem.tests[0].hidden and out == _norm(problem.tests[0].stdout):
        return True
    return False


def _row(stdin: str, stdout: str, note: str) -> dict[str, str]:
    return {"stdin": stdin.strip("\n"), "stdout": stdout.strip(), "note": note}


def _sample_rows(text: str) -> list[str]:
    rows: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            if rows:
                break
            continue
        if re.search(r"[А-Яа-яЁё]{3,}", stripped) or not re.search(r"\d", stripped):
            if rows:
                break
            continue
        if len(stripped) > 180:
            break
        rows.append(stripped)
        if len(rows) >= 12:
            break
    return rows


def _pair_from(text: str) -> str:
    for pattern in _ANSWER_PAIR:
        match = pattern.search(text)
        if match:
            return f"{match.group(1)} {match.group(2)}"
    for pattern in _ANSWER_ONE:
        match = pattern.search(text)
        if match:
            return match.group(1)
    return ""


_HEAP_MOVE = re.compile(
    r"(?:в куче|из кучи|кучу из|куче из)\s+(\d+)\s+камн\w*.{0,180}?получить кучу из\s+([0-9][0-9,\sили]+)",
    re.IGNORECASE,
)
_COMMAND_STEP = re.compile(r"переводит число\s+(\d+)\s+в число\s+(\d+)")
_TURTLE_STEP = re.compile(
    r"координатами\s*\(\s*(-?\d+)\s*,\s*(-?\d+)\s*\).{0,120}?в точку\s*\(\s*(-?\d+)\s*,\s*(-?\d+)\s*\)",
    re.IGNORECASE,
)
_NETWORK_STEP = re.compile(
    r"IP-адрес узла равен\s+([0-9.]+).{0,100}?маска равна\s+([0-9.]+).{0,60}?адрес сети равен\s+([0-9.]+)",
    re.IGNORECASE,
)
_STAR_STEP = re.compile(
    r"строки из\s+(\d+)\s+идущих подряд символов «\*» будет добавлено\s+(\d+)"
)
_BINARY_STEP = re.compile(r"двоичная запись числа\s+(\d+)\s+будет преобразована в\s+(\d+)")
_DIV_STEP = re.compile(r"(\d+)\s*//\s*(\d+)\s*=\s*(\d+)")
_DOUBLE_STEP = re.compile(
    r"в куче было\s+(\d+)\s+камн\w*.{0,40}?Петя удвоит",
    re.IGNORECASE,
)
_TRIPLE_STEP = re.compile(
    r"в куче было\s+(\d+)\s+камн\w*.{0,40}?Петя утроит",
    re.IGNORECASE,
)
_HALF_STEP = re.compile(
    r"в куче\s+(\d+)\s+камн\w*,\s*тогда можно убрать половину или только три камня",
    re.IGNORECASE,
)
_PILES_STEP = re.compile(
    r"первой куче\s+(\d+)\s+камн\w*,\s*во второй\s+(\d+),\s*а в третьей\s+(\d+)",
    re.IGNORECASE,
)
_WORD_LIST = re.compile(r"(?:^|\s)(\d+)\.\s+([А-ЯЁ]{3,})")

_MOVE_NOTE = "Так условие показывает один ход. Это не ответ задания, скрытый ответ не приводим."


def _digits(text: str) -> str:
    return " ".join(re.findall(r"\d+", text))


def _consider(found: list[dict[str, str]], problem: Problem, stdin: str, stdout: str, note: str) -> None:
    if not _norm(stdout) or _leaks(problem, stdin, stdout):
        return
    found.append(_row(stdin, stdout, note))


def _illustrations(problem: Problem, statement: str, found: list[dict[str, str]]) -> None:
    """Worked fragments written in the statement, never the stored answer."""
    move = _HEAP_MOVE.search(statement)
    if move:
        _consider(found, problem, move.group(1), _digits(move.group(2)), _MOVE_NOTE)
    doubled = _DOUBLE_STEP.search(statement)
    if doubled:
        _consider(
            found,
            problem,
            doubled.group(1),
            "игра закончилась",
            "Условие так показывает удваивающий ход из этой кучи. Это не ответ задания.",
        )
    tripled = _TRIPLE_STEP.search(statement)
    if tripled:
        _consider(
            found,
            problem,
            tripled.group(1),
            "игра закончилась",
            "Условие так показывает утраивающий ход из этой кучи. Это не ответ задания.",
        )
    half = _HALF_STEP.search(statement)
    if half:
        stones = int(half.group(1))
        _consider(found, problem, str(stones), f"{stones // 2} {stones - 3}", _MOVE_NOTE)
    piles = _PILES_STEP.search(statement)
    if piles:
        _consider(
            found,
            problem,
            " ".join(piles.groups()),
            "ход меняет одну кучу",
            "Условие так обозначает позицию из трёх куч. Это не ответ задания.",
        )
    step = _COMMAND_STEP.search(statement)
    if step:
        _consider(
            found,
            problem,
            step.group(1),
            step.group(2),
            "Так условие показывает одну команду исполнителя. Это не число программ.",
        )
    turtle = _TURTLE_STEP.search(statement)
    if turtle:
        _consider(
            found,
            problem,
            f"{turtle.group(1)} {turtle.group(2)}",
            f"{turtle.group(3)} {turtle.group(4)}",
            "Так условие показывает одну команду Чертёжника. Это не ответ задачи.",
        )
    network = _NETWORK_STEP.search(statement)
    if network:
        _consider(
            found,
            problem,
            f"{network.group(1)} {network.group(2)}",
            network.group(3),
            "Так условие объясняет адрес сети для другого узла. Это не ответ задачи.",
        )
    stars = _STAR_STEP.search(statement)
    if stars:
        _consider(
            found,
            problem,
            stars.group(1),
            stars.group(2),
            "Так условие показывает программу на короткой строке. Это не ответ задачи.",
        )
    binary = _BINARY_STEP.search(statement)
    if binary:
        _consider(
            found,
            problem,
            binary.group(1),
            binary.group(2),
            "Так условие показывает преобразование записи. Искомое N другое и скрыто.",
        )
    divided = _DIV_STEP.search(statement)
    if divided:
        _consider(
            found,
            problem,
            f"{divided.group(1)} {divided.group(2)}",
            divided.group(3),
            "Так условие объясняет // и %. Это не значение F(n) задачи.",
        )
    listed = _WORD_LIST.findall(statement)
    if len(listed) >= 2:
        for index, word in listed[:2]:
            _consider(
                found,
                problem,
                index,
                word,
                "Начало списка слов из условия. Номер искомого слова скрыт.",
            )


def _from_statement(problem: Problem) -> list[dict[str, str]]:
    statement = problem.statement or ""
    flat = re.sub(r"\s+", " ", statement)
    found: list[dict[str, str]] = []
    head = _SAMPLE_HEAD.search(statement)
    if head:
        rest = statement[head.end():]
        rows = _sample_rows(rest)
        answer = _pair_from(rest[:1200])
        if rows and answer and not _leaks(problem, "\n".join(rows), answer):
            found.append(
                _row(
                    "\n".join(rows),
                    answer,
                    "Открытый пример из условия. Скрытый файл или полный тест не показан.",
                )
            )
    _illustrations(problem, flat, found)
    for left, right in _ALGORITHM.findall(flat):
        if _leaks(problem, left, right):
            continue
        found.append(
            _row(
                left,
                right,
                "Так алгоритм из условия работает на этом числе. Искомый ответ задачи другой и скрыт.",
            )
        )
        if len(found) >= 2:
            break
    block = _BLOCK.search(statement)
    if block and not _leaks(problem, block.group(1), block.group(2)):
        found.append(
            _row(
                block.group(1).strip(),
                block.group(2),
                "Короткий набор из условия. Ответ полного файла скрыт.",
            )
        )
    arrow = _ARROW.search(flat)
    if arrow and not _leaks(problem, arrow.group(1), arrow.group(2)):
        found.append(
            _row(
                " ".join(arrow.group(1).split()),
                " ".join(arrow.group(2).split()),
                "Короткий пример из условия. Скрытая проверка использует другие данные.",
            )
        )
    sample = _FORMAT_SAMPLE.search(flat)
    if sample and not _leaks(problem, sample.group(1), sample.group(2)):
        found.append(
            _row(
                sample.group(1),
                sample.group(2),
                "Так условие объясняет формат записи. Это не ответ задачи.",
            )
        )
    mask = _MASK.search(flat)
    if mask and not _leaks(problem, mask.group(1), f"{mask.group(2)} {mask.group(3)}"):
        found.append(
            _row(
                mask.group(1),
                f"{mask.group(2)} {mask.group(3)}",
                "Так условие объясняет маску. Это не ответ задачи.",
            )
        )
    unique: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in found:
        key = (_norm(item["stdin"]), _norm(item["stdout"]))
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
        if len(unique) >= 2:
            break
    return unique


@lru_cache(maxsize=1)
def _fragments() -> dict[str, dict[str, str]]:
    if not OPEN_EXAMPLES.is_file():
        return {}
    payload = json.loads(OPEN_EXAMPLES.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        return {}
    result: dict[str, dict[str, str]] = {}
    for key, item in payload.items():
        if isinstance(item, dict) and (item.get("stdout") or "").strip():
            result[str(key)] = {
                "stdin": str(item.get("stdin") or ""),
                "stdout": str(item.get("stdout") or ""),
                "note": str(item.get("note") or "Короткий фрагмент файла. Ответ полного файла скрыт."),
            }
    return result


def _is_illustration(item: dict[str, str]) -> bool:
    note = item.get("note") or ""
    return note.startswith("Так условие") or note.startswith("Начало списка")


def open_examples(problem: Problem) -> list[dict[str, str]]:
    """Public input/output samples. Hidden tests are never copied here."""
    from checker.analog_examples import analogous_example

    stored: list[dict[str, str]] = []
    for item in problem.examples:
        if _leaks(problem, item.stdin, item.stdout):
            continue
        if not (_norm(item.stdin) or _norm(item.stdout)):
            continue
        stored.append(_row(item.stdin, item.stdout, ""))
    if stored:
        return stored[:2]
    extracted = _from_statement(problem)
    worked = [item for item in extracted if not _is_illustration(item)]
    if worked:
        return worked[:2]
    analog = analogous_example(problem)
    if analog and not _leaks(problem, analog["stdin"], analog["stdout"]):
        return [analog]
    if extracted:
        return extracted
    fragment = _fragments().get(problem.id)
    if fragment and not _leaks(problem, fragment["stdin"], fragment["stdout"]):
        return [fragment]
    for case in problem.tests:
        if case.hidden or _leaks(problem, case.stdin, case.stdout):
            continue
        if not (_norm(case.stdin) or _norm(case.stdout)):
            continue
        return [
            _row(
                case.stdin,
                case.stdout,
                "Открытый тест. Скрытые проверки не показаны.",
            )
        ]
    return []


def _shape(text: str) -> str:
    lines = [line.strip() for line in (text or "").replace("\r\n", "\n").split("\n") if line.strip()]
    if not lines:
        return "Только ответ из последнего предложения условия, без пояснений."
    if len(lines) > 1:
        return "Каждый результат с новой строки, без пояснений."
    parts = lines[0].replace(",", " ").split()
    if len(parts) == 1 and re.fullmatch(r"-?\d+", parts[0]):
        return "Одно целое число, без пояснений."
    if parts and all(re.fullmatch(r"-?\d+", part) for part in parts):
        if len(parts) == 2:
            return "Два целых числа через пробел, без пояснений."
        return f"{len(parts)} целых чисел через пробел, без пояснений."
    if parts and all(part.upper() in {"YES", "NO", "EVEN", "ODD"} for part in parts):
        return "Слово из условия, без пояснений: YES или NO."
    return "Строка ответа без пояснений: ровно то, что просит последнее предложение условия."


def _sample_stdout(problem: Problem) -> str:
    for item in problem.examples:
        if (item.stdout or "").strip():
            return item.stdout
    for case in problem.tests:
        if not case.hidden and (case.stdout or "").strip():
            return case.stdout
    for case in problem.tests:
        if (case.stdout or "").strip():
            return case.stdout
    return ""


def _sample_stdin(problem: Problem) -> str:
    for item in problem.examples:
        if (item.stdin or "").strip():
            return item.stdin
    for case in problem.tests:
        if not case.hidden and (case.stdin or "").strip():
            return case.stdin
    return ""


def _stdin_shape(sample: str) -> str:
    lines = [line.strip() for line in sample.replace("\r\n", "\n").split("\n") if line.strip()]
    if len(lines) == 1:
        parts = lines[0].split()
        if len(parts) == 1 and re.fullmatch(r"-?\d+", parts[0]):
            return "Одно целое число в одной строке."
        if parts and all(re.fullmatch(r"-?\d+", part) for part in parts):
            if len(parts) == 2:
                return "Два целых числа в одной строке через пробел."
            return f"{len(parts)} целых чисел в одной строке через пробел."
    if len(lines) > 1:
        return "Несколько строк чисел, как в открытом примере. Числа в строке разделены пробелом."
    return "Ввод как в открытом примере, без лишнего текста."


def _vague(text: str, phrases: set[str]) -> bool:
    folded = text.strip().rstrip(".").lower()
    return folded in phrases or any(folded.startswith(phrase) for phrase in phrases)


def clear_input_format(problem: Problem) -> str:
    current = (problem.input_format or "").strip()
    if not _vague(current, _VAGUE_INPUT):
        return current
    if problem.files:
        names = [Path(item).name for item in problem.files]
        shown = ", ".join(f"open('{name}')" for name in names)
        if len(names) == 1:
            return f"Клавиатурного ввода нет. Данные в файле {names[0]}: {shown}."
        return f"Клавиатурного ввода нет. Открой каждый файл по его имени: {shown}."
    sample = _sample_stdin(problem)
    if sample:
        return _stdin_shape(sample)
    return "Клавиатурного ввода нет. Числа и правила записаны в тексте условия."


def clear_output_format(problem: Problem) -> str:
    current = (problem.output_format or "").strip()
    if not _vague(current, _VAGUE_OUTPUT):
        return current
    return _shape(_sample_stdout(problem))


def _task_question(problem: Problem) -> str:
    text = re.sub(r"\s+", " ", problem.statement or "").strip()
    parts = [part.strip() for part in re.split(r"(?<=[.?!])\s+", text) if part.strip()]
    for part in reversed(parts):
        if "|" in part:
            continue
        if re.search(r"[А-Яа-яЁё]", part) and len(part) >= 12 and "def " not in part:
            return part if len(part) <= 160 else part[:157] + "…"
    output = clear_output_format(problem)
    if "|" in output:
        output = ""
    return output or problem.title


def _hint(title: str, detail: str) -> dict[str, str]:
    return {"title": title, "detail": detail, "signal": "task"}


def _topic_questions(problem: Problem) -> list[dict[str, str]]:
    topic = problem.topic
    blob = f"{problem.statement} {problem.input_format}".lower()
    if topic == "ЕГЭ 1":
        return [
            _hint("Связь в обе стороны", "Ребро соединяет две вершины. Для неориентированного графа связь записана и туда, и обратно?"),
            _hint("Степень или число рёбер", "В ответе степень одной вершины или общее число рёбер? Это разные величины."),
        ]
    if topic == "ЕГЭ 2":
        return [
            _hint("Импликация", "Как записать «если p, то q» через not и or? В Python нет оператора ->."),
            _hint("Строки таблицы", "Пустые клетки таблицы проверяются? Строки фрагмента должны совпасть как набор, без повторов?"),
        ]
    if topic == "ЕГЭ 5":
        system = "троичную" if "троич" in blob else "двоичную"
        return [
            _hint("Какая запись", f"Алгоритм строит {system} запись. В ответ идёт исходное N или полученное R?"),
            _hint("Граница", "«Больше» включает равенство или нет? «Не меньше» и «не превышает» включают границу?"),
        ]
    if topic == "ЕГЭ 8":
        return [
            _hint("Повторы букв", "Буквы в слове можно повторять? Тогда это product, а не permutations."),
            _hint("Номер или слово", "Нумерация с 1. Печатать само слово или его номер?"),
        ]
    if topic == "ЕГЭ 13":
        return [
            _hint("Адрес, сеть или маска", "Просят узел, адрес сети, число адресов или один байт маски?"),
            _hint("Как записать ответ", "В ответе точки нужны или октеты идут подряд без разделителей?"),
        ]
    if topic == "ЕГЭ 14":
        return [
            _hint("Основание", "В каком основании записано число и какую цифру или значение просят?"),
            _hint("Порядок цифр", "Остатки появляются от младшей цифры к старшей. Ответ нужно развернуть?"),
        ]
    if topic == "ЕГЭ 17":
        if "файл" in blob or problem.files:
            return [
                _hint("Пара или весь файл", "Пара — это два соседних числа файла или любое сочетание?"),
                _hint("Два числа ответа", "Что печатать первым: количество или экстремум? Порядок как в формулировке?"),
            ]
        return [
            _hint("Концы отрезка", "Правый конец отрезка входит в перебор?"),
            _hint("Оба условия", "В if стоят все условия сразу, включая «не делится»?"),
        ]
    if topic == "ЕГЭ 19–21":
        return [
            _hint("Один ход или гарантия", "«Существует ход» и «при любом ходе соперника» — это разные вопросы. Какой из них в этой задаче?"),
            _hint("Полное состояние", "Хватает одной кучи или нужны обе кучи, прошлый ход и запрет повтора?"),
        ]
    if topic == "ЕГЭ 25":
        if "маск" in blob or "*" in problem.statement or "?" in problem.statement:
            return [
                _hint("Маска", "Где в маске «*» и «?», и что каждое из них может заменять?"),
                _hint("Не весь диапазон", "Число собирается по маске или цикл идёт до огромной границы?"),
            ]
        return [
            _hint("Какие делители", "Считаются все делители, чётные или только нетривиальные?"),
            _hint("Пара делителя", "Если d делит n, проверен ли парный делитель n // d?"),
        ]
    if topic in {"ЕГЭ 9", "ЕГЭ 3", "ЕГЭ 10", "ЕГЭ 24", "ЕГЭ 26", "ЕГЭ 27", "ЕГЭ 18", "ЕГЭ 22"}:
        return [
            _hint("Откуда данные", "Программа читает приложенный файл по его имени, а не ждёт input()?"),
            _hint("Что считаем", "В ответе количество, сумма, пара чисел или номер? Сверь последнее предложение условия."),
        ]
    if topic in {"ввод-вывод", "циклы", "числа", "списки", "строки", "условия", "поиск", "на пути к ЕГЭ"}:
        return [
            _hint("Тип ввода", "input() возвращает текст. Числа уже превращены в int до арифметики?"),
            _hint("Граница", "Последнее значение, ноль и точка ровно на границе проверены отдельно?"),
        ]
    return [
        _hint("Величина ответа", "Какую величину просит последнее предложение условия, и в каком порядке её печатать?"),
        _hint("Граница", "Крайнее значение входит в перебор или сравнение строгое?"),
    ]


def _strip_table(detail: str) -> str:
    if "|" not in (detail or ""):
        return detail
    kept = [
        part.strip()
        for part in re.split(r"(?<=[.?!])\s+", detail)
        if part.strip() and "|" not in part
    ]
    text = " ".join(kept).strip()
    if not text:
        return "Что в строке таблицы нужно посчитать, и в каком виде это напечатать?"
    return text if text.endswith("?") else text.rstrip(".") + "?"


def _questionize(detail: str) -> str:
    detail = _strip_table(detail or "")
    if re.search(r"(?:Допиши|Поставь)\s+`?repeat\s*=", detail):
        return "Какая длина слова в условии, и стоит ли она в product как repeat?"
    match = _REPLACE.search(detail or "")
    if match:
        return (
            f"В коде стоит `{match.group(1)}`. "
            f"Условие просит это или `{match.group(2)}`? Сверь формулировку, прежде чем менять знак."
        )
    if (detail or "").startswith("Замени ") or (detail or "").startswith("Допиши "):
        return "Какое действие в условии не совпало с оператором в коде? Перечитай, что просят посчитать, и только потом решай, какой знак нужен."
    return detail


def guiding_hints(problem: Problem) -> list[dict[str, str]]:
    titles = tuple((item.get("title") or "") for item in problem.mistake_hints)
    if titles in _REPEATED_HINTS:
        question = _strip_table(_task_question(problem))
        first = _hint(
            "Что именно просят напечатать",
            f"Вопрос этой задачи: «{question}». Программа печатает именно эту величину, в этом порядке и без лишнего текста?",
        )
        return [first, *_topic_questions(problem)]
    rewritten: list[dict[str, str]] = []
    for item in problem.mistake_hints:
        if not isinstance(item, dict):
            continue
        rewritten.append(
            {
                "title": str(item.get("title") or "Ошибка"),
                "detail": _questionize(str(item.get("detail") or "")),
                "signal": str(item.get("signal") or "task"),
            }
        )
    return rewritten


def present_problem(problem: Problem) -> dict:
    payload = {
        "id": problem.id,
        "title": problem.title,
        "level": problem.level,
        "topic": problem.topic,
        "statement": problem.statement,
        "input_format": clear_input_format(problem),
        "output_format": clear_output_format(problem),
        "tags": problem.tags,
        "provenance": problem.provenance,
        "author_created": problem.author_created,
        "mistake_hints": guiding_hints(problem),
        "fast_path": problem.fast_path,
        "archive_ref": problem.archive_ref,
        "examples": open_examples(problem),
        "files": [{"name": item.rsplit("/", 1)[-1]} for item in problem.files],
    }
    return payload
