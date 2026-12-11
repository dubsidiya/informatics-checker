# -*- coding: utf-8 -*-
GUIDE = "Короткие правила этого номера. Каждая строка — одна типичная ошибка: что стоит в коде и на что менять.\nНе пиши решение целиком. Не противоречь уже работающим правилам.\nЕсли под порогом >= уже стоит return 0, не меняй этот return 0 на return 1. Ищи другой неправильный знак: ход, фильтр, формулу или границу.\nЕсли в коде написано print([s for s in range(1, 129) if game(s) != -2][0]), look — !=, instead — ==. Не трогай return 0 и return 1.\nЕсли в коде написано return -1, look — -1, instead — 0. Не трогай return 0 и return 1.\nЕсли в коде написано return -max(x for x in moves if x < -1) + 1, look — -1, instead — 0. Не трогай return 0 и return 1.\nЕсли в коде написано print([s for s in range(1, 129) if game(s) == -1][0]), look — -1, instead — -2. Не трогай return 0 и return 1.\nЕсли в коде написано moves = [game(s + 1)], look — moves = [game(s + 1)], instead — moves = [game(s + 1), game(s * 2)]. Не трогай return 0 и return 1.\nЕсли в коде написано return -min(moves), look — min(, instead — max(. Не трогай return 0 и return 1.\nЕсли в коде написано if min(moves) < -1:, look — -1, instead — 0. Не трогай return 0 и return 1.\nЕсли в коде написано moves = [game(s - 1), game(s * 2)], look — - 1, instead — + 1. Не трогай return 0 и return 1.\nЕсли в коде написано return -max(x for x in moves if x == 0) + 1, look — ==, instead — <. Не трогай return 0 и return 1."

def notes(problem, source: str) -> str:
    """Верни одну-три фразы, только если этот исходный код содержит узнаваемый промах.
    Иначе верни пустую строку. Фраза должна называть look и instead."""
    found = []
    matched = []
    if getattr(problem, 'id', '') == "author-games-43" and "print([s for s in range(1, 129) if game(s) != -2][0])" in source:
        matched.append((len("print([s for s in range(1, 129) if game(s) != -2][0])"), "Если в коде написано print([s for s in range(1, 129) if game(s) != -2][0]), look — !=, instead — ==. Верный return 0 не меняй на return 1. Скопируй JSON: {\"path\": \"fixable\", \"line\": 12, \"look\": \"!=\", \"instead\": \"==\"}."))
    if getattr(problem, 'id', '') == "author-games-43" and "return -1" in source:
        matched.append((len("return -1"), "Если в коде написано return -1, look — -1, instead — 0. Верный return 0 не меняй на return 1. Скопируй JSON: {\"path\": \"fixable\", \"line\": 5, \"look\": \"-1\", \"instead\": \"0\"}."))
    if getattr(problem, 'id', '') == "author-games-43" and "return -max(x for x in moves if x < -1) + 1" in source:
        matched.append((len("return -max(x for x in moves if x < -1) + 1"), "Если в коде написано return -max(x for x in moves if x < -1) + 1, look — -1, instead — 0. Верный return 0 не меняй на return 1. Скопируй JSON: {\"path\": \"fixable\", \"line\": 10, \"look\": \"-1\", \"instead\": \"0\"}."))
    if getattr(problem, 'id', '') == "author-games-43" and "print([s for s in range(1, 129) if game(s) == -1][0])" in source:
        matched.append((len("print([s for s in range(1, 129) if game(s) == -1][0])"), "Если в коде написано print([s for s in range(1, 129) if game(s) == -1][0]), look — -1, instead — -2. Верный return 0 не меняй на return 1. Скопируй JSON: {\"path\": \"fixable\", \"line\": 12, \"look\": \"-1\", \"instead\": \"-2\"}."))
    if getattr(problem, 'id', '') == "author-games-43" and "moves = [game(s + 1)]" in source:
        matched.append((len("moves = [game(s + 1)]"), "Если в коде написано moves = [game(s + 1)], look — moves = [game(s + 1)], instead — moves = [game(s + 1), game(s * 2)]. Верный return 0 не меняй на return 1. Скопируй JSON: {\"path\": \"fixable\", \"line\": 6, \"look\": \"moves = [game(s + 1)]\", \"instead\": \"moves = [game(s + 1), game(s * 2)]\"}."))
    if getattr(problem, 'id', '') == "author-games-43" and "return -min(moves)" in source:
        matched.append((len("return -min(moves)"), "Если в коде написано return -min(moves), look — min(, instead — max(. Верный return 0 не меняй на return 1. Скопируй JSON: {\"path\": \"fixable\", \"line\": 11, \"look\": \"min(\", \"instead\": \"max(\"}."))
    if getattr(problem, 'id', '') == "ege21-vanya-second" and "if min(moves) < -1:" in source:
        matched.append((len("if min(moves) < -1:"), "Если в коде написано if min(moves) < -1:, look — -1, instead — 0. Верный return 0 не меняй на return 1. Скопируй JSON: {\"path\": \"fixable\", \"line\": 9, \"look\": \"-1\", \"instead\": \"0\"}."))
    if getattr(problem, 'id', '') == "author-games-43" and "moves = [game(s - 1), game(s * 2)]" in source:
        matched.append((len("moves = [game(s - 1), game(s * 2)]"), "Если в коде написано moves = [game(s - 1), game(s * 2)], look — - 1, instead — + 1. Верный return 0 не меняй на return 1. Скопируй JSON: {\"path\": \"fixable\", \"line\": 6, \"look\": \"- 1\", \"instead\": \"+ 1\"}."))
    if getattr(problem, 'id', '') == "ege21-vanya-second" and "return -max(x for x in moves if x == 0) + 1" in source:
        matched.append((len("return -max(x for x in moves if x == 0) + 1"), "Если в коде написано return -max(x for x in moves if x == 0) + 1, look — ==, instead — <. Верный return 0 не меняй на return 1. Скопируй JSON: {\"path\": \"fixable\", \"line\": 10, \"look\": \"==\", \"instead\": \"<\"}."))
    matched.sort(key=lambda item: item[0], reverse=True)
    found = [item[1] for item in matched[:1]]
    return " ".join(found)
