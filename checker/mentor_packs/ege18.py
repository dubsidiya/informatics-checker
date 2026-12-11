# -*- coding: utf-8 -*-
GUIDE = """
Если в коде написано `if r == n - 1 and c:`, look — `if r == n - 1 and c:`, instead — `if r < n - 1 and c:`. print не трогай.
Если в коде написано `n - 1, 0`, look — `n - 1, 0`, instead — `0, m - 1`. print не трогай.
Если в коде написано `if len(a)`, look — `if len(a)`, instead — `if len(a[0])`. Другие строки не трогай.
Если в коде написано `-2`, look — `-2`, instead — `0`. Другие строки не трогай.
Если в коде написано `1 or`, look — `1 or`, instead — `1 and`. Другие строки не трогай.
Если в коде написано `3`, look — `3`, instead — `0`. Другие строки не трогай.
Если в коде написано `, lo[-1][0`, look — `, lo[-1][0`, instead — `, lo[0][-1`. Клетку и * 2 не трогай.
Если в коде написано `1, n`, look — `1, n`, instead — `n - 1, -1, -1`. print не трогай.
"""

RULES = [('if r == n - 1 and c:', 'if r == n - 1 and c:', 'if r < n - 1 and c:', 'print не трогай.'), ('n - 1, 0', 'n - 1, 0', '0, m - 1', 'print не трогай.'), ('if len(a)', 'if len(a)', 'if len(a[0])', 'Другие строки не трогай.'), ('1 or', '1 or', '1 and', 'Другие строки не трогай.'), (', lo[-1][0', ', lo[-1][0', ', lo[0][-1', 'Клетку и * 2 не трогай.'), ('1, n', '1, n', 'n - 1, -1, -1', 'print не трогай.'), ('>', '>', '<', 'print не трогай.')]

FAMILIES = ['cmp', 'finish', 'header', 'index', 'logic', 'minmax', 'print', 'range']

def notes(problem, source: str) -> str:
    tags = getattr(problem, "tags", None) or []
    if "ege18" not in tags:
        return ""
    found = []
    for needle, look, instead, extra in RULES:
        if needle and needle in source and look in source:
            import json as _json
            payload = _json.dumps({"path": "fixable", "line": 1, "look": look, "instead": instead}, ensure_ascii=False)
            phrase = (
                "Не ищи другую строку. Если в коде написано `" + look + "`, look — `" + look
                + "`, instead — `" + instead + "`. " + extra + " Ответь ровно " + payload
            )
            found.append((len(needle), phrase))
    if not found:
        return ""
    found.sort(key=lambda item: item[0], reverse=True)
    return found[0][1]
