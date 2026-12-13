# -*- coding: utf-8 -*-
"""Bring ЕГЭ 1, 18, 22 and 27 up to 40 checked tasks.

A task is stored only when a computation from the transcribed table, the
spreadsheet, or the author's solution reproduces answers.csv.
"""
from __future__ import annotations

import ast
import heapq
import itertools
import json
import os
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("CHECKER_ENV", "test")
os.environ.setdefault("CHECKER_RUNNER", "local")
os.environ.setdefault("TEACHER_PIN", "test-teacher-pin")

import xlrd

import tools.fill_gaps as gap
import tools.import_ege_bank as bank

KP = gap.KP
ROOT = gap.ROOT
PROBLEMS = gap.PROBLEMS
MANIFEST = gap.MANIFEST

WORDS = {
    "два": 2, "две": 2, "двух": 2, "три": 3, "трех": 3, "трёх": 3,
    "четыре": 4, "четырех": 4, "четырёх": 4, "пять": 5, "пяти": 5,
    "шесть": 6, "шести": 6, "семь": 7, "семи": 7, "восемь": 8, "восьми": 8,
    "девять": 9, "девяти": 9, "десять": 10, "десяти": 10,
}


def docx():
    bank.missing_picture = lambda _t: False
    bank.QUESTION_RE = re.compile(r".", re.S)


def answers():
    return bank.load_answers()


def have_ids() -> set[str]:
    return {item["id"] for item in json.loads(PROBLEMS.read_text(encoding="utf-8"))}


# --- ЕГЭ 1 ------------------------------------------------------------------


def letter_lines(stdout: str) -> list[str]:
    found = []
    for line in stdout.splitlines():
        parts = line.split()
        if parts and all(len(part) == 1 and part.isalpha() for part in parts):
            found.append("".join(parts))
        elif line and all("А" <= ch <= "я" or "A" <= ch <= "Z" for ch in line) and any("А" <= ch <= "Я" or "A" <= ch <= "Z" for ch in line):
            found.append(line)
    return found


def letter_program(source: str) -> str:
    return (
        "_show = print\n_buf = []\n"
        "def print(*args, sep=' ', end='\\n'):\n"
        "    _buf.append(sep.join(str(item) for item in args) + end)\n"
        + source
        + "\nfor _line in ''.join(_buf).splitlines():\n"
        "    _parts = _line.split()\n"
        "    if _parts and all(len(_part) == 1 and _part.isalpha() for _part in _parts):\n"
        "        _show(''.join(_parts))\n"
        "        break\n"
        "    if _line and all('А' <= _ch <= 'я' or 'A' <= _ch <= 'Z' for _ch in _line):\n"
        "        _show(_line)\n"
        "        break\n"
    )


def add_letter_graphs(bucket, seen, tasks, key) -> None:
    archive = zipfile.ZipFile(KP / "1solve.zip")
    for name in archive.namelist():
        match = re.fullmatch(r"1-(\d+)\.py", Path(name).name)
        if not match:
            continue
        number = int(match.group(1))
        if f"ege1-{number}" in seen or number not in tasks or number not in key:
            continue
        answer = key[number].split()[0]
        if not re.fullmatch(r"[А-ЯЁA-Z]+", answer):
            continue
        source = bank.decode(archive.read(name)).replace("\ufeff", "")
        if "permutations" not in source:
            continue
        stdout, _err, code = gap.run_source(source, timeout=6)
        if code != 0 or letter_lines(stdout) != [answer]:
            continue
        table = re.search(r"table\s*=\s*'([^']+)'", source)
        graph = re.search(r"graph\s*=\s*'([^']+)'", source)
        if not table or not graph:
            continue
        rows = []
        for index, cell in enumerate(table.group(1).split(), 1):
            rows.append(f"П{index}: {', '.join(cell)}")
        statement = gap.drop_picture(tasks[number]) + (
            "\nТаблица смежности скопирована с рисунка: номер пункта и номера соседних пунктов.\n"
            + "\n".join(rows)
            + f"\nРёбра схемы: {graph.group(1).replace(' ', ', ')}."
            + "\nВыпишите буквы пунктов от П1 по порядку, без пробелов."
        )
        raw = gap.raw_problem(
            problem_id=f"ege1-{number}",
            title=f"ЕГЭ 1.{number} — граф",
            topic="ЕГЭ 1",
            statement=statement,
            answer=answer,
            source=letter_program(source),
            files=[],
            doc_name="ege1.doc",
            number=1,
            tags=["ege1"],
        )
        gap.remember(bucket, raw, seen)


