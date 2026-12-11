# -*- coding: utf-8 -*-
GUIDE = 'Короткие правила этого номера. Каждая строка — одна типичная ошибка: что стоит в коде и на что менять.\nНе пиши решение целиком. Не противоречь уже работающим правилам.\nЕсли повторы разрешены, а написано permutations, look — permutations, instead — product. Если буквы слова без лишних повторов, а написано product, look — product, instead — permutations. Слово import в instead не пиши. Не трогай другие строки.'

_NOTES = [("P = {p for p in product('АБАК') if 'АА'not in ''.join(p)}", 'Если в коде написано product, look — product, instead — permutations.')]

def notes(problem, source: str) -> str:
    found = []
    text = source or ''
    if 'import permutations' in text and 'product(' in text:
        found.append('В импорте написано permutations, а вызов product. look — permutations, instead — product. Слово import не пиши.')
    if 'import product' in text and 'permutations(' in text:
        found.append('В импорте написано product, а вызов permutations. look — product, instead — permutations. Слово import не пиши.')
    for item in _NOTES:
        needle, phrase = item[0], item[1]
        if needle and needle in text and phrase not in found:
            found.append(phrase)
            if len(found) == 3:
                break
    return ' '.join(found)
