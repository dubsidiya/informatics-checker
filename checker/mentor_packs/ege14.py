# -*- coding: utf-8 -*-
GUIDE = """
Короткие правила этого номера. Каждая строка — одна типичная ошибка: что стоит в коде и на что менять.
Не пиши решение целиком. Не противоречь уже работающим правилам.
Если в коде есть `d = x if ch != 'x' else ALPH.index(ch)`, look — `!=`, instead — `==`. Другие строки не трогай.
Если в коде есть `if raz % 11 == 1:`, look — `raz % 11 == 1:`, instead — `raz % 11 == 0:`. Другие строки не трогай.
Если в коде есть `nx=str(n%10)+nx`, look — `nx=str(n%10)`, instead — `nx=str(n%x)`. Другие строки не трогай.
Если в коде есть `if s == 1:`, look — `if s == 1:`, instead — `if s == 0:`. Другие строки не трогай.
Если в коде есть `print(sum(map(int, input().split())))`, look — `.split()`, instead — `.strip()`. Другие строки не трогай.
Если в коде есть `if f([2, 3], p) * f([4, 5], p) != f([x, y, 3], p):`, look — `([4, 5], p) != f([x,`, instead — `([4, 5], p) == f([x,`. Другие строки не трогай.
"""

_NOTES = [
  [
    "ege14-500",
    "        d = x if ch != 'x' else ALPH.index(ch)",
    "Если в коде написано `!=`, look — `!=`, instead — `==`. Не трогай `for x in range(base):`."
  ],
  [
    "ege14-354",
    "    if  raz % 11 == 1:",
    "Если в коде написано `raz % 11 == 1:`, look — `raz % 11 == 1:`, instead — `raz % 11 == 0:`. Другие строки не трогай."
  ],
  [
    "ege14-284",
    "        nx=str(n%10)+nx",
    "Если в коде написано `nx=str(n%10)`, look — `nx=str(n%10)`, instead — `nx=str(n%x)`. Не трогай `range(2,11)`."
  ],
  [
    "ege14-257",
    "    if s == 1:",
    "Если в коде написано `if s == 1:`, look — `if s == 1:`, instead — `if s == 0:`. Не трогай `range(10, 1, -1)`."
  ],
  [
    "bridge-digit-sum",
    "print(sum(map(int, input().split())))",
    "Если в коде написано `.split()`, look — `.split()`, instead — `.strip()`. Не трогай `print(sum(map(int, input().split())))`."
  ],
  [
    "ege14-417",
    "            if f([2, 3], p) * f([4, 5], p) != f([x, y, 3], p):",
    "Если в коде написано `([4, 5], p) != f([x,`, look — `([4, 5], p) != f([x,`, instead — `([4, 5], p) == f([x,`. Не трогай `p = 6`."
  ]
]

def notes(problem, source: str) -> str:
    pid = str(getattr(problem, "id", ""))
    hits = []
    for rule_pid, needle, phrase in _NOTES:
        if rule_pid != pid or not needle or needle not in source:
            continue
        if phrase not in hits:
            hits.append(phrase)
        if len(hits) == 3:
            break
    return " ".join(hits)