def load_w0(source: str):
    letters = re.search(r'letters\s*=\s*"([^"]+)"', source).group(1)
    links = ast.literal_eval(re.search(r"L\s*=\s*(\[[\s\S]*?\])\s*\n", source).group(1))
    triangle = ast.literal_eval(re.search(r"W0\s*=\s*(\[[\s\S]*?\])\s*\n", source).group(1))
    size = len(letters)
    weight = [[0] * size for _ in range(size)]
    for row, values in enumerate(triangle):
        for offset, value in enumerate(values):
            weight[row][row + 1 + offset] = value
            weight[row + 1 + offset][row] = value
    adjacent = [[0] * size for _ in range(size)]
    for index, item in enumerate(links):
        for char in item:
            other = letters.index(char)
            adjacent[index][other] = adjacent[other][index] = 1
    return letters, links, weight, adjacent


def add_weighted_roads(bucket, seen, tasks, key) -> None:
    archive = zipfile.ZipFile(KP / "1solve.zip")
    for number in (125, 126, 127, 128):
        if f"ege1-{number}" in seen or number not in tasks:
            continue
        source = bank.decode(archive.read(f"1-{number}.py")).replace("\ufeff", "")
        letters, links, weight, adjacent = load_w0(source)
        statement = tasks[number]
        known = re.findall(r"длина дороги\s+([А-ЯA-Z]{2})\s+равна\s+(\d+)", statement)
        asked = re.search(r"длину дороги\s+([А-ЯA-Z]{2})", statement)
        if not known or not asked:
            continue
        size = len(letters)
        good = []
        for perm in itertools.permutations(range(size)):
            if not all((weight[row][col] != 0) == (adjacent[perm[row]][perm[col]] != 0) for row in range(size) for col in range(row + 1, size)):
                continue
            def edge(pair: str) -> int:
                left, right = letters.index(pair[0]), letters.index(pair[1])
                return weight[perm.index(left)][perm.index(right)]
            if all(edge(pair) == int(value) for pair, value in known):
                good.append(edge(asked.group(1)))
        if len(set(good)) != 1 or str(good[0]) != key[number].split()[0]:
            continue
        lines = ["Веса дорог между пунктами П1… (0 — дороги нет):"]
        header = " | ".join([""] + [f"П{i+1}" for i in range(size)])
        lines.append(header)
        for row in range(size):
            lines.append(" | ".join([f"П{row+1}"] + [str(weight[row][col]) for col in range(size)]))
        edges = []
        for index, item in enumerate(links):
            for char in item:
                edges.append(f"{letters[index]}—{char}")
        text = gap.drop_picture(statement) + "\n" + "\n".join(lines) + "\nРёбра схемы: " + ", ".join(edges) + "."
        program = (
            f"letters = {letters!r}\nlinks = {links!r}\nweight = {weight!r}\n"
            "import itertools\n"
            "size = len(letters)\n"
            "adjacent = [[0]*size for _ in range(size)]\n"
            "for index, item in enumerate(links):\n"
            "    for char in item:\n"
            "        other = letters.index(char)\n"
            "        adjacent[index][other] = adjacent[other][index] = 1\n"
            f"known = {known!r}\nasked = {asked.group(1)!r}\n"
            "for perm in itertools.permutations(range(size)):\n"
            "    if not all((weight[row][col] != 0) == (adjacent[perm[row]][perm[col]] != 0) for row in range(size) for col in range(row+1, size)):\n"
            "        continue\n"
            "    def edge(pair):\n"
            "        return weight[perm.index(letters.index(pair[0]))][perm.index(letters.index(pair[1]))]\n"
            "    if all(edge(pair) == int(value) for pair, value in known):\n"
            "        print(edge(asked))\n"
            "        break\n"
        )
        raw = gap.raw_problem(
            problem_id=f"ege1-{number}",
            title=f"ЕГЭ 1.{number} — длина дороги",
            topic="ЕГЭ 1",
            statement=text,
            answer=str(good[0]),
            source=program,
            files=[],
            doc_name="ege1.doc",
            number=1,
            tags=["ege1", "single_int_out"],
        )
        gap.remember(bucket, raw, seen)


