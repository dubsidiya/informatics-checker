#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Add distinct EGE 18 tasks whose grid can be solved and matches answers.csv."""

from __future__ import annotations

import csv
import io
import json
import re
import sys
import zipfile
from pathlib import Path

import xlrd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import tools.import_ege_bank as imp
from checker.grade import grade_solution
from checker.statement_lines import break_long_lines

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
KP = ROOT / "ege2027kp"
imp.DOCX_DIR = Path("/tmp/poly/lo")
imp.KP = KP
imp.DATA = DATA
NEG = -10**18
POS = 10**18


def filesub(text: str) -> str:
    cleaned = re.sub(r"[\w./\\-]+\.(csv|txt|xls|xlsx|ods)", "FILE", text or "", flags=re.I)
    return re.sub(r"\s+", " ", cleaned).strip().lower()


def load_grid(blob: bytes) -> list[list[int | None]]:
    book = xlrd.open_workbook(file_contents=blob)
    sheet = book.sheet_by_index(0)
    rows: list[list[int | None]] = []
    for r in range(sheet.nrows):
        row: list[int | None] = []
        blank = True
        for c in range(sheet.ncols):
            value = sheet.cell_value(r, c)
            if value == "":
                row.append(None)
                continue
            blank = False
            if isinstance(value, float) and value == int(value):
                row.append(int(value))
            elif isinstance(value, float):
                row.append(value)
            elif isinstance(value, str) and re.fullmatch(r"-?\d+", value.strip()):
                row.append(int(value.strip()))
            else:
                row.append(None)
        if not blank:
            rows.append(row)
    width = max(len(row) for row in rows)
    for row in rows:
        row.extend([None] * (width - len(row)))
    return rows


def column(grid: list[list[int | None]]) -> list[int | float]:
    return [cell for row in grid for cell in row if isinstance(cell, (int, float)) and not isinstance(cell, bool)]


def odd_run(grid: list[list[int | None]]) -> tuple[int, int] | None:
    best = cur = 0
    for value in column(grid):
        if value % 2:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return best, best


def down_right(grid, block) -> tuple[int, int] | None:
    rows, cols = len(grid), len(grid[0])
    best = [[NEG] * cols for _ in range(rows)]
    worst = [[POS] * cols for _ in range(rows)]

    def open_cell(r: int, c: int) -> bool:
        value = grid[r][c]
        return isinstance(value, int) and not block(value)

    if not open_cell(0, 0):
        return None
    best[0][0] = worst[0][0] = grid[0][0]
    for r in range(rows):
        for c in range(cols):
            if (r, c) == (0, 0) or not open_cell(r, c):
                continue
            incoming = []
            for pr, pc in ((r - 1, c), (r, c - 1)):
                if pr >= 0 and pc >= 0 and best[pr][pc] > NEG // 2:
                    incoming.append((best[pr][pc], worst[pr][pc]))
            if not incoming:
                continue
            value = grid[r][c]
            best[r][c] = max(item[0] + value for item in incoming)
            worst[r][c] = min(item[1] + value for item in incoming)
    if best[-1][-1] < NEG // 2:
        return None
    return best[-1][-1], worst[-1][-1]


