# -*- coding: utf-8 -*-
GUIDE = """
Короткие правила этого номера. Каждая строка — одна типичная ошибка: что стоит в коде и на что менять.
Не пиши решение целиком. Не противоречь уже работающим правилам.
"""

_RULES = [
  {
    "look": "return s != TARGET and all(nxt == TARGET for nxt in moves(s))",
    "instead": "return s != TARGET and any(nxt == TARGET for nxt in moves(s))",
    "extra": "Другие строки не трогай."
  }
]

def notes(problem, source: str) -> str:
    best = None
    for rule in _RULES:
        look = rule.get("look") or ""
        if look and look in source and (best is None or len(look) > len(best.get("look") or "")):
            best = rule
    if not best:
        return ""
    line_no = None
    for index, row in enumerate(source.splitlines(), 1):
        if best["look"] in row:
            line_no = index
            break
    where = ("Строка %s. " % line_no) if line_no else ""
    extra = best.get("extra") or "Другие строки не трогай."
    return (
        where
        + "Если в коде написано "
        + best["look"]
        + ", look — "
        + best["look"]
        + ", instead — "
        + best["instead"]
        + ". "
        + extra
    )