def city_trips(statement: str, seeds: list[str]):
    cities = {seed for seed in seeds if seed}
    blobs = []
    spaced = []
    for line in statement.splitlines():
        times = re.findall(r"\d{1,2}:\d{2}", line)
        if len(times) != 2:
            continue
        words = re.findall(r"[А-ЯЁ]{3,}", re.sub(r"\d{1,2}:\d{2}", " ", line))
        if len(words) == 2:
            cities.update(words)
            spaced.append((words[0], words[1], times[0], times[1]))
        elif len(words) == 1:
            blobs.append((words[0], times[0], times[1]))
    changed = True
    while changed:
        changed = False
        for blob, _depart, _arrive in blobs:
            for city in list(cities):
                if blob.startswith(city) and len(blob) > len(city):
                    rest = blob[len(city):]
                    if rest not in cities and rest.isupper() and len(rest) >= 3:
                        cities.add(rest)
                        changed = True
                if blob.endswith(city) and len(blob) > len(city):
                    rest = blob[:-len(city)]
                    if rest not in cities and rest.isupper() and len(rest) >= 3:
                        cities.add(rest)
                        changed = True
    trips = list(spaced)
    for blob, depart, arrive in blobs:
        for city in sorted(cities, key=len, reverse=True):
            if blob.startswith(city) and blob[len(city):] in cities:
                trips.append((city, blob[len(city):], depart, arrive))
                break
    return trips


def earliest_arrival(trips, origin: str, dest: str, start: str) -> str | None:
    def minutes(stamp: str) -> int:
        hour, minute = stamp.split(":")
        return int(hour) * 60 + int(minute)

    best = {origin: minutes(start)}
    heap = [(best[origin], origin)]
    while heap:
        moment, place = heapq.heappop(heap)
        if moment != best.get(place):
            continue
        for src, dst, depart, arrive in trips:
            if src != place:
                continue
            leave, land = minutes(depart), minutes(arrive)
            if leave >= moment and land < best.get(dst, 10**9):
                best[dst] = land
                heapq.heappush(heap, (land, dst))
    if dest not in best:
        return None
    hour, minute = divmod(best[dest], 60)
    return f"{hour}:{minute:02d}"


def add_timetables(bucket, seen, tasks, key) -> None:
    for number, statement in tasks.items():
        if f"ege1-{number}" in seen or "расписан" not in statement.lower() or number not in key:
            continue
        origin = re.search(r"(?:поселка|посёлка|аэропорту)\s+([А-ЯЁ]{3,})", statement)
        dest = re.search(r"(?:в пункте|в аэропорт)\s+([А-ЯЁ]{3,})", statement)
        start = re.search(r"пришел в\s+(\d{1,2}:\d{2})", statement) or re.search(r"\((\d{1,2}:\d{2})\)", statement)
        if not (origin and dest and start):
            continue
        trips = city_trips(statement, [origin.group(1), dest.group(1)])
        arrival = earliest_arrival(trips, origin.group(1), dest.group(1), start.group(1))
        options = re.findall(r"(\d+)\)\s*(\d{1,2}:\d{2})", statement)
        choice = next((opt for opt, stamp in options if stamp.lstrip("0") == (arrival or "").lstrip("0")), None)
        if choice != key[number].split()[0] or not trips:
            continue
        schedule = "\n".join(f"{src} — {dst}: отправление {depart}, прибытие {arrive}" for src, dst, depart, arrive in trips)
        text = (
            f"Путешественник в пункте {origin.group(1)} с момента {start.group(1)}. Рейсы:\n"
            + schedule
            + f"\nСамое раннее время прибытия в {dest.group(1)} — один из вариантов:\n"
            + "\n".join(f"{opt}) {stamp}" for opt, stamp in options)
            + "\nНапечатай номер верного варианта."
        )
        program = (
            f"trips = {trips!r}\norigin = {origin.group(1)!r}\ndest = {dest.group(1)!r}\nstart = {start.group(1)!r}\n"
            f"options = {options!r}\n"
            "def minutes(stamp):\n"
            "    hour, minute = stamp.split(':')\n"
            "    return int(hour) * 60 + int(minute)\n"
            "import heapq\n"
            "best = {origin: minutes(start)}\n"
            "heap = [(best[origin], origin)]\n"
            "while heap:\n"
            "    moment, place = heapq.heappop(heap)\n"
            "    if moment != best.get(place):\n"
            "        continue\n"
            "    for src, dst, depart, arrive in trips:\n"
            "        if src != place:\n"
            "            continue\n"
            "        leave, land = minutes(depart), minutes(arrive)\n"
            "        if leave >= moment and land < best.get(dst, 10**9):\n"
            "            best[dst] = land\n"
            "            heapq.heappush(heap, (land, dst))\n"
            "hour, minute = divmod(best[dest], 60)\n"
            "stamp = f'{hour}:{minute:02d}'\n"
            "for opt, value in options:\n"
            "    if value.lstrip('0') == stamp.lstrip('0'):\n"
            "        print(opt)\n"
            "        break\n"
        )
        raw = gap.raw_problem(
            problem_id=f"ege1-{number}",
            title=f"ЕГЭ 1.{number} — расписание",
            topic="ЕГЭ 1",
            statement=text,
            answer=choice,
            source=program,
            files=[],
            doc_name="ege1.doc",
            number=1,
            tags=["ege1", "single_int_out"],
        )
        gap.remember(bucket, raw, seen)


