# -*- coding: utf-8 -*-
GUIDE_LINES = [
  "Если в условии есть файл и в коде написано input(), look — input(), instead — open('имя-файла') без .read().strip(). Если файла нет, input() не трогай."
]

GUIDE = "Короткие правила этого номера. Каждая строка — одна типичная ошибка: что стоит в коде и на что менять.\nНе пиши решение целиком. Не противоречь уже работающим правилам.\nЕсли в условии есть файл и в коде написано input(), look — input(), instead — open('имя-файла') без .read().strip(). Если файла нет, input() не трогай.\n"

RULES = [
  [
    "ege17-316",
    "0 ==",
    "0 ==",
    "0 !=",
    "Не трогай while a:."
  ],
  [
    "ege17-1",
    "print(len(xs))",
    "print(len(xs))",
    "print(len(xs), max(xs))",
    "Не трогай x % 3 == 0."
  ],
  [
    "ege17-6",
    "print(len(xs))",
    "print(len(xs))",
    "print(len(xs), min(xs))",
    "Не трогай x % 5 == 0."
  ]
]

def notes(problem, source: str) -> str:
    if not isinstance(source, str) or not source:
        return ""
    pid = getattr(problem, "id", "")
    found = []
    for item in RULES:
        if not isinstance(item, (list, tuple)) or len(item) != 5:
            continue
        rule_pid, needle, look, instead, extra = item
        if rule_pid != pid or not needle or not instead:
            continue
        if needle not in source or instead in source:
            continue
        found.append((len(needle), needle, look, instead, extra))
    if not found:
        return ""
    found.sort(key=lambda row: row[0], reverse=True)
    phrases = []
    for _length, needle, look, instead, extra in found[:3]:
        phrases.append(
            "Если в коде написано "
            + needle
            + ", look — "
            + look
            + ", instead — "
            + instead
            + ". "
            + extra
        )
    return " ".join(phrase.strip() for phrase in phrases)
