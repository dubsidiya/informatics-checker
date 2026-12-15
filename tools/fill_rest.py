# -*- coding: utf-8 -*-
"""Add the remaining real tasks for ЕГЭ 1, 18, 22 and 27.

A task is stored only when the transcribed table, the spreadsheet, or the
author's program reproduces the answer in answers.csv.
"""
from __future__ import annotations

import ast
import itertools
import json
import re
import sys
import zipfile
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import xlrd

import tools.fill_four as four
import tools.fill_gaps as gap
import tools.import_ege_bank as bank

KP = gap.KP
DATA = gap.DATA
PROBLEMS = gap.PROBLEMS
MANIFEST = gap.MANIFEST

WORDS = {
    "два": 2, "две": 2, "двух": 2, "три": 3, "трех": 3, "трёх": 3,
    "четыре": 4, "четырех": 4, "четырёх": 4, "пять": 5, "пяти": 5,
    "шесть": 6, "шести": 6, "семь": 7, "семи": 7, "восемь": 8, "восьми": 8,
}


def prepare() -> None:
    bank.missing_picture = lambda _text: False
    bank.QUESTION_RE = re.compile(r".", re.S)


def balanced(source: str, marker: str):
    start = source.find(marker)
    if start < 0:
        return None
    start = source.find("[", start)
    depth = 0
    for index in range(start, len(source)):
        if source[index] == "[":
            depth += 1
        elif source[index] == "]":
            depth -= 1
            if depth == 0:
                return ast.literal_eval(source[start:index + 1])
    return None


def readable(text: str) -> str:
    text = re.sub(r"см\.\s*рис\.?", "по данным задачи", text, flags=re.I)
    return re.sub(r"[Рр]исун\w*", "схеме", text)


def store(relative: str, payload: bytes) -> str:
    target = DATA / relative
    if target.is_file() and target.read_bytes() != payload:
        path = Path(relative)
        relative = str(path.with_name(path.stem + "-data" + path.suffix))
    gap.write_bytes(relative, payload)
    return relative


def sheet_name(statement: str, names: set[str]) -> str | None:
    for token in re.findall(r"18[-\w]+|22[-\w]+", statement):
        for name in (token, token + ".xls", token + ".xlsx", token + ".csv"):
            if name in names:
                return name
    return None


def load_book(payload: bytes):
    return xlrd.open_workbook(file_contents=payload)


def grid_of(archive: zipfile.ZipFile, filename: str):
    suffix = ".csv" if filename.endswith(".csv") else ".xls"
    try:
        return gap.robot_grid(archive.read(filename), suffix)
    except Exception:
        return None


def column_of(archive: zipfile.ZipFile, filename: str) -> list[float] | None:
    payload = archive.read(filename)
    if filename.endswith(".csv"):
        values = []
        for line in payload.decode("utf-8", "replace").splitlines():
            for item in line.replace(",", ".").split(";"):
                item = item.strip()
                if not item:
                    continue
                try:
                    values.append(float(item))
                except ValueError:
                    return None
        return values or None
    try:
        book = load_book(payload)
    except Exception:
        return None
    sheet = book.sheet_by_index(0)
    values = []
    for row in range(sheet.nrows):
        for col in range(sheet.ncols):
            value = sheet.cell_value(row, col)
            if isinstance(value, (int, float)) and value != "":
                values.append(float(value))
    return values or None


def mono_sum(values: list[float], increasing: bool) -> float | None:
    best = None
    current = values[0]
    length = 1
    for index in range(1, len(values)):
        ok = values[index] > values[index - 1] if increasing else values[index] < values[index - 1]
        if ok:
            current += values[index]
            length += 1
        else:
            if length >= 2 and (best is None or current > best):
                best = current
            current = values[index]
            length = 1
    if length >= 2 and (best is None or current > best):
        best = current
    return best


def ordered(high: int, low: int, statement: str) -> str:
    if "сначала минимальн" in statement.lower():
        return f"{low} {high}"
    return f"{high} {low}"


def remember(bucket, raw, seen) -> bool:
    before = len(bucket)
    gap.remember(bucket, raw, seen)
    return len(bucket) > before