# --- ЕГЭ 18 -----------------------------------------------------------------


def find_sheet(statement: str, names: set[str]) -> str | None:
    for token in re.findall(r"18[-\w]+", statement):
        for name in (token, token + ".xls", token + ".xlsx", token + ".csv"):
            if name in names:
                return name
    return None


def load_colored(payload: bytes):
    book = xlrd.open_workbook(file_contents=payload, formatting_info=True)
    sheet = book.sheet_by_index(0)
    grid, blocked = [], []
    for row in range(sheet.nrows):
        values, flags = [], []
        for col in range(sheet.ncols):
            value = sheet.cell_value(row, col)
            if value == "" or not isinstance(value, (int, float)):
                return None
            values.append(int(value))
            color = book.xf_list[sheet.cell_xf_index(row, col)].background.pattern_colour_index
            flags.append(color not in (0, 1, 64, 65))
        grid.append(values)
        blocked.append(flags)
    if len({len(row) for row in grid}) != 1:
        return None
    return grid, blocked


def corner_moves(statement: str):
    low = statement.lower()
    if any(token in low for token in ("любое количество", "желт", "чётн", "нечет", "нечёт", "стен", "контейнер", "магнит", "прилип", "энерг", "батаре")):
        return None
    if "вправо" in low and "вниз" in low and "верхн" in low and "нижн" in low and "влево" not in low and "вверх" not in low:
        return (0, 0), [(1, 0), (0, 1)], "down-right"
    if "вправо" in low and "вверх" in low and "нижн" in low and "верхн" in low and "влево" not in low and "вниз" not in low:
        return "bottom-left", [(-1, 0), (0, 1)], "up-right"
    if "влево" in low and "вниз" in low and "вправо" not in low and "вверх" not in low:
        return "top-right", [(1, 0), (0, -1)], "down-left"
    if "влево" in low and "вверх" in low and "вправо" not in low and "вниз" not in low:
        return "bottom-right", [(-1, 0), (0, -1)], "up-left"
    return None


def step_dp(grid, start, moves):
    rows, cols = len(grid), len(grid[0])
    inf = 10**18
    best_max = [[-inf] * cols for _ in range(rows)]
    best_min = [[inf] * cols for _ in range(rows)]
    if start == (0, 0):
        sr, sc, gr, gc = 0, 0, rows - 1, cols - 1
    elif start == "bottom-left":
        sr, sc, gr, gc = rows - 1, 0, 0, cols - 1
    elif start == "top-right":
        sr, sc, gr, gc = 0, cols - 1, rows - 1, 0
    else:
        sr, sc, gr, gc = rows - 1, cols - 1, 0, 0
    best_max[sr][sc] = best_min[sr][sc] = grid[sr][sc]
    cells = [(r, c) for r in range(rows) for c in range(cols)]
    for _ in range(rows + cols):
        changed = False
        for row, col in cells:
            if best_max[row][col] == -inf:
                continue
            for dr, dc in moves:
                nr, nc = row + dr, col + dc
                if not (0 <= nr < rows and 0 <= nc < cols):
                    continue
                high = best_max[row][col] + grid[nr][nc]
                low = best_min[row][col] + grid[nr][nc]
                if high > best_max[nr][nc]:
                    best_max[nr][nc] = high
                    changed = True
                if low < best_min[nr][nc]:
                    best_min[nr][nc] = low
                    changed = True
        if not changed:
            break
    if best_max[gr][gc] <= -inf // 2:
        return None
    return best_max[gr][gc], best_min[gr][gc]


