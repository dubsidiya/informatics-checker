"""Recompute the control keys from the statement parameters and the pupil files."""

import operator
import unittest
from fractions import Fraction
from functools import lru_cache

from checker import control


def digits(number, base):
    while number:
        number, digit = divmod(number, base)
        yield digit


def radix_answers():
    cases = (
        ([(22, "27x98876"), (22, "26x51"), (22, "711x5")], min, 21, 21),
        ([(19, "76x79645"), (19, "35x42"), (19, "332x6")], max, 18, 18),
        ([(40, "871x291"), (40, "366x631"), (40, "973x618")], min, 39, 13),
        ([(14, "4B3x1C7"), (17, "5xG83F7")], min, 15, 15),
        ([(22, "A23xAC0"), (22, "GBx21670")], max, 21, 22),
    )
    for index, (terms, select, modulus, divisor) in enumerate(cases, 1):
        totals = {}
        for x in range(min(base for base, _ in terms)):
            totals[x] = sum(
                (x if ch == "x" else int(ch, 36)) * base**i
                for base, word in terms for i, ch in enumerate(reversed(word))
            )
        chosen = select(x for x, total in totals.items() if total % modulus == 0)
        yield f"14-in-{index}", Fraction(totals[chosen], divisor)

    def zeros(base, high, low, x):
        # b^high + b^low - x has a gap and low digits complementary to x-1.
        return high - low + sum(d == base - 1 for d in digits(x - 1, base))

    xs = range(1, 2031)
    yield "14-out-1", max(x for x in xs if zeros(7, 170, 100, x) == 70)
    yield "14-out-2", max(xs, key=lambda x: (zeros(5, 150, 100, x), x))
    value = 5 * 1296**2021 - 4 * 216**2022 + 3 * 36**2023 - 2 * 6**2024 - 2025
    yield "14-out-3", sum(d % 2 == 0 for d in digits(value, 36))
    yield "14-out-4", min(zeros(6, 2030, 100, x) for x in xs)
    yield "14-out-5", max(zeros(39, 483, 235, x) for x in range(1, 9431))


def recurrence_answers():
    # Cancel the common factor before evaluating the two outer recurrence steps.
    yield "16-1-1", (3038 + 5) * 3037
    yield "16-1-2", (17257 + 3) * 17256
    yield "16-1-3", (Fraction(247566, 519) - 477) * 247563
    f = {8: 18}
    for n in range(16, 4001, 8):
        f[n] = f[n - 8] + 2**n
    yield "16-1-4", (f[4000] + 2 * f[3992]) // f[3984]
    yield "16-1-5", len(range(180000, 100000, -5)) * 100

    # Count the recursive transitions until each boundary, then unwind G and F.
    steps = len(range(548, 20, -8))
    start = 548 - 8 * steps - 7
    hops = len(range(start, 22560, 11))
    g = Fraction(start + 11 * hops, 23) + 33 - 4 * hops
    yield "16-2-1", 10 * (g - 36) + 1095 * steps

    steps = len(range(2049, 127, -5))
    start = 2049 - 5 * steps - 7
    hops = len(range(start, 303729, 8))
    g = start + 8 * hops - 15
    for _ in range(hops):
        g = g // 2 - 109
    yield "16-2-2", 5 * g + 29 + 1092 * steps

    steps = len(range(15, 31054, 4))
    start = 15 + 4 * steps - 2
    hops = len(range(start, 27, -5))
    g = 3 * (start - 5 * hops) - 4 - 15 * hops
    yield "16-2-4", 3 * (g - 15) + 3020 * steps

    steps = len(range(2026, 40, -4))
    start = 2026 - 4 * steps - 2
    hops = len(range(start, 301208, 7))
    g = 10 * (start + 7 * hops) + 50 - 21 * hops
    yield "16-2-5", 3 * (g - 15) + 3020 * steps


def sequence_answers():
    def read(key):
        path = control.task_file(control.public_task(key)["file"])
        return list(map(int, path.read_text(encoding="utf-8").split()))

    def windows(a, size=2):
        return zip(*(a[i:] for i in range(size)))

    def result(values, combine=max):
        return f"{len(values)} {combine(values)}"

    a = read("17-1-1")
    low = min(a)
    yield "17-1-1", result([sum(w) for w in windows(a) if any(x % 33 == low for x in w)])
    a = read("17-1-2")
    low = min(x for x in a if x % 23 == 0)
    yield "17-1-2", result([sum(w) for w in windows(a) if any(x % low == 0 for x in w)])

    a = read("17-1-3")
    high = max(x for x in a if x % 100 == 93)
    yield "17-1-3", result([
        max(w) for w in windows(a)
        if min(w) <= high < max(w) and any(str(x).startswith("9") for x in w)
    ], sum)
    a = read("17-1-4")
    high = max(x for x in a if x % 100 == 37)
    selected = []
    for w in windows(a, 4):
        if sum(x > high for x in w) == 2:
            matches = [x for x in w if x >= 10 and x % 100 % 11 == 0]
            if len(matches) == 1:
                selected.extend(matches)
    yield "17-1-4", result(selected, sum)

    a = read("17-1-5")
    low = min(x for x in a if 10 <= x < 100)
    yield "17-1-5", result([
        sum(w) for w in windows(a) if sum(10 <= x < 100 for x in w) == 1 and sum(w) % low == 0
    ])
    for key, digit, compare in (("17-2-1", 3, operator.gt), ("17-2-2", 9, operator.lt)):
        a = read(key)
        special = {x for x in a if 1000 <= abs(x) < 10000 and abs(x) % 10 == digit}
        high = max(special)
        yield key, result([
            sum(w) for w in windows(a, 3) if sum(x in special for x in w) == 2 and compare(sum(w), high)
        ])

    a = read("17-2-3")
    count = sum(x % 100 == 0 for x in a)
    yield "17-2-3", result([sum(w) for w in windows(a) if min(w) < 0 and sum(w) < count])
    a = read("17-2-4")
    low = min(x for x in a if x > 0 and x % 33 == 0)
    yield "17-2-4", result([x + y for x, y in windows(a) if x != y and abs(x - y) % low == 0])
    a = read("17-2-5")
    low = min(x for x in a if x > 0 and x % 123 == 0)
    yield "17-2-5", result([sum(w) for w in windows(a) if sum(w) < low], lambda v: abs(max(v)))

