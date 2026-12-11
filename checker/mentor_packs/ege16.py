# -*- coding: utf-8 -*-
"""Наводки ЕГЭ 16. Строки добавлены только после промаха модели."""

GUIDE = """
Короткие правила этого номера. Каждая строка — одна типичная ошибка: что стоит в коде и на что менять.
Не пиши решение целиком. Не противоречь уже работающим правилам.
Лишнее в print: look — кусок с подписью или неверным аргументом, instead — короткая верная печать. Формулу не переписывай.
Последние цифры: look — печать без верного остатка, instead — то же значение с % 10**k. Формулу базы не подменяй.
Пропущенный член: look — кусок формулы без члена, instead — тот же кусок с членом. Базу не переписывай.
Неверный знак сравнения: look — этот знак, instead — знак из условия. Не заменяй базу if n == 1 на порог.
Чужой коэффициент или граница: look — это число, instead — число из условия. Соседние члены и базу не трогай.
"""

RULES = [{'pid': 'ege16-34', 'prev': 'if out[1] > 51:', 'bad': 'print("ответ",  n, res )', 'nxt': 'break', 'phrase': 'Если в коде написано print("ответ",, look — print("ответ",, instead — print(. Не трогай формулу функции.', 'look': 'print("ответ",', 'instead': 'print(', 'family': 'print'}, {'pid': 'ege16-68', 'prev': 'res = n + 1', 'bad': 'elif n == 0:', 'nxt': 'res = F(n - 2) + n - 2', 'phrase': 'Если в коде написано elif n, look — elif n, instead — elif n % 2. Не трогай саму формулу базы.', 'look': 'elif n', 'instead': 'elif n % 2', 'family': 'mod'}, {'pid': 'ege16-68', 'prev': 'cnt += 1', 'bad': 'print("ответ", cnt)', 'nxt': '', 'phrase': 'Если в коде написано print("ответ",, look — print("ответ",, instead — print(. Не трогай формулу функции.', 'look': 'print("ответ",', 'instead': 'print(', 'family': 'print'}, {'pid': 'ege16-86', 'prev': 'if n % 2 == 0:', 'bad': 'return F(n // 2)', 'nxt': 'else:', 'phrase': 'Если в коде написано return F(n // 2), look — return F(n // 2), instead — return F(n // 2) + 1. Не трогай другие члены и базу.', 'look': 'return F(n // 2)', 'instead': 'return F(n // 2) + 1', 'family': 'drop_term'}, {'pid': 'ege16-86', 'prev': 'return 1', 'bad': 'if n == 0:', 'nxt': 'return F(n // 2) + 1', 'phrase': 'Если в коде написано if n, look — if n, instead — if n % 2. Не трогай саму формулу базы.', 'look': 'if n', 'instead': 'if n % 2', 'family': 'mod'}, {'pid': 'ege16-86', 'prev': 'def F(n):', 'bad': 'if n <= 2:', 'nxt': 'return 1', 'phrase': 'Если в коде написано if n <=, look — if n <=, instead — if n <. Не трогай возвращаемое число, пока не исправлен этот знак.', 'look': 'if n <=', 'instead': 'if n <', 'family': 'cmp'}, {'pid': 'ege16-86', 'prev': 'def F(n):', 'bad': 'if n < 3:', 'nxt': 'return 1', 'phrase': 'Если в коде написано if n < 3, look — if n < 3, instead — if n < 2. Не трогай базу, соседние члены и range.', 'look': 'if n < 3', 'instead': 'if n < 2', 'family': 'number'}, {'pid': 'ege16-86', 'prev': 'count += 1', 'bad': 'print("ответ", count)', 'nxt': '', 'phrase': 'Если в коде написано print("ответ",, look — print("ответ",, instead — print(. Не трогай формулу функции и range.', 'look': 'print("ответ",', 'instead': 'print(', 'family': 'print'}, {'pid': 'ege16-99', 'prev': 'def f(n):', 'bad': 'if n == 1:', 'nxt': 'return 0', 'phrase': 'Если в коде написано if n == 1, look — if n == 1, instead — if n == 0. Не трогай базу, соседние члены и range.', 'family': 'number'}]

def notes(problem, source: str) -> str:
    pid = getattr(problem, "id", "")
    lines = [ln.strip() for ln in source.splitlines()]
    hits = []
    for rule in RULES:
        if rule.get("pid") != pid:
            continue
        bad = rule.get("bad") or ""
        if not bad:
            continue
        prev = rule.get("prev") or ""
        nxt = rule.get("nxt") or ""
        phrase = rule.get("phrase") or ""
        if not phrase:
            continue
        for index, line in enumerate(lines):
            if line != bad:
                continue
            if prev and (index == 0 or lines[index - 1] != prev):
                continue
            if nxt and (index + 1 >= len(lines) or lines[index + 1] != nxt):
                continue
            hits.append(phrase)
            break
        if len(hits) >= 3:
            break
    return "\n".join(hits)