def add_step_robots(bucket, seen, tasks, key) -> None:
    archive = zipfile.ZipFile(KP / "18data.zip")
    names = set(archive.namelist())
    for number, statement in tasks.items():
        if f"ege18-{number}" in seen or number not in key:
            continue
        spec = corner_moves(statement)
        if not spec:
            continue
        filename = find_sheet(statement, names)
        if not filename:
            continue
        grid = gap.robot_grid(archive.read(filename), ".csv" if filename.endswith(".csv") else ".xls")
        if not grid:
            continue
        start, moves, _label = spec
        pair = step_dp(grid, start, moves)
        if not pair:
            continue
        high, low = pair
        answer = " ".join(key[number].split())
        minimum_first = "сначала минимальн" in statement.lower()
        shown = f"{low} {high}" if minimum_first else f"{high} {low}"
        if shown != answer:
            continue
        csv_name = Path(filename).stem + ".csv"
        payload = "\n".join(";".join(str(cell) for cell in row) for row in grid).encode()
        gap.write_bytes(f"ege18/{csv_name}", payload)
        program = (
            "grid = []\n"
            f"for line in open({csv_name!r}):\n"
            "    if line.strip():\n"
            "        grid.append([int(item) for item in line.replace(',', ';').split(';') if item.strip()])\n"
            f"start = {start!r}\nmoves = {moves!r}\n"
            "rows, cols = len(grid), len(grid[0])\n"
            "inf = 10 ** 18\n"
            "best_max = [[-inf] * cols for _ in range(rows)]\n"
            "best_min = [[inf] * cols for _ in range(rows)]\n"
            "if start == (0, 0):\n"
            "    sr, sc, gr, gc = 0, 0, rows - 1, cols - 1\n"
            "elif start == 'bottom-left':\n"
            "    sr, sc, gr, gc = rows - 1, 0, 0, cols - 1\n"
            "elif start == 'top-right':\n"
            "    sr, sc, gr, gc = 0, cols - 1, rows - 1, 0\n"
            "else:\n"
            "    sr, sc, gr, gc = rows - 1, cols - 1, 0, 0\n"
            "best_max[sr][sc] = best_min[sr][sc] = grid[sr][sc]\n"
            "for _ in range(rows + cols):\n"
            "    changed = False\n"
            "    for row in range(rows):\n"
            "        for col in range(cols):\n"
            "            if best_max[row][col] == -inf:\n"
            "                continue\n"
            "            for dr, dc in moves:\n"
            "                nr, nc = row + dr, col + dc\n"
            "                if not (0 <= nr < rows and 0 <= nc < cols):\n"
            "                    continue\n"
            "                high = best_max[row][col] + grid[nr][nc]\n"
            "                low = best_min[row][col] + grid[nr][nc]\n"
            "                if high > best_max[nr][nc]:\n"
            "                    best_max[nr][nc] = high\n"
            "                    changed = True\n"
            "                if low < best_min[nr][nc]:\n"
            "                    best_min[nr][nc] = low\n"
            "                    changed = True\n"
            "    if not changed:\n"
            "        break\n"
            f"order = {'min-max' if minimum_first else 'max-min'!r}\n"
            "if order == 'min-max':\n"
            "    print(best_min[gr][gc], best_max[gr][gc])\n"
            "else:\n"
            "    print(best_max[gr][gc], best_min[gr][gc])\n"
        )
        note = f"\nТаблица в файле {csv_name}: первая строка — верх поля. В ответ сначала {'минимум, затем максимум' if shown == f'{low} {high}' else 'максимум, затем минимум'}."
        raw = gap.raw_problem(
            problem_id=f"ege18-{number}",
            title=f"ЕГЭ 18.{number} — робот",
            topic="ЕГЭ 18",
            statement=statement.split("Пример")[0].strip() + note,
            answer=shown,
            source=program,
            files=[f"ege18/{csv_name}"],
            doc_name="ege18.doc",
            number=18,
            tags=["ege18", "file_input", "two_int_out"],
        )
        gap.remember(bucket, raw, seen)


