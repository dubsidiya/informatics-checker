# -*- coding: utf-8 -*-
GUIDE = "Короткие правила этого номера. Каждая строка — одна типичная ошибка: что стоит в коде и на что менять.\nНе пиши решение целиком. Не противоречь уже работающим правилам.\nЕсли в коде написано A < P, look — A < P, instead — A <= P. Range не меняй. Не заменяй этот знак на or.\nЕсли в коде написано d(x, 15)) < ((not, look — d(x, 15)) < ((not, instead — d(x, 15)) <= ((not. Range не меняй. Правь этот знак, не границу range.\nЕсли в коде написано (not d(x, a)) < ((not, look — (not d(x, a)) < ((not, instead — (not d(x, a)) <= ((not. Range не меняй. Правь этот знак, не границу range.\nЕсли в коде написано (not P)) < Q, look — (not P)) < Q, instead — (not P)) <= Q. Не заменяй < на or. Range не меняй.\nЕсли в коде написано (P and Q) < A, look — (P and Q) < A, instead — (P and Q) <= A. Не дописывай == False второй раз. Range не меняй.\nЕсли в коде написано (not A)) < (not Q), look — (not A)) < (not Q), instead — (not A)) <= (not Q). Не заменяй < на or. Range не меняй.\nЕсли в коде написано ((not (P < (not, look — ((not (P < (not, instead — ((not (P <= (not. Range не меняй. Не заменяй этот знак на or.\nЕсли в коде написано def d(m, n):, look — def d(m, n):, instead — def d(n, m):. Не трогай `== False`. Range не меняй."

_RULES = [
  {
    "pid": "",
    "needle": "            if ((A < P) or Q) == False:",
    "look": "A < P",
    "instead": "A <= P",
    "extra": "Range не меняй. Не заменяй этот знак на or."
  },
  {
    "pid": "ege15-122",
    "needle": "        if (((not d(x, a)) and d(x, 15)) < ((not d(x, 18)) or (not d(x, 15)))) == False:",
    "look": "d(x, 15)) < ((not",
    "instead": "d(x, 15)) <= ((not",
    "extra": "Range не меняй. Правь этот знак, не границу range."
  },
  {
    "pid": "ege15-132",
    "needle": "        if ((not d(x, a)) < ((not d(x, 24)) and (not d(x, 36)))) == False:",
    "look": "(not d(x, a)) < ((not",
    "instead": "(not d(x, a)) <= ((not",
    "extra": "Range не меняй. Правь этот знак, не границу range."
  },
  {
    "pid": "",
    "needle": "            if (((A and (not P)) < Q)) == False:",
    "look": "(not P)) < Q",
    "instead": "(not P)) <= Q",
    "extra": "Не заменяй < на or. Range не меняй."
  },
  {
    "pid": "",
    "needle": "            if (((P and Q) < A) == False):",
    "look": "(P and Q) < A",
    "instead": "(P and Q) <= A",
    "extra": "Не дописывай == False второй раз. Range не меняй."
  },
  {
    "pid": "ege15-445",
    "needle": "            if (((P and (not A)) < (not Q)) == False):",
    "look": "(not A)) < (not Q)",
    "instead": "(not A)) <= (not Q)",
    "extra": "Не заменяй < на or. Range не меняй."
  },
  {
    "pid": "",
    "needle": "            if (not ((not (P < (not Q))) and (not A))) == False:",
    "look": "((not (P < (not",
    "instead": "((not (P <= (not",
    "extra": "Range не меняй. Не заменяй этот знак на or."
  },
  {
    "pid": "",
    "needle": "def d(m, n):",
    "look": "def d(m, n):",
    "instead": "def d(n, m):",
    "extra": "Не трогай `== False`. Range не меняй."
  }
]

_DEAD = False

def notes(problem, source: str) -> str:
    """Верни одну-три фразы, только если этот исходный код содержит узнаваемый промах."""
    if not isinstance(source, str) or not source:
        return ""
    if _DEAD and "for " not in source and "while " not in source and "def " not in source:
        if "print" in source and "<=" not in source and "%" not in source and " and " not in source and " or " not in source:
            return (
                "Если в коде только print числа и нет перебора, path — dead_end, "
                "look — print, instead — пустая строка. Готовый перебор и число ответа не пиши."
            )
    pid = getattr(problem, "id", "")
    found = []
    for item in _RULES:
        rule_pid = item.get("pid") or ""
        needle = item.get("needle") or ""
        if not needle or needle not in source:
            continue
        if rule_pid and rule_pid != pid:
            continue
        found.append(item)
    found.sort(key=lambda item: len(item.get("needle") or ""), reverse=True)
    phrases = []
    for item in found:
        look = item.get("look") or ""
        instead = item.get("instead") or ""
        extra = item.get("extra") or "Другие строки не трогай."
        phrases.append(
            "Первая правка, раньше range: в коде `" + look + "`. "
            "look ровно `" + look + "`, instead ровно `" + instead + "`. " + extra
        )
        if len(phrases) == 3:
            break
    return " ".join(phrases)
