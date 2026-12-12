# -*- coding: utf-8 -*-
GUIDE_LINES = [
  "Короткие правила этого номера. Каждая строка — одна типичная ошибка: что стоит в коде и на что менять."
]
GUIDE = "\n".join(GUIDE_LINES)

# Логические задачи этого номера удалены. Правки берутся из условия, не из старых id.
_RULES: list[dict] = []

def notes(problem, source: str) -> str:
    pid = getattr(problem, "id", "")
    text = source or ""
    hits = []
    for rule in reversed(_RULES):
        if rule.get("pid") and rule["pid"] != pid:
            continue
        needle = rule.get("needle") or ""
        if not needle or needle not in text:
            continue
        phrase = rule.get("phrase") or ""
        if phrase and phrase not in hits:
            hits.append(phrase)
        if len(hits) == 3:
            break
    return " ".join(hits)