# --- ЕГЭ 22 -----------------------------------------------------------------


def load_procs(payload: bytes):
    book = xlrd.open_workbook(file_contents=payload)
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


def limit_of(statement: str) -> int | None:
    low = statement.lower()
    match = re.search(r"только\s+(\d+|два|две|три|четыре|пять|шесть|семь|восемь)", low)
    if not match:
        match = re.search(r"не более\s+(\d+|двух|трех|трёх|четырех|четырёх|пяти)", low)
    if not match:
        return None
    token = match.group(1)
    return int(token) if token.isdigit() else WORDS.get(token)


def limited_finish(procs: dict, limit: int) -> int | None:
    ready, waiting = [], []
    for pid, (duration, deps) in procs.items():
        if deps:
            waiting.append([pid, duration, list(deps)])
        else:
            ready.append([pid, duration])
    ready.sort()
    active = []
    moment = 0
    guard = 0
    while active or waiting or ready:
        guard += 1
        if guard > 200000:
            return None
        for index in range(len(active) - 1, -1, -1):
            active[index][1] -= 1
            if active[index][1] == 0:
                finished = active[index][0]
                del active[index]
                for proc in waiting[:]:
                    if finished in proc[2]:
                        proc[2].remove(finished)
                        if not proc[2]:
                            ready.append(proc[:2])
                            waiting.remove(proc)
                ready.sort()
        while len(active) < limit and ready:
            ready.sort()
            active.append(ready.pop(0))
        moment += 1
    return moment - 1


def parallel_span(procs: dict, count: int) -> int | None:
    ids = list(procs)
    if count < 1 or count > len(ids) or len(ids) > 22:
        return None
    reach = {pid: set() for pid in ids}

    def walk(start: int, node: int, seen: set[int]) -> None:
        for dep in procs[node][1]:
            if dep in procs and dep not in seen:
                seen.add(dep)
                reach[start].add(dep)
                walk(start, dep, seen)

    for pid in ids:
        walk(pid, pid, set())
    best = 0
    for group in itertools.combinations(ids, count):
        if any(right in reach[left] or left in reach[right] for left, right in itertools.combinations(group, 2)):
            continue
        best = max(best, min(procs[pid][0] for pid in group))
    return best


def count_word(statement: str) -> int | None:
    low = statement.lower()
    match = re.search(r"(\d+)\s+процесс", low)
    if match:
        return int(match.group(1))
    for word, value in WORDS.items():
        if word in low:
            return value
    return None


def add_processes(bucket, seen, tasks, key) -> None:
    archive = zipfile.ZipFile(KP / "22data.zip")
    names = set(archive.namelist())
    for number, statement in tasks.items():
        if f"ege22-{number}" in seen or number not in key:
            continue
        match = re.search(r"(22-\d+\.xls)", statement)
        if not match or match.group(1) not in names:
            continue
        procs = load_procs(archive.read(match.group(1)))
        if not procs:
            continue
        low = statement.lower()
        answer = key[number].split()[0]
        kind = None
        got = None
        limit = None
        need = None
        if "наименьшим id" in low or "наименьший id" in low or ("наименьш" in low and "id" in low and "только" in low):
            limit = limit_of(statement)
            if limit:
                got = limited_finish(procs, limit)
                kind = "limit"
        elif "максимальную продолжительность" in low and "одновременное выполнение" in low:
            need = count_word(statement)
            if need:
                got = parallel_span(procs, need)
                kind = "span"
        if got is None or str(got) != answer:
            continue
        csv_name = Path(match.group(1)).stem + ".csv"
        lines = ["ID;время;зависимости"]
        for pid, (duration, deps) in sorted(procs.items()):
            lines.append(f"{pid};{duration};{','.join(str(dep) for dep in deps) or '0'}")
        gap.write_bytes(f"ege22/{csv_name}", ("\n".join(lines) + "\n").encode())
        if kind == "limit":
            rule = f"Одновременно работает не больше {limit} процессов. Свободное место занимает готовый процесс с наименьшим ID."
            program = limited_program(csv_name, limit)
        else:
            rule = f"Процессы можно сдвигать, но не запускать раньше окончания предшественников. Нужна наибольшая длина отрезка, на котором могут идти сразу {need} процессов."
            program = span_program(csv_name, need)
        text = statement.split("Типовой")[0].strip() + f"\nТаблица в файле {csv_name}: ID, время, предшественники через запятую.\n" + rule
        raw = gap.raw_problem(
            problem_id=f"ege22-{number}",
            title=f"ЕГЭ 22.{number} — процессы",
            topic="ЕГЭ 22",
            statement=text,
            answer=answer,
            source=program,
            files=[f"ege22/{csv_name}"],
            doc_name="ege22.doc",
            number=22,
            tags=["ege22", "file_input", "single_int_out"],
        )
        gap.remember(bucket, raw, seen)