def south_three(grid) -> tuple[int, int] | None:
    rows, cols = len(grid), len(grid[0])
    best = [[NEG] * cols for _ in range(rows)]
    worst = [[POS] * cols for _ in range(rows)]
    for c in range(cols):
        if isinstance(grid[0][c], int):
            best[0][c] = worst[0][c] = grid[0][c]
    for r in range(1, rows):
        for c in range(cols):
            if not isinstance(grid[r][c], int):
                continue
            incoming = []
            for dc in (-1, 0, 1):
                pc = c + dc
                if 0 <= pc < cols and best[r - 1][pc] > NEG // 2:
                    incoming.append((best[r - 1][pc], worst[r - 1][pc]))
            if not incoming:
                continue
            value = grid[r][c]
            best[r][c] = max(item[0] + value for item in incoming)
            worst[r][c] = min(item[1] + value for item in incoming)
    highs = [best[-1][c] for c in range(cols) if best[-1][c] > NEG // 2]
    lows = [worst[-1][c] for c in range(cols) if worst[-1][c] < POS // 2]
    if not highs:
        return None
    return max(highs), min(lows)


def travel(grid, start, moves) -> tuple[int, int] | None:
    rows, cols = len(grid), len(grid[0])
    sr, sc = start
    best = [[NEG] * cols for _ in range(rows)]
    worst = [[POS] * cols for _ in range(rows)]
    if not isinstance(grid[sr][sc], int):
        return None
    best[sr][sc] = worst[sr][sc] = grid[sr][sc]
    drs = [move[0] for move in moves]
    dcs = [move[1] for move in moves]
    row_order = range(rows) if min(drs) >= 0 else range(rows - 1, -1, -1)
    col_order = range(cols) if min(dcs) >= 0 else range(cols - 1, -1, -1)
    for r in row_order:
        for c in col_order:
            if (r, c) == (sr, sc) or not isinstance(grid[r][c], int):
                continue
            incoming = []
            for dr, dc, factor in moves:
                pr, pc = r - dr, c - dc
                if 0 <= pr < rows and 0 <= pc < cols and best[pr][pc] > NEG // 2:
                    incoming.append((best[pr][pc] + factor * grid[r][c], worst[pr][pc] + factor * grid[r][c]))
            if not incoming:
                continue
            best[r][c] = max(item[0] for item in incoming)
            worst[r][c] = min(item[1] for item in incoming)
    ends = []
    if min(drs) >= 0 and min(dcs) >= 0:
        ends.append((rows - 1, cols - 1))
    elif min(drs) >= 0 and max(dcs) <= 0:
        ends.append((rows - 1, 0))
    elif max(drs) <= 0 and min(dcs) >= 0:
        ends.append((0, cols - 1))
    else:
        ends.append((0, 0))
    er, ec = ends[0]
    if best[er][ec] < NEG // 2:
        return None
    return best[er][ec], worst[er][ec]


def diagonal(grid) -> tuple[int, int] | None:
    rows, cols = len(grid), len(grid[0])
    best = [[NEG] * cols for _ in range(rows)]
    worst = [[POS] * cols for _ in range(rows)]
    if not isinstance(grid[-1][0], int):
        return None
    best[-1][0] = worst[-1][0] = grid[-1][0]
    for r in range(rows - 1, -1, -1):
        for c in range(cols):
            if (r, c) == (rows - 1, 0) or not isinstance(grid[r][c], int):
                continue
            incoming = []
            if r + 1 < rows and best[r + 1][c] > NEG // 2:
                incoming.append((best[r + 1][c] + grid[r][c], worst[r + 1][c] + grid[r][c]))
            if c - 1 >= 0 and best[r][c - 1] > NEG // 2:
                incoming.append((best[r][c - 1] + grid[r][c], worst[r][c - 1] + grid[r][c]))
            if r + 1 < rows and c - 1 >= 0 and best[r + 1][c - 1] > NEG // 2:
                incoming.append((best[r + 1][c - 1] + 2 * grid[r][c], worst[r + 1][c - 1] + 2 * grid[r][c]))
            if not incoming:
                continue
            best[r][c] = max(item[0] for item in incoming)
            worst[r][c] = min(item[1] for item in incoming)
    if best[0][-1] < NEG // 2:
        return None
    return best[0][-1], worst[0][-1]


def rook(grid) -> tuple[int, int] | None:
    rows, cols = len(grid), len(grid[0])
    best = [[NEG] * cols for _ in range(rows)]
    worst = [[POS] * cols for _ in range(rows)]
    if not isinstance(grid[0][-1], int):
        return None
    best[0][-1] = worst[0][-1] = grid[0][-1]
    for r in range(rows):
        for c in range(cols - 1, -1, -1):
            if (r, c) == (0, cols - 1) or not isinstance(grid[r][c], int):
                continue
            highs = []
            lows = []
            for pc in range(c + 1, cols):
                if best[r][pc] > NEG // 2:
                    highs.append(best[r][pc])
                    lows.append(worst[r][pc])
            for pr in range(r):
                if best[pr][c] > NEG // 2:
                    highs.append(best[pr][c])
                    lows.append(worst[pr][c])
            if not highs:
                continue
            best[r][c] = max(highs) + grid[r][c]
            worst[r][c] = min(lows) + grid[r][c]
    if best[-1][0] < NEG // 2:
        return None
    return best[-1][0], worst[-1][0]


def choose(statement: str):
    low = statement.lower().replace("ё", "е")
    more = re.search(r"отличалось от предыдущего не более чем на (\d+)", low)
    if more:
        return f"close:{more.group(1)}"
    less = re.search(r"отличалось от предыдущего не менее чем на (\d+)", low)
    if less:
        return f"far:{less.group(1)}"
    if "количество способов" in low and "влево" in low and "вверх" in low:
        return "ways"
    if "четным" in low and "сумм" in low and "подряд" in low:
        return "even"
    if "возрастающ" in low and "длин" in low and "подпоследовательност" in low:
        return "incrun"
    if "каждое следующее число больше предыдущего" in low and "таблиц" in low:
        return "incpath"
    if "пар" in low and "порядковые номера" in low:
        return "pair"
    if "нечетн" in low and "длин" in low and "подряд" in low:
        return "odd"
    if "ладья" in low and "влево или вниз" in low:
        return "rook"
    if "вправо-вниз" in low and "левой верхней" in low:
        return "diag_dr"
    if "влево-вниз" in low and "правой верхней" in low:
        return "diag_ld"
    if "вправо-вверх" in low or ("диагонали" in low and "удваива" in low):
        return "diag"
    if "север" in low and ("трех" in low or "трёх" in low or "три клет" in low or "одну из трех" in low or "одну из трёх" in low):
        return "south"
    if "вниз или вправо" in low and "левой верхней" in low and "правую нижнюю" in low:
        wall = "стен" in low
        pit = "ям" in low
        if wall and pit:
            return "both"
        if wall:
            return "wall"
        if pit:
            return "pit"
        return "plain"
    return None


def even_sum(grid) -> tuple[int, int] | None:
    best = cur = 0
    for value in column(grid):
        if value % 2 == 0:
            cur += value
            best = max(best, cur)
        else:
            cur = 0
    return int(best), int(best)


def inc_run(grid) -> tuple[int, int] | None:
    values = column(grid)
    if not values:
        return None
    best = cur = 1
    for index in range(1, len(values)):
        if values[index] > values[index - 1]:
            cur += 1
            best = max(best, cur)
        else:
            cur = 1
    return best, best


def band_sum(grid, limit: float, at_most: bool) -> tuple[int, int] | None:
    values = [float(item) for item in column(grid)]
    if not values:
        return None
    best = cur = values[0]
    for index in range(1, len(values)):
        gap = abs(values[index] - values[index - 1])
        ok = gap <= limit + 1e-9 if at_most else gap + 1e-9 >= limit
        if ok:
            cur += values[index]
        else:
            cur = values[index]
        best = max(best, cur)
    import math
    whole = math.floor(best)
    return whole, whole


def ways(grid) -> tuple[int, int] | None:
    rows, cols = len(grid), len(grid[0])
    counts = [[0] * cols for _ in range(rows)]
    if grid[-1][-1] != 1:
        return None
    counts[-1][-1] = 1
    for r in range(rows - 1, -1, -1):
        for c in range(cols - 1, -1, -1):
            if grid[r][c] != 1 or (r, c) == (rows - 1, cols - 1):
                continue
            if c + 1 < cols and grid[r][c + 1] == 1:
                counts[r][c] += counts[r][c + 1]
            if r + 1 < rows and grid[r + 1][c] == 1:
                counts[r][c] += counts[r + 1][c]
    return counts[0][0], counts[0][0]


def inc_path(grid) -> tuple[int, int] | None:
    rows, cols = len(grid), len(grid[0])
    memo: dict[tuple[int, int], int] = {}

    def longest(r: int, c: int) -> int:
        if (r, c) in memo:
            return memo[(r, c)]
        best = 1
        for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nr, nc = r + dr, c + dc
            if 0 <= nr < rows and 0 <= nc < cols and isinstance(grid[nr][nc], int) and grid[nr][nc] > grid[r][c]:
                best = max(best, 1 + longest(nr, nc))
        memo[(r, c)] = best
        return best

    cells = [(r, c) for r in range(rows) for c in range(cols) if isinstance(grid[r][c], int)]
    if not cells:
        return None
    answer = max(longest(r, c) for r, c in cells)
    return answer, answer


def pair_answer(grid, statement: str):
    low = statement.lower().replace("ё", "е")
    window = re.search(r"отличаются не (более|менее) чем на (\d+)", low)
    if not window:
        return None
    at_most = window.group(1) == "более"
    gap = int(window.group(2))
    if "максимальную сумму" in low:
        mode = "max"
        pred = lambda total: True
    elif "минимальную четную" in low:
        mode = "min"
        pred = lambda total: total % 2 == 0
    elif "сумма чисел меньше" in low:
        limit = int(re.search(r"меньше (\d+)", low).group(1))
        mode = "count"
        pred = lambda total, limit=limit: total < limit
    elif "сумма чисел четная" in low:
        mode = "count"
        pred = lambda total: total % 2 == 0
    elif "сумма чисел нечетная" in low:
        mode = "count"
        pred = lambda total: total % 2 == 1
    elif "не включая" in low:
        left, right = map(int, re.search(r"от (\d+) до (\d+)", low).groups())
        mode = "count"
        pred = lambda total, left=left, right=right: left < total < right
    elif "включая" in low:
        left, right = map(int, re.search(r"от (\d+) до (\d+)", low).groups())
        mode = "count"
        pred = lambda total, left=left, right=right: left <= total <= right
    else:
        return None
    values = [int(item) for item in column(grid)]
    best = None
    total_count = 0
    for left_index, left_value in enumerate(values):
        if at_most:
            indexes = range(left_index + 1, min(len(values), left_index + gap + 1))
        else:
            indexes = range(left_index + gap, len(values))
        for right_index in indexes:
            pair_sum = left_value + values[right_index]
            if not pred(pair_sum):
                continue
            total_count += 1
            if best is None or (mode == "max" and pair_sum > best) or (mode == "min" and pair_sum < best):
                best = pair_sum
    answer = total_count if mode == "count" else best
    if answer is None:
        return None
    return answer, answer


def solve(kind: str, grid, statement: str = ""):
    wall = lambda value: isinstance(value, int) and 100 < value < 500
    pit = lambda value: isinstance(value, int) and -400 < value < 0
    if kind == "pair":
        return pair_answer(grid, statement)
    if kind == "odd":
        return odd_run(grid)
    if kind == "even":
        return even_sum(grid)
    if kind == "incrun":
        return inc_run(grid)
    if kind.startswith("close:") or kind.startswith("far:"):
        limit = float(kind.split(":", 1)[1])
        return band_sum(grid, limit, kind.startswith("close:"))
    if kind == "ways":
        return ways(grid)
    if kind == "incpath":
        return inc_path(grid)
    if kind == "rook":
        return rook(grid)
    if kind == "diag":
        return diagonal(grid)
    if kind == "diag_dr":
        return travel(grid, (0, 0), ((1, 0, 1), (0, 1, 1), (1, 1, 2)))
    if kind == "diag_ld":
        return travel(grid, (0, len(grid[0]) - 1), ((1, 0, 1), (0, -1, 1), (1, -1, 2)))
    if kind == "south":
        return south_three(grid)
    if kind == "wall":
        return down_right(grid, wall)
    if kind == "pit":
        return down_right(grid, pit)
    if kind == "both":
        return down_right(grid, lambda value: wall(value) or pit(value))
    if kind == "plain":
        return down_right(grid, lambda value: False)
    return None


def reference(kind: str, filename: str, statement: str = "") -> str:
    name = filename
    if kind == "pair":
        low = statement.lower().replace("ё", "е")
        window = re.search(r"отличаются не (более|менее) чем на (\d+)", low)
        at_most = "True" if window.group(1) == "более" else "False"
        gap = window.group(2)
        if "максимальную сумму" in low:
            mode, extra = "max", "True"
        elif "минимальную четную" in low:
            mode, extra = "min", "total % 2 == 0"
        elif "сумма чисел меньше" in low:
            mode, extra = "count", "total < " + re.search(r"меньше (\d+)", low).group(1)
        elif "сумма чисел четная" in low:
            mode, extra = "count", "total % 2 == 0"
        elif "сумма чисел нечетная" in low:
            mode, extra = "count", "total % 2 == 1"
        elif "не включая" in low:
            left, right = re.search(r"от (\d+) до (\d+)", low).groups()
            mode, extra = "count", f"{left} < total < {right}"
        else:
            left, right = re.search(r"от (\d+) до (\d+)", low).groups()
            mode, extra = "count", f"{left} <= total <= {right}"
        return (
            f"nums = [int(x) for x in open('{name}') if x.strip()]\n"
            f"at_most = {at_most}\n"
            f"gap = {gap}\n"
            "best = None\n"
            "total_count = 0\n"
            "for i, left in enumerate(nums):\n"
            "    indexes = range(i + 1, min(len(nums), i + gap + 1)) if at_most else range(i + gap, len(nums))\n"
            "    for j in indexes:\n"
            "        total = left + nums[j]\n"
            f"        if not ({extra}):\n"
            "            continue\n"
            "        total_count += 1\n"
            f"        if best is None or ({mode!r} == 'max' and total > best) or ({mode!r} == 'min' and total < best):\n"
            "            best = total\n"
            f"print(total_count if {mode!r} == 'count' else best)\n"
        )
    if kind in {"odd", "even", "incrun"} or kind.startswith("close:") or kind.startswith("far:"):
        body = {
            "odd": (
                "best = cur = 0\n"
                "for x in nums:\n"
                "    if int(x) % 2:\n"
                "        cur += 1\n"
                "        best = max(best, cur)\n"
                "    else:\n"
                "        cur = 0\n"
                "print(best)\n"
            ),
            "even": (
                "best = cur = 0\n"
                "for x in nums:\n"
                "    if int(x) % 2 == 0:\n"
                "        cur += x\n"
                "        best = max(best, cur)\n"
                "    else:\n"
                "        cur = 0\n"
                "print(int(best))\n"
            ),
            "incrun": (
                "best = cur = 1\n"
                "for i in range(1, len(nums)):\n"
                "    if nums[i] > nums[i - 1]:\n"
                "        cur += 1\n"
                "        best = max(best, cur)\n"
                "    else:\n"
                "        cur = 1\n"
                "print(best)\n"
            ),
        }
        if kind.startswith("close:") or kind.startswith("far:"):
            limit = kind.split(":", 1)[1]
            op = "<=" if kind.startswith("close:") else ">="
            body = (
                "import math\n"
                "best = cur = nums[0]\n"
                "for i in range(1, len(nums)):\n"
                f"    if abs(nums[i] - nums[i - 1]) {op} {limit}:\n"
                "        cur += nums[i]\n"
                "    else:\n"
                "        cur = nums[i]\n"
                "    best = max(best, cur)\n"
                "print(math.floor(best))\n"
            )
        else:
            body = body[kind]
        cast = "float" if kind.startswith("close:") or kind.startswith("far:") else "int"
        return f"nums = [{cast}(x) for x in open('{name}') if x.strip()]\n" + body
    if kind == "ways":
        return (
            "grid = [list(map(int, line.split(','))) for line in open('" + name + "') if line.strip()]\n"
            "rows, cols = len(grid), len(grid[0])\n"
            "dp = [[0] * cols for _ in range(rows)]\n"
            "dp[-1][-1] = 1\n"
            "for r in range(rows - 1, -1, -1):\n"
            "    for c in range(cols - 1, -1, -1):\n"
            "        if grid[r][c] != 1 or (r, c) == (rows - 1, cols - 1):\n"
            "            continue\n"
            "        if c + 1 < cols and grid[r][c + 1] == 1:\n"
            "            dp[r][c] += dp[r][c + 1]\n"
            "        if r + 1 < rows and grid[r + 1][c] == 1:\n"
            "            dp[r][c] += dp[r + 1][c]\n"
            "print(dp[0][0])\n"
        )
    if kind == "incpath":
        return (
            "grid = [list(map(int, line.split(','))) for line in open('" + name + "') if line.strip()]\n"
            "rows, cols = len(grid), len(grid[0])\n"
            "memo = {}\n"
            "def longest(r, c):\n"
            "    if (r, c) in memo:\n"
            "        return memo[(r, c)]\n"
            "    best = 1\n"
            "    for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):\n"
            "        nr, nc = r + dr, c + dc\n"
            "        if 0 <= nr < rows and 0 <= nc < cols and grid[nr][nc] > grid[r][c]:\n"
            "            best = max(best, 1 + longest(nr, nc))\n"
            "    memo[(r, c)] = best\n"
            "    return best\n"
            "print(max(longest(r, c) for r in range(rows) for c in range(cols)))\n"
        )
    if kind == "odd":
        return (
            f"nums = [int(x) for x in open('{name}') if x.strip()]\n"
            "best = cur = 0\n"
            "for x in nums:\n"
            "    if x % 2:\n"
            "        cur += 1\n"
            "        best = max(best, cur)\n"
            "    else:\n"
            "        cur = 0\n"
            "print(best)\n"
        )
    if kind == "rook":
        return (
            "grid = [list(map(int, line.split(','))) for line in open('" + name + "') if line.strip()]\n"
            "rows, cols = len(grid), len(grid[0])\n"
            "NEG = -10**18\n"
            "best = [[NEG] * cols for _ in range(rows)]\n"
            "worst = [[10**18] * cols for _ in range(rows)]\n"
            "best[0][-1] = worst[0][-1] = grid[0][-1]\n"
            "for r in range(rows):\n"
            "    for c in range(cols - 1, -1, -1):\n"
            "        if r == 0 and c == cols - 1:\n"
            "            continue\n"
            "        highs, lows = [], []\n"
            "        for pc in range(c + 1, cols):\n"
            "            if best[r][pc] > NEG // 2:\n"
            "                highs.append(best[r][pc]); lows.append(worst[r][pc])\n"
            "        for pr in range(r):\n"
            "            if best[pr][c] > NEG // 2:\n"
            "                highs.append(best[pr][c]); lows.append(worst[pr][c])\n"
            "        if highs:\n"
            "            best[r][c] = max(highs) + grid[r][c]\n"
            "            worst[r][c] = min(lows) + grid[r][c]\n"
            "print(best[-1][0], worst[-1][0])\n"
        )
    if kind in {"diag_dr", "diag_ld"}:
        start = "(0, 0)" if kind == "diag_dr" else "(0, cols - 1)"
        moves = "((1, 0, 1), (0, 1, 1), (1, 1, 2))" if kind == "diag_dr" else "((1, 0, 1), (0, -1, 1), (1, -1, 2))"
        end = "(rows - 1, cols - 1)" if kind == "diag_dr" else "(rows - 1, 0)"
        return (
            "grid = [list(map(int, line.split(','))) for line in open('" + name + "') if line.strip()]\n"
            "rows, cols = len(grid), len(grid[0])\n"
            "NEG = -10**18\n"
            "best = [[NEG] * cols for _ in range(rows)]\n"
            "worst = [[10**18] * cols for _ in range(rows)]\n"
            f"sr, sc = {start}\n"
            "best[sr][sc] = worst[sr][sc] = grid[sr][sc]\n"
            f"moves = {moves}\n"
            "drs = [m[0] for m in moves]\n"
            "dcs = [m[1] for m in moves]\n"
            "row_order = range(rows) if min(drs) >= 0 else range(rows - 1, -1, -1)\n"
            "col_order = range(cols) if min(dcs) >= 0 else range(cols - 1, -1, -1)\n"
            "for r in row_order:\n"
            "    for c in col_order:\n"
            "        if (r, c) == (sr, sc):\n"
            "            continue\n"
            "        incoming = []\n"
            "        for dr, dc, factor in moves:\n"
            "            pr, pc = r - dr, c - dc\n"
            "            if 0 <= pr < rows and 0 <= pc < cols and best[pr][pc] > NEG // 2:\n"
            "                incoming.append((best[pr][pc] + factor * grid[r][c], worst[pr][pc] + factor * grid[r][c]))\n"
            "        if incoming:\n"
            "            best[r][c] = max(a for a, b in incoming)\n"
            "            worst[r][c] = min(b for a, b in incoming)\n"
            f"er, ec = {end}\n"
            "print(best[er][ec], worst[er][ec])\n"
        )
    if kind == "diag":
        return (
            "grid = [list(map(int, line.split(','))) for line in open('" + name + "') if line.strip()]\n"
            "rows, cols = len(grid), len(grid[0])\n"
            "NEG = -10**18\n"
            "best = [[NEG] * cols for _ in range(rows)]\n"
            "worst = [[10**18] * cols for _ in range(rows)]\n"
            "best[-1][0] = worst[-1][0] = grid[-1][0]\n"
            "for r in range(rows - 1, -1, -1):\n"
            "    for c in range(cols):\n"
            "        if r == rows - 1 and c == 0:\n"
            "            continue\n"
            "        opts = []\n"
            "        if r + 1 < rows and best[r + 1][c] > NEG // 2:\n"
            "            opts.append((best[r + 1][c] + grid[r][c], worst[r + 1][c] + grid[r][c]))\n"
            "        if c and best[r][c - 1] > NEG // 2:\n"
            "            opts.append((best[r][c - 1] + grid[r][c], worst[r][c - 1] + grid[r][c]))\n"
            "        if r + 1 < rows and c and best[r + 1][c - 1] > NEG // 2:\n"
            "            opts.append((best[r + 1][c - 1] + 2 * grid[r][c], worst[r + 1][c - 1] + 2 * grid[r][c]))\n"
            "        if opts:\n"
            "            best[r][c] = max(a for a, b in opts)\n"
            "            worst[r][c] = min(b for a, b in opts)\n"
            "print(best[0][-1], worst[0][-1])\n"
        )
    if kind == "south":
        return (
            "grid = [list(map(int, line.split(','))) for line in open('" + name + "') if line.strip()]\n"
            "rows, cols = len(grid), len(grid[0])\n"
            "NEG = -10**18\n"
            "best = [[NEG] * cols for _ in range(rows)]\n"
            "worst = [[10**18] * cols for _ in range(rows)]\n"
            "for c in range(cols):\n"
            "    best[0][c] = worst[0][c] = grid[0][c]\n"
            "for r in range(1, rows):\n"
            "    for c in range(cols):\n"
            "        incoming = []\n"
            "        for dc in (-1, 0, 1):\n"
            "            pc = c + dc\n"
            "            if 0 <= pc < cols and best[r - 1][pc] > NEG // 2:\n"
            "                incoming.append((best[r - 1][pc], worst[r - 1][pc]))\n"
            "        if incoming:\n"
            "            best[r][c] = max(a for a, b in incoming) + grid[r][c]\n"
            "            worst[r][c] = min(b for a, b in incoming) + grid[r][c]\n"
            "highs = [best[-1][c] for c in range(cols) if best[-1][c] > NEG // 2]\n"
            "lows = [worst[-1][c] for c in range(cols) if worst[-1][c] < 10**17]\n"
            "print(max(highs), min(lows))\n"
        )
    block = {
        "wall": "lambda v: 100 < v < 500",
        "pit": "lambda v: -400 < v < 0",
        "both": "lambda v: 100 < v < 500 or -400 < v < 0",
        "plain": "lambda v: False",
    }[kind]
    return (
        "grid = [list(map(int, line.split(','))) for line in open('" + name + "') if line.strip()]\n"
        "rows, cols = len(grid), len(grid[0])\n"
        f"block = {block}\n"
        "NEG = -10**18\n"
        "best = [[NEG] * cols for _ in range(rows)]\n"
        "worst = [[10**18] * cols for _ in range(rows)]\n"
        "best[0][0] = worst[0][0] = grid[0][0]\n"
        "for r in range(rows):\n"
        "    for c in range(cols):\n"
        "        if (r, c) == (0, 0) or block(grid[r][c]):\n"
        "            continue\n"
        "        incoming = []\n"
        "        for pr, pc in ((r - 1, c), (r, c - 1)):\n"
        "            if pr >= 0 and pc >= 0 and best[pr][pc] > NEG // 2:\n"
        "                incoming.append((best[pr][pc], worst[pr][pc]))\n"
        "        if incoming:\n"
        "            best[r][c] = max(a for a, b in incoming) + grid[r][c]\n"
        "            worst[r][c] = min(b for a, b in incoming) + grid[r][c]\n"
        "print(best[-1][-1], worst[-1][-1])\n"
    )


def csv_bytes(grid, kind: str) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    if kind in {"odd", "even", "incrun", "pair"} or kind.startswith("close:") or kind.startswith("far:"):
        for value in column(grid):
            writer.writerow([value])
    else:
        for row in grid:
            writer.writerow(["" if cell is None else cell for cell in row])
    return buffer.getvalue().encode("utf-8")


def published(number: int) -> str:
    raw = imp.load_answers()["18"].get(number) or ""
    lines = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or "http" in stripped or "youtu" in stripped or "vk.com" in stripped:
            break
        lines.append(re.sub(r"\s+", " ", stripped))
    return "\n".join(lines).strip()


def main() -> None:
    catalog = json.loads((DATA / "problems.json").read_text(encoding="utf-8"))
    manifest = json.loads((DATA / "solution_manifest.json").read_text(encoding="utf-8"))
    ids = {item["id"] for item in catalog}
    bank = [filesub(item["statement"]) for item in catalog if item["id"].startswith("ege18-")]
    tasks = imp.docx_tasks("ege18.doc")
    archive = zipfile.ZipFile(KP / "18data.zip")
    names = set(archive.namelist())
    seen = set()
    added = 0
    for number, statement in sorted(tasks.items()):
        if added >= 32:
            break
        kind = choose(statement)
        if not kind:
            continue
        files = re.findall(r"18-[\w.-]+\.xls", statement, flags=re.I)
        if len(files) != 1 or files[0] not in names:
            continue
        key = filesub(statement)
        if key in seen or any(key[:500] in item for item in bank):
            continue
        problem_id = f"ege18-{number}"
        replacing = None
        if problem_id in ids:
            current = next(item for item in catalog if item["id"] == problem_id)
            blob = current["statement"].lower()
            if "песочниц" not in blob and "уточнена" not in blob:
                continue
            replacing = current
        grid = load_grid(archive.read(files[0]))
        got = solve(kind, grid, statement)
        answer = published(number)
        if not got or not answer:
            continue
        single = kind in {"odd", "even", "incrun", "ways", "incpath", "pair"} or kind.startswith("close:") or kind.startswith("far:")
        shown = str(got[0]) if single else f"{got[0]} {got[1]}"
        if imp.norm_ans(shown) != imp.norm_ans(answer):
            continue
        csv_name = files[0].replace(".xls", ".csv")
        text = statement.replace(files[0], csv_name)
        text = break_long_lines(text)
        folder = DATA / "ege18"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / csv_name).write_bytes(csv_bytes(grid, kind))
        source = reference(kind, csv_name, statement)
        raw = {
            "id": problem_id,
            "title": f"ЕГЭ 18.{number} — задача сборника",
            "level": "средне",
            "topic": "ЕГЭ 18",
            "tags": ["ege18", "file_input", "single_int_out" if single else "two_int_out"],
            "statement": text,
            "input_format": f"Клавиатурного ввода нет. Данные в файле {csv_name}: open('{csv_name}').",
            "output_format": "Одно целое число, без пояснений." if single else "2 целых чисел через пробел, без пояснений.",
            "files": [f"ege18/{csv_name}"],
            "examples": [],
            "tests": [{"stdin": "", "stdout": shown, "hidden": True, "file": f"ege18/{csv_name}"}],
            "provenance": f"Сборник К. Ю. Полякова, задача {number}. Файл ege2027kp/ege18.doc. Таблица из {files[0]} приложена как csv.",
            "author_created": False,
            "mistake_hints": imp.HINTS["default"],
            "fast_path": (
                "Перебери пары с номерами в заданном промежутке и оставь те, чья сумма подходит под условие."
                if kind == "pair"
                else "Заполни таблицу динамикой с того угла, откуда стартует робот, и не заходи в клетки, которые условие запрещает."
            ),
            "archive_ref": "ege2027kp/ege18.doc",
        }
        graded = grade_solution(imp.as_problem(raw), source)
        if graded.status != "ok":
            print("grade fail", problem_id, graded.status)
            continue
        if replacing is None:
            catalog.append(raw)
            manifest.append({"id": problem_id, "source": source})
        else:
            replacing.update(raw)
            for row in manifest:
                if row["id"] == problem_id:
                    row["source"] = source
                    break
            else:
                manifest.append({"id": problem_id, "source": source})
        ids.add(problem_id)
        seen.add(key)
        bank.append(key)
        added += 1
        print("added", problem_id, kind, shown, flush=True)
    (DATA / "problems.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (DATA / "solution_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("added", added)


if __name__ == "__main__":
    main()
