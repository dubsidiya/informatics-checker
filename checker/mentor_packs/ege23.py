# -*- coding: utf-8 -*-
GUIDE = """
Короткие правила этого номера. Каждая строка — одна типичная ошибка: что стоит в коде и на что менять.
Не пиши решение целиком. Не противоречь уже работающим правилам.
"""

RULES = [
  {
    "pid": "ege23-100",
    "needle": "        return 1 if seen16 else 0\n    total = ways(cur + 2, seen16 or cur + 1 == 16)",
    "look": "+ 2",
    "instead": "+ 1",
    "avoid": "ways(cur + 2, seen16 or cur + 1 == 16)"
  },
  {
    "pid": "ege23-114",
    "needle": "        return\n    n_pr(x + 2, c + 1)",
    "look": "2",
    "instead": "1",
    "line": 9,
    "avoid": "print(C.count(min(C)))"
  }
]

import json

def notes(problem, source: str) -> str:
    text = source or ""
    pid = getattr(problem, "id", "")
    best = ""
    best_len = -1
    rows = text.splitlines()
    for rule in RULES:
        if rule.get("pid") not in (pid, "*"):
            continue
        needle = rule.get("needle") or ""
        look = rule.get("look") or ""
        instead = rule.get("instead") or ""
        if not needle or needle not in text or not look or look not in text:
            continue
        if len(needle) <= best_len:
            continue
        avoid = rule.get("avoid") or "другие строки"
        line_no = 0
        wanted = rule.get("line") or 0
        if isinstance(wanted, int) and 1 <= wanted <= len(rows) and look in rows[wanted - 1]:
            line_no = wanted
        else:
            for index, row in enumerate(rows, 1):
                if look in row:
                    line_no = index
                    break
        payload = json.dumps(
            {"path": "fixable", "line": line_no, "look": look, "instead": instead},
            ensure_ascii=False,
        )
        best = (
            "Если в коде написано "
            + look
            + ", look — "
            + look
            + ", instead — "
            + instead
            + ". Не трогай "
            + avoid
            + ". Это единственная правка. Ответ только этот JSON: "
            + payload
            + "."
        )
        best_len = len(needle)
    return best
