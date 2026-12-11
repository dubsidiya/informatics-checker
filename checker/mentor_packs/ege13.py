# -*- coding: utf-8 -*-
GUIDE = "Короткие правила этого номера. Каждая строка — одна типичная ошибка: что стоит в коде и на что менять.\nНе пиши решение целиком.\nЕсли в коде написано num_addresses // 2, look — num_addresses // 2, instead — num_addresses // 4. Не трогай другие строки.\nЕсли в коде написано left < right, look — left < right, instead — left <= right. Не трогай другие строки.\n"

_RULES = [{"pid": "ege13-200", "needle": "if left < right:", "look": "left < right", "instead": "left <= right", "avoid": "bin(b[0]).count(\"1\") + bin(b[1]).count(\"1\")", "share": True}, {"pid": "ege13-165", "needle": "print(ip_network(\"0.0.0.0/17\").num_addresses // 2)", "look": "num_addresses // 2", "instead": "num_addresses // 4", "avoid": "ip_network(\"0.0.0.0/17\").num_addresses // 2", "share": True}, {"pid": "ege13-157", "needle": "bits = \"{int(ip):032b}\"", "look": "\"{int(ip):032b}\"", "instead": "f\"{int(ip):032b}\"", "avoid": "ip_network(\"192.168.248.176/28\", strict=False)", "share": True}, {"pid": "ege13-150", "needle": "if na == nb:", "look": "na == nb", "instead": "na != nb", "avoid": "другие строки", "share": False}, {"pid": "ege13-135", "needle": "if na == nb:", "look": "na == nb", "instead": "na != nb", "avoid": "best = 33", "share": False}, {"pid": "ege13-126", "needle": "if net.network_address != need:", "look": "network_address != need", "instead": "network_address == need", "avoid": "best = max(best, net.num_addresses)", "share": True}, {"pid": "ege13-108", "needle": "if net.network_address != need:", "look": "network_address != need", "instead": "network_address == need", "avoid": "ip_network(f\"{host}/{prefix}\", strict=False)", "share": True}, {"pid": "ege13-100", "needle": "if net.network_address != need:", "look": "network_address != need", "instead": "network_address == need", "avoid": "print(min(ones))", "share": True}]

def notes(problem, source: str) -> str:
    hits = []
    seen = set()
    pid = getattr(problem, "id", "")
    text = source or ""
    for rule in _RULES:
        needle = rule.get("needle") or ""
        if needle and needle not in text:
            continue
        if rule.get("pid") not in ("", pid) and not rule.get("share"):
            continue
        look = rule["look"]
        instead = rule["instead"]
        avoid = rule.get("avoid") or "другие строки"
        key = (look, instead)
        if key in seen:
            continue
        seen.add(key)
        hits.append(
            "Если в коде написано "
            + look
            + ", look — "
            + look
            + ", instead — "
            + instead
            + ". Не трогай "
            + avoid
            + ". Коротко, без второй строки и без #."
        )
        if len(hits) == 3:
            break
    return " ".join(hits)