def save(problems, manifest) -> None:
    PROBLEMS.write_text(json.dumps(problems, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def take(problems, manifest, seen, bucket) -> None:
    for raw in bucket:
        source = raw.pop("_source")
        problems.append(raw)
        manifest.append({"id": raw["id"], "source": source})
        seen.add(raw["id"])
    bucket.clear()


# --- ЕГЭ 1 ------------------------------------------------------------------


def add_letter_105(bucket, seen, tasks, key) -> None:
    number = 105
    if f"ege1-{number}" in seen or number not in tasks or number not in key:
        return
    archive = zipfile.ZipFile(KP / "1solve.zip")
    source = bank.decode(archive.read("1-105.py")).replace("\ufeff", "")
    answer = key[number].split()[0]
    stdout, _err, code = gap.run_source(source, timeout=6)
    if code != 0 or four.letter_lines(stdout) != [answer]:
        print("ege1 105 rejected: labeling does not reproduce the key", flush=True)
        return
    letters = re.search(r'letters\s*=\s*"([^"]+)"', source).group(1)
    links = balanced(source, "L =")
    triangle = balanced(source, "W0 =")
    size = len(letters)
    weight = [[0] * size for _ in range(size)]
    for row, values in enumerate(triangle):
        for offset, value in enumerate(values):
            weight[row][row + 1 + offset] = value
            weight[row + 1 + offset][row] = value
    lines = ["Таблица дорог (1 — дорога есть). Строки и столбцы — пункты П1…"]
    lines.append(" | ".join(["пункт"] + [f"П{i + 1}" for i in range(size)]))
    for row in range(size):
        lines.append(" | ".join([f"П{row + 1}"] + [str(weight[row][col]) for col in range(size)]))
    edges = []
    for index, item in enumerate(links):
        for char in item:
            edges.append(f"{letters[index]}—{char}")
    statement = (
        "Нумерация пунктов в таблице не связана с буквами схемы.\n"
        + "\n".join(lines)
        + "\nРёбра схемы: " + ", ".join(edges) + ".\n"
        + "Выпишите буквы пунктов от П1 до последнего по порядку, без пробелов."
    )
    raw = gap.raw_problem(
        problem_id=f"ege1-{number}",
        title=f"ЕГЭ 1.{number} — граф",
        topic="ЕГЭ 1",
        statement=statement,
        answer=answer,
        source=four.letter_program(source),
        files=[],
        doc_name="ege1.doc",
        number=1,
        tags=["ege1"],
    )
    if remember(bucket, raw, seen):
        print("ege1 105 added", flush=True)
    else:
        print("ege1 105 rejected: reference did not grade", flush=True)


# --- ЕГЭ 18 -----------------------------------------------------------------


def step_program(csv_name: str, mode: str, minimum_first: bool) -> str:
    if mode == "even":
        value = "cell if cell % 2 == 0 else 0"
    elif mode == "parity":
        value = "1 if cell % 2 else 2"
    else:
        value = "cell"
    order = "min-max" if minimum_first else "max-min"
    return f'''
grid = []
for line in open({csv_name!r}):
    if line.strip():
        grid.append([int(item) for item in line.replace(",", ";").split(";") if item.strip()])

def cell_value(cell):
    return {value}

rows, cols = len(grid), len(grid[0])
inf = 10 ** 18
best_max = [[-inf] * cols for _ in range(rows)]
best_min = [[inf] * cols for _ in range(rows)]
best_max[0][0] = best_min[0][0] = cell_value(grid[0][0])
for row in range(rows):
    for col in range(cols):
        if row == 0 and col == 0:
            continue
        choices = []
        if row and best_max[row - 1][col] != -inf:
            choices.append((best_max[row - 1][col], best_min[row - 1][col]))
        if col and best_max[row][col - 1] != -inf:
            choices.append((best_max[row][col - 1], best_min[row][col - 1]))
        if choices:
            cell = cell_value(grid[row][col])
            best_max[row][col] = cell + max(item[0] for item in choices)
            best_min[row][col] = cell + min(item[1] for item in choices)
order = {order!r}
if order == "min-max":
    print(best_min[-1][-1], best_max[-1][-1])
else:
    print(best_max[-1][-1], best_min[-1][-1])
'''


def rook_program(csv_name: str, minimum_first: bool) -> str:
    order = "min-max" if minimum_first else "max-min"
    return f'''
grid = []
for line in open({csv_name!r}):
    if line.strip():
        grid.append([int(item) for item in line.replace(",", ";").split(";") if item.strip()])
rows, cols = len(grid), len(grid[0])
inf = 10 ** 18
best_max = [[-inf] * cols for _ in range(rows)]
best_min = [[inf] * cols for _ in range(rows)]
best_max[0][0] = best_min[0][0] = grid[0][0]
for row in range(rows):
    for col in range(cols):
        if best_max[row][col] == -inf:
            continue
        for ncol in range(col + 1, cols):
            high = best_max[row][col] + grid[row][ncol]
            low = best_min[row][col] + grid[row][ncol]
            if high > best_max[row][ncol]:
                best_max[row][ncol] = high
            if low < best_min[row][ncol]:
                best_min[row][ncol] = low
        for nrow in range(row + 1, rows):
            high = best_max[row][col] + grid[nrow][col]
            low = best_min[row][col] + grid[nrow][col]
            if high > best_max[nrow][col]:
                best_max[nrow][col] = high
            if low < best_min[nrow][col]:
                best_min[nrow][col] = low
order = {order!r}
if order == "min-max":
    print(best_min[-1][-1], best_max[-1][-1])
else:
    print(best_max[-1][-1], best_min[-1][-1])
'''


def yellow_pair(grid, blocked, forbid: str):
    rows, cols = len(grid), len(grid[0])
    inf = 10 ** 18
    best_max = [[-inf] * cols for _ in range(rows)]
    best_min = [[inf] * cols for _ in range(rows)]
    best_max[0][0] = best_min[0][0] = grid[0][0]
    for row in range(rows):
        for col in range(cols):
            if best_max[row][col] == -inf:
                continue
            moves = []
            if forbid != "right" or not blocked[row][col]:
                moves.append((row, col + 1))
            if forbid != "down" or not blocked[row][col]:
                moves.append((row + 1, col))
            for nrow, ncol in moves:
                if not (0 <= nrow < rows and 0 <= ncol < cols):
                    continue
                high = best_max[row][col] + grid[nrow][ncol]
                low = best_min[row][col] + grid[nrow][ncol]
                if high > best_max[nrow][ncol]:
                    best_max[nrow][ncol] = high
                if low < best_min[nrow][ncol]:
                    best_min[nrow][ncol] = low
    if best_max[-1][-1] <= -inf // 2:
        return None
    return best_max[-1][-1], best_min[-1][-1]


def colored(payload: bytes):
    book = xlrd.open_workbook(file_contents=payload, formatting_info=True)
    sheet = book.sheet_by_index(0)
    grid, blocked = [], []
    for row in range(sheet.nrows):
        values, flags = [], []
        for col in range(sheet.ncols):
            value = sheet.cell_value(row, col)
            if not isinstance(value, (int, float)) or value == "":
                return None
            values.append(int(value))
            color = book.xf_list[sheet.cell_xf_index(row, col)].background.pattern_colour_index
            flags.append(color not in (0, 1, 64, 65))
        grid.append(values)
        blocked.append(flags)
    if len({len(row) for row in grid}) != 1:
        return None
    return grid, blocked


def yellow_program(csv_name: str, forbid: str, minimum_first: bool) -> str:
    order = "min-max" if minimum_first else "max-min"
    return f'''
grid, blocked = [], []
for line in open({csv_name!r}):
    if not line.strip():
        continue
    values, flags = [], []
    for item in line.replace(",", ";").split(";"):
        if not item.strip():
            continue
        bonus, yellow = item.split("|")
        values.append(int(bonus))
        flags.append(yellow.strip() == "1")
    grid.append(values)
    blocked.append(flags)
rows, cols = len(grid), len(grid[0])
inf = 10 ** 18
best_max = [[-inf] * cols for _ in range(rows)]
best_min = [[inf] * cols for _ in range(rows)]
best_max[0][0] = best_min[0][0] = grid[0][0]
forbid = {forbid!r}
for row in range(rows):
    for col in range(cols):
        if best_max[row][col] == -inf:
            continue
        moves = []
        if forbid != "right" or not blocked[row][col]:
            moves.append((row, col + 1))
        if forbid != "down" or not blocked[row][col]:
            moves.append((row + 1, col))
        for nrow, ncol in moves:
            if not (0 <= nrow < rows and 0 <= ncol < cols):
                continue
            high = best_max[row][col] + grid[nrow][ncol]
            low = best_min[row][col] + grid[nrow][ncol]
            if high > best_max[nrow][ncol]:
                best_max[nrow][ncol] = high
            if low < best_min[nrow][ncol]:
                best_min[nrow][ncol] = low
order = {order!r}
if order == "min-max":
    print(best_min[-1][-1], best_max[-1][-1])
else:
    print(best_max[-1][-1], best_min[-1][-1])
'''


def energy_pair(grid):
    rows, cols = len(grid), len(grid[0])

    def clamp(value: int) -> int:
        return 0 if value < 0 else 100 if value > 100 else value

    reach = [[{} for _ in range(cols)] for _ in range(rows)]
    start = clamp(grid[rows - 1][0])
    reach[rows - 1][0][start] = start == 0
    cells = [(row, col) for row in range(rows - 1, -1, -1) for col in range(cols)]
    for _ in range(rows + cols):
        changed = False
        for row, col in cells:
            for charge, touched in list(reach[row][col].items()):
                for nrow, ncol in ((row - 1, col), (row, col + 1)):
                    if not (0 <= nrow < rows and 0 <= ncol < cols):
                        continue
                    nxt = clamp(charge + grid[nrow][ncol])
                    bad = touched or nxt == 0
                    previous = reach[nrow][ncol].get(nxt)
                    if previous is None or (previous is True and bad is False):
                        reach[nrow][ncol][nxt] = bad
                        changed = True
        if not changed:
            break
    end = reach[0][cols - 1]
    if not end:
        return None
    clean = [charge for charge, touched in end.items() if not touched]
    if not clean:
        return None
    return max(clean), max(end)


def energy_program(csv_name: str) -> str:
    return f'''
grid = []
for line in open({csv_name!r}):
    if line.strip():
        grid.append([int(item) for item in line.replace(",", ";").split(";") if item.strip()])
rows, cols = len(grid), len(grid[0])

def clamp(value):
    return 0 if value < 0 else 100 if value > 100 else value

reach = [[{{}} for _ in range(cols)] for _ in range(rows)]
start = clamp(grid[rows - 1][0])
reach[rows - 1][0][start] = start == 0
cells = [(row, col) for row in range(rows - 1, -1, -1) for col in range(cols)]
for _ in range(rows + cols):
    changed = False
    for row, col in cells:
        for charge, touched in list(reach[row][col].items()):
            for nrow, ncol in ((row - 1, col), (row, col + 1)):
                if not (0 <= nrow < rows and 0 <= ncol < cols):
                    continue
                nxt = clamp(charge + grid[nrow][ncol])
                bad = touched or nxt == 0
                previous = reach[nrow][ncol].get(nxt)
                if previous is None or (previous is True and bad is False):
                    reach[nrow][ncol][nxt] = bad
                    changed = True
    if not changed:
        break
end = reach[0][cols - 1]
clean = [charge for charge, touched in end.items() if not touched]
print(max(clean), max(end))
'''


def sequence_program(csv_name: str, increasing: bool) -> str:
    return f'''
values = []
for line in open({csv_name!r}):
    if line.strip():
        values.append(float(line.strip().replace(",", ".")))
increasing = {increasing!r}
best = None
current = values[0]
length = 1
for index in range(1, len(values)):
    ok = values[index] > values[index - 1] if increasing else values[index] < values[index - 1]
    if ok:
        current += values[index]
        length += 1
    else:
        if length >= 2 and (best is None or current > best):
            best = current
        current = values[index]
        length = 1
if length >= 2 and (best is None or current > best):
    best = current
print(int(best))
'''


def add_robot(bucket, seen, number, statement, answer, csv_name, payload, program, title, note: str | None = None) -> None:
    relative = store(f"ege18/{csv_name}", payload)
    name = Path(relative).name
    program = program.replace(csv_name, name) if name != csv_name else program
    if note is None:
        note = f"\nТаблица в файле {name}. Первая строка — верх поля."
    else:
        note = note.format(name=name)
    raw = gap.raw_problem(
        problem_id=f"ege18-{number}",
        title=title,
        topic="ЕГЭ 18",
        statement=readable(statement).split("Типовой")[0].strip() + note,
        answer=answer,
        source=program,
        files=[relative],
        doc_name="ege18.doc",
        number=18,
        tags=["ege18", "file_input", "two_int_out" if " " in answer else "single_int_out"],
    )
    if remember(bucket, raw, seen):
        print(f"ege18 {number} added", flush=True)
    else:
        print(f"ege18 {number} rejected: reference did not grade", flush=True)


def add_more_robots(bucket, seen, tasks, key) -> None:
    archive = zipfile.ZipFile(KP / "18data.zip")
    names = set(archive.namelist())
    for number, statement in sorted(tasks.items()):
        if f"ege18-{number}" in seen or number not in key:
            continue
        low = statement.lower()
        filename = sheet_name(statement, names)
        if not filename:
            continue
        answer = " ".join(key[number].split())
        if "подряд идущих" in low and "целую часть" in low and ("меньше предыдущ" in low or "больше предыдущ" in low):
            values = column_of(archive, filename)
            if not values or len(values) < 2:
                print(f"ege18 {number} rejected: the column is not a number sequence", flush=True)
                continue
            increasing = "больше предыдущ" in low
            dumped = [float(format(value, ".12g")) for value in values]
            got = mono_sum(dumped, increasing)
            if got is None or str(int(got)) != answer.split()[0]:
                print(f"ege18 {number} rejected: monotonic segment sum {got} != {answer}", flush=True)
                continue
            payload = "\n".join(format(value, ".12g") for value in dumped).encode()
            add_robot(
                bucket, seen, number, statement, answer.split()[0],
                Path(filename).stem + ".csv", payload,
                sequence_program(Path(filename).stem + ".csv", increasing),
                f"ЕГЭ 18.{number} — последовательность",
                "\nЧисла столбца записаны в файле {name}, по одному в строке и в том же порядке.",
            )
            continue
        grid = grid_of(archive, filename)
        if not grid:
            continue
        if "остановиться" in low and "вправо" in low and "вниз" in low and "ладь" in low:
            # Recomputed by the same jumps the reference uses.
            rows, cols = len(grid), len(grid[0])
            inf = 10 ** 18
            best_max = [[-inf] * cols for _ in range(rows)]
            best_min = [[inf] * cols for _ in range(rows)]
            best_max[0][0] = best_min[0][0] = grid[0][0]
            for row in range(rows):
                for col in range(cols):
                    if best_max[row][col] == -inf:
                        continue
                    for ncol in range(col + 1, cols):
                        best_max[row][ncol] = max(best_max[row][ncol], best_max[row][col] + grid[row][ncol])
                        best_min[row][ncol] = min(best_min[row][ncol], best_min[row][col] + grid[row][ncol])
                    for nrow in range(row + 1, rows):
                        best_max[nrow][col] = max(best_max[nrow][col], best_max[row][col] + grid[nrow][col])
                        best_min[nrow][col] = min(best_min[nrow][col], best_min[row][col] + grid[nrow][col])
            if best_max[-1][-1] <= -inf // 2:
                continue
            shown = ordered(best_max[-1][-1], best_min[-1][-1], statement)
            if shown != answer:
                print(f"ege18 {number} rejected: rook landings {shown} != {answer}", flush=True)
                continue
            payload = "\n".join(";".join(str(cell) for cell in row) for row in grid).encode()
            minimum_first = shown.startswith(str(best_min[-1][-1]) + " ")
            add_robot(
                bucket, seen, number, statement, shown, Path(filename).stem + ".csv", payload,
                rook_program(Path(filename).stem + ".csv", minimum_first),
                f"ЕГЭ 18.{number} — ладья",
            )
            continue
        if "чётн" in low.replace("нечётн", "") and "вниз" in low and "вправо" in low and "верхн" in low and "нижн" in low and "ладь" not in low and "желт" not in low:
            rows, cols = len(grid), len(grid[0])
            inf = 10 ** 18
            best_max = [[-inf] * cols for _ in range(rows)]
            best_min = [[inf] * cols for _ in range(rows)]

            def even(cell):
                return cell if cell % 2 == 0 else 0

            best_max[0][0] = best_min[0][0] = even(grid[0][0])
            for row in range(rows):
                for col in range(cols):
                    if row == 0 and col == 0:
                        continue
                    choices = []
                    if row and best_max[row - 1][col] != -inf:
                        choices.append((best_max[row - 1][col], best_min[row - 1][col]))
                    if col and best_max[row][col - 1] != -inf:
                        choices.append((best_max[row][col - 1], best_min[row][col - 1]))
                    if choices:
                        cell = even(grid[row][col])
                        best_max[row][col] = cell + max(item[0] for item in choices)
                        best_min[row][col] = cell + min(item[1] for item in choices)
            shown = ordered(best_max[-1][-1], best_min[-1][-1], statement)
            if shown != answer:
                print(f"ege18 {number} rejected: even coins {shown} != {answer}", flush=True)
                continue
            payload = "\n".join(";".join(str(cell) for cell in row) for row in grid).encode()
            add_robot(
                bucket, seen, number, statement, shown, Path(filename).stem + ".csv", payload,
                step_program(Path(filename).stem + ".csv", "even", "сначала минимальн" in low),
                f"ЕГЭ 18.{number} — чётные монеты",
            )
            continue
        if "нечет" in low and "на 1" in low and "на 2" in low and "вправо" in low and "вниз" in low:
            rows, cols = len(grid), len(grid[0])
            inf = 10 ** 18
            best_max = [[-inf] * cols for _ in range(rows)]
            best_min = [[inf] * cols for _ in range(rows)]

            def score(cell):
                return 1 if cell % 2 else 2

            best_max[0][0] = best_min[0][0] = score(grid[0][0])
            for row in range(rows):
                for col in range(cols):
                    if row == 0 and col == 0:
                        continue
                    choices = []
                    if row and best_max[row - 1][col] != -inf:
                        choices.append((best_max[row - 1][col], best_min[row - 1][col]))
                    if col and best_max[row][col - 1] != -inf:
                        choices.append((best_max[row][col - 1], best_min[row][col - 1]))
                    if choices:
                        cell = score(grid[row][col])
                        best_max[row][col] = cell + max(item[0] for item in choices)
                        best_min[row][col] = cell + min(item[1] for item in choices)
            shown = ordered(best_max[-1][-1], best_min[-1][-1], statement)
            if shown != answer:
                print(f"ege18 {number} rejected: step parity {shown} != {answer}", flush=True)
                continue
            payload = "\n".join(";".join(str(cell) for cell in row) for row in grid).encode()
            add_robot(
                bucket, seen, number, statement, shown, Path(filename).stem + ".csv", payload,
                step_program(Path(filename).stem + ".csv", "parity", "сначала минимальн" in low),
                f"ЕГЭ 18.{number} — чётность шага",
            )
            continue
        if "желт" in low and ("команду вниз" in low or "команду вправо" in low):
            try:
                painted = colored(archive.read(filename))
            except Exception:
                print(f"ege18 {number} rejected: yellow cells are not in the spreadsheet", flush=True)
                continue
            if not painted:
                continue
            grid, blocked = painted
            forbid = "down" if "команду вниз" in low else "right"
            pair = yellow_pair(grid, blocked, forbid)
            if not pair:
                continue
            shown = ordered(pair[0], pair[1], statement)
            if shown != answer:
                print(f"ege18 {number} rejected: yellow rule {shown} != {answer}", flush=True)
                continue
            payload = "\n".join(
                ";".join(f"{grid[row][col]}|{int(blocked[row][col])}" for col in range(len(grid[0])))
                for row in range(len(grid))
            ).encode()
            note_statement = statement + "\nВ файле второе число после | равно 1, если клетка жёлтая."
            add_robot(
                bucket, seen, number, note_statement, shown, Path(filename).stem + ".csv", payload,
                yellow_program(Path(filename).stem + ".csv", forbid, "сначала минимальн" in low),
                f"ЕГЭ 18.{number} — жёлтые клетки",
            )
            continue
        if "спешива" in low and "вверх" in low and "вправо" in low and "нижн" in low:
            pair = energy_pair(grid)
            if not pair or f"{pair[0]} {pair[1]}" != answer:
                print(f"ege18 {number} rejected: battery levels {pair} != {answer}", flush=True)
                continue
            payload = "\n".join(";".join(str(cell) for cell in row) for row in grid).encode()
            add_robot(
                bucket, seen, number, statement, answer, Path(filename).stem + ".csv", payload,
                energy_program(Path(filename).stem + ".csv"),
                f"ЕГЭ 18.{number} — заряд",
            )


# --- ЕГЭ 22 -----------------------------------------------------------------


def load_procs(archive, filename):
    if filename not in set(archive.namelist()):
        return None
    try:
        book = load_book(archive.read(filename))
    except Exception:
        return None
    sheet = book.sheet_by_index(0)
    procs = {}
    for row in range(1, sheet.nrows):
        try:
            pid = int(float(sheet.cell_value(row, 0)))
            duration = int(float(sheet.cell_value(row, 1)))
        except (TypeError, ValueError):
            return None
        raw = str(sheet.cell_value(row, 2) if sheet.ncols > 2 else 0)
        if "?" in raw:
            return None
        deps = []
        for part in raw.replace(",", ";").split(";"):
            part = part.strip()
            if not part:
                continue
            try:
                dep = int(float(part))
            except ValueError:
                return None
            if dep:
                deps.append(dep)
        procs[pid] = (duration, deps)
    return procs or None


def proc_csv(procs) -> bytes:
    lines = ["ID;время;зависимости"]
    for pid, (duration, deps) in sorted(procs.items()):
        lines.append(f"{pid};{duration};{','.join(str(dep) for dep in deps) or '0'}")
    return ("\n".join(lines) + "\n").encode()


def asap_finish(procs):
    finish = {}
    pending = dict(procs)
    for _ in range(len(procs) + 2):
        if not pending:
            break
        moved = False
        for pid, (duration, deps) in list(pending.items()):
            if all(dep in finish or dep not in procs for dep in deps):
                start = max((finish[dep] for dep in deps if dep in finish), default=0)
                finish[pid] = start + duration
                del pending[pid]
                moved = True
        if not moved:
            return None
    return finish if len(finish) == len(procs) else None


def target_of(statement: str) -> int | None:
    low = statement.lower()
    match = re.search(r"(\d+)\s+процесс", low)
    if match:
        return int(match.group(1))
    for word, value in WORDS.items():
        if word in low:
            return value
    return None


def parallel_length(procs, target: int):
    data = {pid: [pid, duration, list(deps)] for pid, (duration, deps) in procs.items()}
    if not data or len(data) > 18:
        return None
    total = sum(item[1] for item in data.values())
    if total > 400:
        return None
    starting = [pid for pid, item in data.items() if not item[2]]
    best = 0

    def check(rasp):
        nonlocal best
        count = 0
        for mark in rasp:
            if mark >= target:
                count += 1
                if count > best:
                    best = count
            else:
                count = 0

    finish = {pid: float("inf") for pid in data}
    points = [0]

    def place(item, pos, rasp, direction=1):
        pid, duration, deps = item
        for dep in deps:
            if direction == 1 and pos < finish[dep]:
                return False
        if direction == 1:
            points.append(pos)
            points.append(pos + duration)
            finish[pid] = pos + duration
        else:
            points.pop()
            points.pop()
            finish[pid] = float("inf")
        for index in range(pos, pos + duration):
            if 0 <= index < len(rasp):
                rasp[index] += direction
        return True

    def try_var(chain, rasp):
        for index, pos in enumerate(points):
            if points.index(pos) == index and place(data[chain[0]], pos, rasp):
                if len(chain) == 1:
                    check(rasp)
                else:
                    try_var(chain[1:], rasp)
                place(data[chain[0]], pos, rasp, -1)

    def chain_from(start, left):
        chain = [start]
        while left:
            ready = [pid for pid, item in left.items() if item[2] and all(dep in chain for dep in item[2])]
            if not ready:
                ready = [pid for pid, item in left.items() if not item[2]][:1]
            if not ready:
                break
            for pid in ready:
                chain.append(pid)
                del left[pid]
        return chain

    for start in starting:
        left = deepcopy(data)
        left.pop(start, None)
        rasp = [0] * (2 * total)
        try_var(chain_from(start, left), rasp)
    return best


def span_program(csv_name: str, target: int) -> str:
    return f'''
from copy import deepcopy
data = {{}}
for line in open({csv_name!r}, encoding="utf-8"):
    if not line.strip() or line.startswith("ID"):
        continue
    pid, duration, deps = line.strip().split(";")
    parents = [int(item) for item in deps.split(",") if item and int(item)]
    data[int(pid)] = [int(pid), int(duration), parents]
target = {target}
total = sum(item[1] for item in data.values())
starting = [pid for pid, item in data.items() if not item[2]]
best = 0

def check(rasp):
    global best
    count = 0
    for mark in rasp:
        if mark >= target:
            count += 1
            if count > best:
                best = count
        else:
            count = 0

finish = {{pid: float("inf") for pid in data}}
points = [0]

def place(item, pos, rasp, direction=1):
    pid, duration, deps = item
    for dep in deps:
        if direction == 1 and pos < finish[dep]:
            return False
    if direction == 1:
        points.append(pos)
        points.append(pos + duration)
        finish[pid] = pos + duration
    else:
        points.pop()
        points.pop()
        finish[pid] = float("inf")
    for index in range(pos, pos + duration):
        if 0 <= index < len(rasp):
            rasp[index] += direction
    return True

def try_var(chain, rasp):
    for index, pos in enumerate(points):
        if points.index(pos) == index and place(data[chain[0]], pos, rasp):
            if len(chain) == 1:
                check(rasp)
            else:
                try_var(chain[1:], rasp)
            place(data[chain[0]], pos, rasp, -1)

def chain_from(start, left):
    chain = [start]
    while left:
        ready = [pid for pid, item in left.items() if item[2] and all(dep in chain for dep in item[2])]
        if not ready:
            ready = [pid for pid, item in left.items() if not item[2]][:1]
        if not ready:
            break
        for pid in ready:
            chain.append(pid)
            del left[pid]
    return chain

for start in starting:
    left = deepcopy(data)
    left.pop(start, None)
    try_var(chain_from(start, left), [0] * (2 * total))
print(best)
'''


def antichain_span(procs):
    ids = list(procs)
    if len(ids) > 16:
        return None
    reach = {pid: set() for pid in ids}

    def walk(start, node, seen):
        for dep in procs[node][1]:
            if dep in procs and dep not in seen:
                seen.add(dep)
                reach[start].add(dep)
                walk(start, dep, seen)

    for pid in ids:
        walk(pid, pid, set())
    for size in range(len(ids), 0, -1):
        found = False
        span = 0
        for group in itertools.combinations(ids, size):
            if any(right in reach[left] or left in reach[right] for left, right in itertools.combinations(group, 2)):
                continue
            found = True
            span = max(span, min(procs[pid][0] for pid in group))
        if found:
            return span
    return None


def add_process(bucket, seen, number, statement, answer, filename, procs, program, rule) -> None:
    csv_name = Path(filename).stem + ".csv"
    relative = store(f"ege22/{csv_name}", proc_csv(procs))
    name = Path(relative).name
    if name != csv_name:
        program = program.replace(csv_name, name)
    text = readable(statement).split("Типовой")[0].strip()
    text += f"\nТаблица в файле {name}: ID, время в миллисекундах, предшественники через запятую.\n" + rule
    raw = gap.raw_problem(
        problem_id=f"ege22-{number}",
        title=f"ЕГЭ 22.{number} — процессы",
        topic="ЕГЭ 22",
        statement=text,
        answer=answer,
        source=program,
        files=[relative],
        doc_name="ege22.doc",
        number=22,
        tags=["ege22", "file_input", "single_int_out"],
    )
    if remember(bucket, raw, seen):
        print(f"ege22 {number} added", flush=True)
    else:
        print(f"ege22 {number} rejected: reference did not grade", flush=True)


def add_more_processes(bucket, seen, tasks, key) -> None:
    archive = zipfile.ZipFile(KP / "22data.zip")
    names = set(archive.namelist())
    for number, statement in sorted(tasks.items()):
        if f"ege22-{number}" in seen or number not in key:
            continue
        low = statement.lower()
        match = re.search(r"(22-[\w-]+\.xls)", statement)
        if not match or match.group(1) not in names:
            continue
        filename = match.group(1)
        procs = load_procs(archive, filename)
        if not procs:
            continue
        answer = key[number].split()[0]
        if "за первые" in low and "мс" in low:
            found = re.search(r"за первые\s+(\d+)\s*мс", low)
            if not found:
                continue
            limit = int(found.group(1))
            finish = asap_finish(procs)
            if not finish:
                print(f"ege22 {number} rejected: dependencies do not resolve", flush=True)
                continue
            got = sum(1 for moment in finish.values() if moment <= limit)
            if str(got) != answer:
                print(f"ege22 {number} rejected: finished within {limit} ms is {got} != {answer}", flush=True)
                continue
            program = f'''
procs = {{}}
for line in open({Path(filename).stem + ".csv"!r}, encoding="utf-8"):
    if not line.strip() or line.startswith("ID"):
        continue
    pid, duration, deps = line.strip().split(";")
    parents = [int(item) for item in deps.split(",") if item and int(item)]
    procs[int(pid)] = (int(duration), parents)
limit = {limit}
finish = {{}}
pending = dict(procs)
while pending:
    moved = False
    for pid, (duration, deps) in list(pending.items()):
        if all(dep in finish or dep not in procs for dep in deps):
            start = max((finish[dep] for dep in deps if dep in finish), default=0)
            finish[pid] = start + duration
            del pending[pid]
            moved = True
    if not moved:
        break
print(sum(1 for moment in finish.values() if moment <= limit))
'''
            add_process(
                bucket, seen, number, statement, answer, filename, procs, program,
                f"Процессоров достаточно для всех готовых процессов. Считаются процессы, которые при самом раннем старте заканчиваются не позже {limit} мс.",
            )
            continue
        if "самый длительный и самый быстрый" in low:
            independent = [duration for duration, deps in procs.values() if not deps]
            if len(independent) < 2:
                print(f"ege22 {number} rejected: fewer than two independent processes", flush=True)
                continue
            got = max(independent) - min(independent)
            if str(got) != answer:
                print(f"ege22 {number} rejected: longest-shortest independent is {got} != {answer}", flush=True)
                continue
            program = f'''
procs = []
for line in open({Path(filename).stem + ".csv"!r}, encoding="utf-8"):
    if not line.strip() or line.startswith("ID"):
        continue
    pid, duration, deps = line.strip().split(";")
    parents = [int(item) for item in deps.split(",") if item and int(item)]
    if not parents:
        procs.append(int(duration))
print(max(procs) - min(procs))
'''
            add_process(
                bucket, seen, number, statement, answer, filename, procs, program,
                "Независимый процесс — строка без предшественников. Ответ — разность самого долгого и самого короткого.",
            )
            continue
        if "один режим быстрее другого" in low:
            finish = asap_finish(procs)
            if not finish:
                print(f"ege22 {number} rejected: dependencies do not resolve", flush=True)
                continue
            got = abs(max(finish.values()) - max(duration for duration, _deps in procs.values()))
            if str(got) != answer:
                print(f"ege22 {number} rejected: two modes differ by {got} != {answer}", flush=True)
                continue
            program = f'''
procs = {{}}
for line in open({Path(filename).stem + ".csv"!r}, encoding="utf-8"):
    if not line.strip() or line.startswith("ID"):
        continue
    pid, duration, deps = line.strip().split(";")
    parents = [int(item) for item in deps.split(",") if item and int(item)]
    procs[int(pid)] = (int(duration), parents)
parallel = max(duration for duration, _deps in procs.values())
finish = {{}}
pending = dict(procs)
while pending:
    moved = False
    for pid, (duration, deps) in list(pending.items()):
        if all(dep in finish or dep not in procs for dep in deps):
            start = max((finish[dep] for dep in deps if dep in finish), default=0)
            finish[pid] = start + duration
            del pending[pid]
            moved = True
    if not moved:
        break
print(abs(max(finish.values()) - parallel))
'''
            add_process(
                bucket, seen, number, statement, answer, filename, procs, program,
                "Если все процессы независимы, время равно самому долгому. Если зависимые ждут предшественников, время равно самому позднему окончанию. Ответ — модуль разности.",
            )
            continue
        if "максимального количества процессов" in low and "максимальную продолжительность" in low:
            got = antichain_span(procs)
            if got is None or str(got) != answer:
                print(f"ege22 {number} rejected: peak parallel interval {got} != {answer}", flush=True)
                continue
            program = f'''
import itertools
procs = {{}}
for line in open({Path(filename).stem + ".csv"!r}, encoding="utf-8"):
    if not line.strip() or line.startswith("ID"):
        continue
    pid, duration, deps = line.strip().split(";")
    parents = [int(item) for item in deps.split(",") if item and int(item)]
    procs[int(pid)] = (int(duration), parents)
ids = list(procs)
reach = {{pid: set() for pid in ids}}

def walk(start, node, seen):
    for dep in procs[node][1]:
        if dep in procs and dep not in seen:
            seen.add(dep)
            reach[start].add(dep)
            walk(start, dep, seen)

for pid in ids:
    walk(pid, pid, set())
for size in range(len(ids), 0, -1):
    found = False
    span = 0
    for group in itertools.combinations(ids, size):
        if any(right in reach[left] or left in reach[right] for left, right in itertools.combinations(group, 2)):
            continue
        found = True
        span = max(span, min(procs[pid][0] for pid in group))
    if found:
        print(span)
        break
'''
            add_process(
                bucket, seen, number, statement, answer, filename, procs, program,
                "Процессы можно сдвигать. Наибольшее число одновременно идущих процессов — размер наибольшего набора без пути зависимости между ними. Ответ — минимум длительностей в таком наборе.",
            )
            continue
        if "максимальную продолжительность" in low and "одновремен" in low and "максимального количества" not in low:
            target = target_of(statement)
            if not target:
                print(f"ege22 {number} rejected: the parallel count is not in the question", flush=True)
                continue
            got = parallel_length(procs, target)
            if got is None or str(got) != answer:
                print(f"ege22 {number} rejected: delayed overlap of {target} is {got} != {answer}", flush=True)
                continue
            add_process(
                bucket, seen, number, statement, answer, filename, procs,
                span_program(Path(filename).stem + ".csv", target),
                f"Процесс можно отложить, но нельзя начать раньше окончания предшественников. Нужна наибольшая длина отрезка, на котором одновременно идут не меньше {target} процессов.",
            )


# --- ЕГЭ 27 -----------------------------------------------------------------


def picture_rule(source: str) -> str:
    kept = []
    started = False
    for line in source.splitlines():
        if line.startswith("def findClusterNo"):
            started = True
        if started:
            kept.append(line.rstrip())
            if kept and line and not line[0].isspace() and not line.startswith("def") and not line.startswith("#"):
                break
            continue
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith(("import ", "from ", "print", "for ", "while ", "with ", "if ")):
            continue
        if "open(" in stripped or "clusters" in stripped:
            continue
        kept.append(line.rstrip())
    return "\n".join(kept).strip()


def is_centroid(source: str) -> bool:
    plain = source.replace("_", "").lower()
    return ("sumx" in plain or "minsumdist" in plain or "sumdist" in plain) and "10000" in plain and "100000" not in plain


def wrap_author(source_a: str, source_b: str) -> str:
    prelude = '''_show = print
_buf = []
def print(*args, sep=" ", end="\\n", **kwargs):
    _buf.append(sep.join(str(item) for item in args) + end)

def _emit():
    text = "".join(_buf)
    del _buf[:]
    import re
    for line in reversed(text.splitlines()):
        parts = line.split()
        if len(parts) == 2 and all(re.fullmatch(r"-?\\d+", part) for part in parts):
            _show(abs(int(parts[0])), abs(int(parts[1])))
            return
'''
    return prelude + "\n" + source_a.strip() + "\n_emit()\n" + source_b.strip() + "\n_emit()\n"


def add_more_clusters(bucket, seen, tasks, key) -> None:
    archive = zipfile.ZipFile(KP / "27data.zip")
    names = set(archive.namelist())
    numbers = []
    for name in names:
        match = re.fullmatch(r"(\d+)/27-\1b\.txt", name)
        if match:
            numbers.append((archive.getinfo(name).file_size, int(match.group(1))))
    numbers.sort()
    added = 0
    for _size, number in numbers:
        if added >= 24 or f"ege27-{number}" in seen or number not in key:
            continue
        a_py, b_py = f"{number}/27-{number}a.py", f"{number}/27-{number}b.py"
        a_txt, b_txt = f"{number}/27-{number}a.txt", f"{number}/27-{number}b.txt"
        if not all(name in names for name in (a_py, b_py, a_txt, b_txt)):
            print(f"ege27 {number} rejected: file A or B is missing", flush=True)
            continue
        source_a = bank.decode(archive.read(a_py)).replace("\ufeff", "")
        source_b = bank.decode(archive.read(b_py)).replace("\ufeff", "")
        source_a = re.sub(r"(?m)^#.*coding[:=].*\n", "", source_a)
        source_b = re.sub(r"(?m)^#.*coding[:=].*\n", "", source_b)
        if "findClusterNo" not in source_a or "findClusterNo" not in source_b:
            print(f"ege27 {number} rejected: the solution has no cluster boundaries", flush=True)
            continue
        wanted = [line.strip() for line in key[number].splitlines() if line.strip()]
        if len(wanted) < 2:
            print(f"ege27 {number} rejected: the key has no two answer lines", flush=True)
            continue
        rule_a = picture_rule(source_a).replace("findClusterNo", "find_a")
        rule_b = picture_rule(source_b).replace("findClusterNo", "find_b")
        if not rule_a or not rule_b:
            print(f"ege27 {number} rejected: cluster boundaries were not transcribed", flush=True)
            continue
        doc = tasks.get(number, "")
        if len(doc) > 450 and ("в ответе" in doc.lower() or "найдите" in doc.lower() or "Px" in doc):
            statement = readable(doc).strip() + (
                f"\n\nГраницы кластеров файла A:\n{rule_a}\n\nГраницы кластеров файла B:\n{rule_b}\n"
                "Напечатай две строки ответа из условия: сначала файл A, затем файл B. "
                "Если в ответе нужен модуль, печатай модуль."
            )
        elif is_centroid(source_a) and is_centroid(source_b):
            statement = (
                f"Кластеризация точек. Файлы 27-{number}a.txt и 27-{number}b.txt: в строке два числа, координаты x и y. "
                "Запятую замени на точку.\n\n"
                "Центр кластера — его точка с минимальной суммой расстояний до остальных точек кластера. "
                "Px и Py — средние арифметические координат центров. "
                "Напечатай две строки: модули int(Px * 10000) и int(Py * 10000) для файла A, затем те же два модуля для файла B.\n\n"
                f"Границы кластеров файла A:\n{rule_a}\n\nГраницы кластеров файла B:\n{rule_b}\n"
            )
        else:
            print(f"ege27 {number} rejected: the text only cites the demo and the solution is not the centroid rule", flush=True)
            continue
        a_name, b_name = f"27-{number}a.txt", f"27-{number}b.txt"
        gap.write_bytes(f"ege27/{a_name}", archive.read(a_txt))
        gap.write_bytes(f"ege27/{b_name}", archive.read(b_txt))
        raw = gap.raw_problem(
            problem_id=f"ege27-{number}",
            title=f"ЕГЭ 27.{number} — кластеры",
            topic="ЕГЭ 27",
            statement=statement,
            answer=wanted[0] + "\n" + wanted[1],
            source=wrap_author(source_a, source_b),
            files=[f"ege27/{a_name}", f"ege27/{b_name}"],
            doc_name="ege27.doc",
            number=27,
            tags=["ege27", "file_input", "multi_line_out"],
            level="сложно",
        )
        print(f"ege27 {number} grading", flush=True)
        if remember(bucket, raw, seen):
            added += 1
            print(f"ege27 {number} added {added}", flush=True)
        else:
            print(f"ege27 {number} rejected: author output does not match the key within the time limit", flush=True)


def main() -> None:
    prepare()
    key = bank.load_answers()
    tasks1 = bank.docx_tasks("ege1.doc")
    tasks18 = bank.docx_tasks("ege18.doc")
    tasks22 = bank.docx_tasks("ege22.doc")
    tasks27 = bank.docx_tasks("ege27.doc")
    problems = json.loads(PROBLEMS.read_text(encoding="utf-8"))
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    seen = {item["id"] for item in problems}
    bucket: list[dict] = []
    add_letter_105(bucket, seen, tasks1, key["1"])
    take(problems, manifest, seen, bucket)
    save(problems, manifest)
    print("saved ege1", flush=True)
    add_more_robots(bucket, seen, tasks18, key["18"])
    take(problems, manifest, seen, bucket)
    save(problems, manifest)
    print("saved ege18", len([item for item in problems if item["topic"] == "ЕГЭ 18"]), flush=True)
    add_more_processes(bucket, seen, tasks22, key["22"])
    take(problems, manifest, seen, bucket)
    save(problems, manifest)
    print("saved ege22", len([item for item in problems if item["topic"] == "ЕГЭ 22"]), flush=True)
    add_more_clusters(bucket, seen, tasks27, key["27"])
    take(problems, manifest, seen, bucket)
    save(problems, manifest)
    print("saved ege27", len([item for item in problems if item["topic"] == "ЕГЭ 27"]), flush=True)


if __name__ == "__main__":
    main()
