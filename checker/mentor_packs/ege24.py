# -*- coding: utf-8 -*-
GUIDE = """
Короткие правила этого номера. Каждая строка — одна типичная ошибка: что стоит в коде и на что менять.
Не пиши решение целиком. Не противоречь уже работающим правилам.
Если в коде написано min(, look — min(, instead — max(. Не трогай print.
"""

_NOTES = [
  [
    "ege24-long-c",
    "== 'c'",
    "Если в коде написано == 'c', look — == 'c', instead — == 'C'. Не трогай print."
  ],
  [
    "ege24-long-c",
    "else cur",
    "Если в коде написано else cur, look — else cur, instead — else 0. Не трогай print."
  ],
  [
    "ege24-long-c",
    "else 1",
    "Если в коде написано else 1, look — else 1, instead — else 0. Не трогай print."
  ],
  [
    "ege24-long-c",
    "max(cur)",
    "Если в коде написано max(cur), look — max(cur), instead — max(best, cur). Не трогай print."
  ],
  [
    "ege24-long-c",
    "h != '",
    "Если в коде написано h != ', look — h != ', instead — h == '. Не трогай print."
  ],
  [
    "ege24-long-c",
    "min(",
    "Если в коде написано min(, look — min(, instead — max(. Не трогай print."
  ],
  [
    "ege24-no-aa",
    "== 'BB'",
    "Если в коде написано == 'BB', look — == 'BB', instead — == 'AA'. Не трогай print."
  ]
]


def notes(problem, source: str) -> str:
    """Верни одну-три фразы, только если этот исходный код содержит узнаваемый промах.
    Иначе верни пустую строку. Фраза должна называть look и instead."""
    found = []
    pid = getattr(problem, "id", "")
    for rule_pid, needle, phrase in _NOTES:
        if rule_pid and rule_pid != pid:
            continue
        if needle not in source:
            continue
        found.append(phrase)
        if len(found) == 3:
            break
    return " ".join(found)