def program_answers():
    def paths(start, finish, moves, via=None, avoid=None):
        ways = {start: 1}
        step = 1 if start < finish else -1
        for n in range(start, finish, step):
            if n == avoid:
                continue
            for target in moves(n):
                if via is not None and min(n, target) < via < max(n, target):
                    continue
                ways[target] = ways.get(target, 0) + ways.get(n, 0)
        return ways[finish]

    def swap(n):
        yield n + 1
        tens, ones = divmod(n % 100, 10)
        if tens < ones:
            yield n + 9 * (ones - tens)

    def replace(n, once=False):
        yield n + 1
        ones = str(n).count("1")
        if ones == 1 or (not once and ones > 1):
            yield int(str(n).replace("1", "3"))

    yield "23-1-1", paths(100, 141, swap)
    yield "23-1-2", paths(11, 94, replace)
    yield "23-1-3", paths(10, 84, replace)
    yield "23-1-4", paths(100, 150, swap)
    yield "23-1-5", paths(11, 94, lambda n: replace(n, once=True))
    yield "23-2-1", paths(19, 3, lambda n: (n - 1, n - 3, n // 2), via=12, avoid=9)
    yield "23-2-2", paths(2, 39, lambda n: (n + 1, n * 2, n * 3), avoid=14)
    yield "23-2-3", paths(76, 12, lambda n: (n - 3, n - 8, n // 2), via=41, avoid=73)
    yield "23-2-4", paths(48, 2, lambda n: (n - 2, n // 2), via=16)
    yield "23-2-5", paths(3, 20, lambda n: (n + 1, n + 2, n * 2), via=7, avoid=10)


def game_answers():
    rules = (
        # id, fixed heap (if any), goal, add/remove choices, factor, Q19, Q20
        ("up1", 17, 133, (4,), 2, any, 1),
        ("up2", 25, 171, (1,), 2, any, -1),
        ("up3", 15, 155, (1,), 3, any, 1),
        ("up4", 11, 154, (4,), 3, any, 1),
        ("up5", None, 124, (1, 5), 3, all, 1),
        ("down1", 16, 47, (2,), 3, any, -1),
        ("down2", 19, 53, (3,), 3, any, -1),
        ("down3", None, 15, (3, 7), 4, all, 1),
        ("down4", None, 30, (3, 5), 4, all, 1),
        ("down5", None, 15, (3, 8), 3, all, 1),
    )
    for name, fixed, goal, changes, factor, first, second in rules:
        up = name.startswith("up")

        def over(state):
            return sum(state) >= goal if up else sum(state) <= goal

        def moves(state):
            for i, size in enumerate(state):
                options = [size * factor if up else size // factor]
                options.extend(size + d if up else size - d for d in changes if up or size >= d)
                for value in options:
                    yield state[:i] + (value,) + state[i + 1:]

        @lru_cache(None)
        def wins_now(state):
            return not over(state) and any(map(over, moves(state)))

        @lru_cache(None)
        def wins_second(state):
            return not over(state) and not wins_now(state) and any(
                all(map(wins_now, moves(reply))) for reply in moves(state)
            )

        # A forced win on Petya's second turn takes at most three moves.
        # Even three divisions cannot bring S >= (goal + 1) * factor**3
        # down to the goal. Q19 and Q21 only require the first witness.
        threshold = goal - (fixed or 0)
        candidates = range(1, threshold) if up else range(threshold + 1, (goal + 1) * factor**3)
        q19, q20, q21 = [], [], []
        for s in candidates:
            state = (fixed, s) if fixed else (s,)
            after = list(moves(state))
            if first(map(wins_now, after)):
                q19.append(s)
            if wins_second(state):
                q20.append(s)
            if not all(map(wins_now, after)) and all(wins_now(t) or wins_second(t) for t in after):
                q21.append(s)
        yield "1921-" + name, [str(q19[0]), f"{q20[0]} {q20[second]}", str(q21[0])]


def recompute():
    for solve in (radix_answers, recurrence_answers, sequence_answers, program_answers, game_answers):
        for key, value in solve():
            yield key, value if isinstance(value, list) else str(value)


class ControlAnswerTests(unittest.TestCase):
    def test_all_control_keys_match_the_recomputed_answers(self):
        solved = list(recompute())
        self.assertCountEqual([key for key, _ in solved], [task["id"] for task in control.tasks()])
        self.assertEqual(len(solved), len(control.BY_ID))
        for key, answer in solved:
            with self.subTest(key=key):
                task = control.public_task(key)
                self.assertNotIn("answer", task)
                if isinstance(answer, list):
                    self.assertEqual([p["key"] for p in task["parts"]], ["19", "20", "21"])
                self.assertEqual(answer, control.BY_ID[key]["answer"])
