# -*- coding: utf-8 -*-
GUIDE = """
Короткие правила этого номера. Каждая строка — одна типичная ошибка: что стоит в коде и на что менять.
Не пиши решение целиком. Не противоречь уже работающим правилам.
"""

_RULES = [("        for order in permutations('XYZW'):", 'Строка 8. Если в коде написано `XYZW`, look — `XYZW`, instead — `xyzw`. Не трогай формулу и print. Это fixable, не dead_end.'), ('    q = [(p1, 1, 1, 1), (1, p2, p3, 0), (p4, p5, 0, 0)]', 'Строка 6. Если в коде написано `(1,`, look — `(1,`, instead — `(0,`. Не трогай формулу и print. Это fixable, не dead_end.'), ('for p1, p2, p3, p4, p5 in product([0], repeat=5):', 'Строка 5. Если в коде написано `0],`, look — `0],`, instead — `0, 1],`. Не трогай формулу и print. Это fixable, не dead_end.'), ('for p1, p2, p3, p4, p5 in product([1], repeat=5):', 'Строка 5. Если в коде написано `[1]`, look — `[1]`, instead — `[0, 1]`. Не трогай формулу и print. Это fixable, не dead_end.'), ('done = 1', 'Строка 4. Если в коде написано `= 1`, look — `= 1`, instead — `= False`. Не трогай формулу и print. Это fixable, не dead_end.'), ('    return ((x <= w)) or (y <= z) or (not y)', 'Строка 3. Если в коде написано `((x`, look — `((x`, instead — `(not (x`. Не трогай print и таблицу. Это fixable, не dead_end.'), ('    return (not (x <= w)) or (not y)', 'Строка 3. Если в коде написано `r (not`, look — `r (not`, instead — `r (y <= z) or (not`. Не трогай print и таблицу. Это fixable, не dead_end.'), ('            if [f(*row) for row in q] == [1, 0, 0]:', 'Строка 9. Если в коде написано `*row)`, look — `*row)`, instead — `**dict(zip(order, row)))`. Не трогай формулу и print. Это fixable, не dead_end.')]

def notes(problem, source: str) -> str:
    """Верни одну фразу, только если этот исходный код содержит узнаваемый промах."""
    if problem is None or not source:
        return ""
    best = ""
    message = ""
    for needle, text in _RULES:
        if needle and needle in source and len(needle) > len(best):
            best = needle
            message = text
    return message