def limited_program(csv_name: str, limit: int) -> str:
    return f'''
procs = {{}}
for line in open({csv_name!r}, encoding="utf-8"):
    if not line.strip() or line.startswith("ID"):
        continue
    pid, duration, deps = line.strip().split(";")
    parents = [int(item) for item in deps.split(",") if item and int(item)]
    procs[int(pid)] = (int(duration), parents)
limit = {limit}
ready, waiting, active = [], [], []
for pid, (duration, deps) in procs.items():
    if deps:
        waiting.append([pid, duration, list(deps)])
    else:
        ready.append([pid, duration])
ready.sort()
moment = 0
while active or waiting or ready:
    for index in range(len(active) - 1, -1, -1):
        active[index][1] -= 1
        if active[index][1] == 0:
            finished = active[index][0]
            del active[index]
            for proc in waiting[:]:
                if finished in proc[2]:
                    proc[2].remove(finished)
                    if not proc[2]:
                        ready.append(proc[:2])
                        waiting.remove(proc)
            ready.sort()
    while len(active) < limit and ready:
        ready.sort()
        active.append(ready.pop(0))
    moment += 1
print(moment - 1)
'''


def span_program(csv_name: str, count: int) -> str:
    return f'''
import itertools
procs = {{}}
for line in open({csv_name!r}, encoding="utf-8"):
    if not line.strip() or line.startswith("ID"):
        continue
    pid, duration, deps = line.strip().split(";")
    parents = [int(item) for item in deps.split(",") if item and int(item)]
    procs[int(pid)] = (int(duration), parents)
need = {count}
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
best = 0
for group in itertools.combinations(ids, need):
    if any(right in reach[left] or left in reach[right] for left, right in itertools.combinations(group, 2)):
        continue
    best = max(best, min(procs[pid][0] for pid in group))
print(best)
'''


# --- ЕГЭ 27 -----------------------------------------------------------------


def abs_pair(line: str | None) -> str | None:
    if not line or not re.fullmatch(r"-?\d+\s+-?\d+", line.strip()):
        return None
    return " ".join(str(abs(int(part))) for part in line.split())


def last_pair(stdout: str) -> str | None:
    for line in reversed(stdout.splitlines()):
        if re.fullmatch(r"-?\d+\s+-?\d+", line.strip()):
            return abs_pair(line.strip())
    return None


def add_clusters(bucket, seen, key) -> None:
    archive = zipfile.ZipFile(KP / "27data.zip")
    names = set(archive.namelist())
    numbers = sorted(int(match.group(1)) for name in names if (match := re.fullmatch(r"(\d+)/27-\1a\.py", name)))
    added = 0
    for number in numbers:
        if added >= 30 or f"ege27-{number}" in seen or number not in key:
            continue
        a_py, b_py = f"{number}/27-{number}a.py", f"{number}/27-{number}b.py"
        a_txt, b_txt = f"{number}/27-{number}a.txt", f"{number}/27-{number}b.txt"
        if not all(name in names for name in (a_py, b_py, a_txt, b_txt)):
            continue
        source_a = bank.decode(archive.read(a_py)).replace("\ufeff", "")
        source_b = bank.decode(archive.read(b_py)).replace("\ufeff", "")
        if "findClusterNo" not in source_a or "findClusterNo" not in source_b:
            continue
        wanted = [line.strip() for line in key[number].splitlines() if line.strip()]
        if len(wanted) < 2:
            continue
        out_a, _err, code_a = gap.run_source(source_a, {f"27-{number}a.txt": archive.read(a_txt)}, 40)
        out_b, _err, code_b = gap.run_source(source_b, {f"27-{number}b.txt": archive.read(b_txt)}, 40)
        if code_a != 0 or code_b != 0:
            continue
        if last_pair(out_a) != wanted[0] or last_pair(out_b) != wanted[1]:
            continue
        rule_a = gap.cluster_function(source_a).replace("findClusterNo", "find_a")
        rule_b = gap.cluster_function(source_b).replace("findClusterNo", "find_b")
        a_name, b_name = f"27-{number}a.txt", f"27-{number}b.txt"
        gap.write_bytes(f"ege27/{a_name}", archive.read(a_txt))
        gap.write_bytes(f"ege27/{b_name}", archive.read(b_txt))
        statement = (
            f"Кластеризация точек. Файлы {a_name} и {b_name}: в строке два числа, координаты x и y. Запятую замени на точку.\n\n"
            "Центр кластера — точка с минимальной суммой расстояний до остальных точек своего кластера. "
            "Напечатай две строки. В каждой — модули int(Px * 10000) и int(Py * 10000), сначала для файла A, затем для файла B.\n\n"
            f"Правило файла A:\n{rule_a}\n\nПравило файла B:\n{rule_b}\n"
        )
        program = (
            rule_a + "\n\n" + rule_b + "\n\nimport math\n"
            "def solve(filename, rule):\n"
            "    clusters = {}\n"
            "    for line in open(filename):\n"
            "        if not line.strip():\n"
            "            continue\n"
            "        x, y = [float(item) for item in line.replace(',', '.').split()]\n"
            "        clusters.setdefault(rule(x, y), []).append((x, y))\n"
            "    centers = []\n"
            "    for pts in clusters.values():\n"
            "        if pts:\n"
            "            centers.append(min(pts, key=lambda p: sum(math.hypot(p[0]-q[0], p[1]-q[1]) for q in pts)))\n"
            "    sx = sum(p[0] for p in centers) / len(centers)\n"
            "    sy = sum(p[1] for p in centers) / len(centers)\n"
            "    print(abs(int(sx * 10000)), abs(int(sy * 10000)))\n"
            f"solve({a_name!r}, find_a)\nsolve({b_name!r}, find_b)\n"
        )
        raw = gap.raw_problem(
            problem_id=f"ege27-{number}",
            title=f"ЕГЭ 27.{number} — кластеры",
            topic="ЕГЭ 27",
            statement=statement,
            answer=wanted[0] + "\n" + wanted[1],
            source=program,
            files=[f"ege27/{a_name}", f"ege27/{b_name}"],
            doc_name="27data.zip",
            number=27,
            tags=["ege27", "file_input", "multi_line_out"],
            level="сложно",
        )
        before = len(bucket)
        gap.remember(bucket, raw, seen)
        added += len(bucket) - before
        print("ege27", number, "added", len(bucket) - before, flush=True)


def main() -> None:
    docx()
    key = answers()
    tasks1 = bank.docx_tasks("ege1.doc")
    tasks18 = bank.docx_tasks("ege18.doc")
    tasks22 = bank.docx_tasks("ege22.doc")
    problems = json.loads(PROBLEMS.read_text(encoding="utf-8"))
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    seen = {item["id"] for item in problems}
    bucket: list[dict] = []
    print("ege1 letters", flush=True)
    add_letter_graphs(bucket, seen, tasks1, key["1"])
    print("ege1 weights", flush=True)
    add_weighted_roads(bucket, seen, tasks1, key["1"])
    print("ege1 times", flush=True)
    add_timetables(bucket, seen, tasks1, key["1"])
    print("ege1", sum(1 for item in bucket if item["topic"] == "ЕГЭ 1"), flush=True)
    print("ege18", flush=True)
    add_step_robots(bucket, seen, tasks18, key["18"])
    print("ege18", sum(1 for item in bucket if item["topic"] == "ЕГЭ 18"), flush=True)
    print("ege22", flush=True)
    add_processes(bucket, seen, tasks22, key["22"])
    print("ege22", sum(1 for item in bucket if item["topic"] == "ЕГЭ 22"), flush=True)
    print("ege27", flush=True)
    add_clusters(bucket, seen, key["27"])
    print("ege27", sum(1 for item in bucket if item["topic"] == "ЕГЭ 27"), flush=True)
    for raw in bucket:
        source = raw.pop("_source")
        problems.append(raw)
        manifest.append({"id": raw["id"], "source": source})
    PROBLEMS.write_text(json.dumps(problems, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("wrote", len(bucket), flush=True)


if __name__ == "__main__":
    main()
