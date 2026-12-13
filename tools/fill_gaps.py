# -*- coding: utf-8 -*-
"""Fill the exam numbers that are still under 40 real tasks.

Every accepted task is checked against answers.csv (or a fresh column when the
local column belongs to another topic) and then graded. Nothing is invented.
"""
from __future__ import annotations

import csv
import heapq
import json
import math
import os
import re
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

os.environ.setdefault("CHECKER_ENV", "test")
os.environ.setdefault("CHECKER_RUNNER", "local")
os.environ.setdefault("TEACHER_PIN", "test-teacher-pin")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import tools.import_ege_bank as bank
from checker.grade import grade_solution
from checker.models import Problem, TestCase
from checker.safety import find_forbidden

KP = ROOT / "ege2027kp"
DATA = ROOT / "data"
PROBLEMS = DATA / "problems.json"
MANIFEST = DATA / "solution_manifest.json"
FRESH_ANSWERS = Path("/tmp/poly/fresh/answers.csv")
WORDS_DOCX = Path("/tmp/poly/lo/ege10-words.docx")

EGE5_KEEP = set(bank.EGE5_KEEP)
HINTS = bank.HINTS["default"]
CAP = 45


def norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def ensure_break(text: str) -> str:
    if "\n" in text:
        return text
    text = re.sub(r"\?\s+", "?\n", text)
    text = re.sub(
        r"[ \t]+(?=(?:Напечатай|В ответе|Укажите|Определите|Найдите|Найди|Сколько|Для какого|Какой |Какое |Какая |Какие |Выпишите|Задание\s+\d+))",
        "\n",
        text,
    )
    text = re.sub(r"[ \t]+(?=\d+\.\s)", "\n", text)
    text = re.sub(r"[ \t]+(?=[а-яё]\))", "\n", text)
    text = re.sub(r"[ \t]+(?=(?:то номер|Для скольких|Для узла|и найди))", "\n", text)
    if "\n" not in text and ". " in text and len(text) > 80:
        idx = text.rfind(". ")
        if 30 < idx < len(text) - 12:
            text = text[: idx + 1] + "\n" + text[idx + 2 :]
    if "\n" not in text and ", " in text and len(text) > 90:
        idx = text.rfind(", ")
        if idx > 30:
            text = text[: idx + 1] + "\n" + text[idx + 2 :]
    return text


def drop_picture(text: str) -> str:
    if "рисун" not in text.lower() and "[pic]" not in text.lower():
        return text
    kept = []
    for part in re.split(r"(?<=[.!?])\s+", text):
        if "рисун" in part.lower() or "[pic]" in part.lower() or "см. рис" in part.lower():
            continue
        kept.append(part)
    cleaned = "\n".join(kept).strip()
    return cleaned or text


def load_column(path: Path, column: str) -> dict[int, str]:
    with path.open(encoding="cp1251", newline="") as handle:
        rows = list(csv.reader(handle))
    index = rows[0].index(column)
    found: dict[int, str] = {}
    for row in rows[1:]:
        if not row or not row[0].strip().isdigit() or index >= len(row):
            continue
        cell = row[index].strip()
        if not cell:
            continue
        lines = []
        for line in cell.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if "http" in stripped or "youtu" in stripped or "vk.com" in stripped:
                break
            lines.append(stripped)
        if lines:
            found[int(row[0])] = "\n".join(lines)
    return found


def same_tokens(left: str, right: str) -> bool:
    return bank.norm_ans(left) == bank.norm_ans(right)


def raw_problem(
    *,
    problem_id: str,
    title: str,
    topic: str,
    statement: str,
    answer: str,
    source: str,
    files: list[str],
    doc_name: str,
    number: int,
    tags: list[str],
    level: str = "средне",
) -> dict:
    statement = ensure_break(drop_picture(statement.strip()))
    shown = bank.normalize_out(answer)
    if shown and not shown.endswith("\n"):
        shown += "\n"
    test: dict = {"stdin": "", "stdout": shown, "hidden": True}
    if len(files) == 1:
        test["file"] = files[0]
    return {
        "id": problem_id,
        "title": title,
        "level": level,
        "topic": topic,
        "tags": tags,
        "statement": statement,
        "input_format": bank.input_label(files),
        "output_format": bank.output_label(statement, shown),
        "files": files,
        "examples": [],
        "tests": [test],
        "provenance": f"Сборник К. Ю. Полякова, задача {problem_id.split('-', 1)[-1]}. Файл ege2027kp/{doc_name}.",
        "author_created": False,
        "mistake_hints": HINTS,
        "fast_path": bank.FAST.get(int(m.group(1)) if (m := re.fullmatch(r"ЕГЭ (\d+)", topic)) else 0, "Сначала реши маленький пример из условия, потом перенеси тот же ход на все данные."),
        "archive_ref": f"ege2027kp/{doc_name}",
        "_source": source,
    }


def acceptable(raw: dict) -> bool:
    source = raw["_source"]
    if find_forbidden(source, allow_open=bool(raw["files"])):
        return False
    problem = Problem(
        id=raw["id"],
        title=raw["title"],
        level=raw["level"],
        topic=raw["topic"],
        statement=raw["statement"],
        input_format=raw["input_format"],
        output_format=raw["output_format"],
        tags=list(raw["tags"]),
        examples=[],
        tests=[TestCase(**item) for item in raw["tests"]],
        files=list(raw["files"]),
        provenance=raw["provenance"],
        author_created=False,
        mistake_hints=raw["mistake_hints"],
        fast_path=raw["fast_path"],
        archive_ref=raw["archive_ref"],
    )
    result = grade_solution(problem, source)
    return result.status == "ok"


def remember(bucket: list[dict], raw: dict, seen: set[str]) -> None:
    if raw["id"] in seen:
        return
    if len(raw["statement"]) < 70 or "\n" not in raw["statement"]:
        raw["statement"] = ensure_break(raw["statement"])
        if "\n" not in raw["statement"] and len(raw["statement"]) > 80:
            raw["statement"] = raw["statement"].replace(". ", ".\n", 1)
    if not acceptable(raw):
        return
    seen.add(raw["id"])
    bucket.append(raw)


def write_bytes(relative: str, payload: bytes) -> None:
    target = DATA / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.is_file():
        target.write_bytes(payload)


def docx_any(doc_name: str) -> dict[int, str]:
    bank.missing_picture = lambda _text: False
    bank.QUESTION_RE = re.compile(r".", re.S)
    return bank.docx_tasks(doc_name)


def last_int(stdout: str) -> str | None:
    tokens = re.findall(r"-?\d+(?:\.\d+)?", stdout or "")
    if not tokens:
        return None
    last = tokens[-1]
    if re.fullmatch(r"-?\d+\.0+", last):
        last = last.split(".", 1)[0]
    if re.fullmatch(r"-?\d+", last):
        return last
    return None


def wrap_last_number(source: str) -> str:
    return (
        "_show = print\n"
        "_buf = []\n"
        "def print(*args, sep=' ', end='\\n'):\n"
        "    _buf.append(sep.join(str(item) for item in args) + end)\n"
        + source.rstrip()
        + "\n"
        "import re\n"
        "_nums = re.findall(r'-?\\d+(?:\\.\\d+)?', ''.join(_buf))\n"
        "if _nums:\n"
        "    _last = _nums[-1]\n"
        "    if _last.endswith('.0') and _last[:-2].lstrip('-').isdigit():\n"
        "        _last = _last[:-2]\n"
        "    if _last.lstrip('-').isdigit():\n"
        "        _show(_last)\n"
    )


def wrap_last_nonbinary(source: str) -> str:
    return (
        "_show = print\n"
        "_buf = []\n"
        "def print(*args, sep=' ', end='\\n'):\n"
        "    _buf.append(sep.join(str(item) for item in args) + end)\n"
        + source.rstrip()
        + "\n"
        "import re\n"
        "_nums = [token for token in re.findall(r'\\d+', ''.join(_buf)) if any(ch in token for ch in '23456789')]\n"
        "if _nums:\n"
        "    _show(_nums[-1])\n"
    )


def run_source(source: str, files: dict[str, bytes] | None = None, timeout: float = 3.0):
    return bank.run_python(source, files or {}, timeout)


def add_wrapped_solutions(bucket, seen, *, topic: int, doc: str, column: dict[int, str], zip_name: str, prefix: str, limit: int) -> None:
    statements = docx_any(doc)
    archive = zipfile.ZipFile(KP / zip_name)
    have = sum(1 for item in bucket if item["topic"] == f"ЕГЭ {topic}")
    # existing catalog ids are in `seen`
    for name in archive.namelist():
        if have >= limit:
            break
        match = re.fullmatch(rf"{prefix}-(\d+)\.py", Path(name).name)
        if not match:
            continue
        number = int(match.group(1))
        problem_id = f"ege{topic}-{number}"
        if problem_id in seen or number not in statements or number not in column:
            continue
        source = bank.decode(archive.read(name)).replace("\ufeff", "")
        if "input(" in source or "turtle" in source:
            continue
        stdout, _stderr, code = run_source(source)
        if code != 0:
            continue
        answer = column[number].splitlines()[0].strip()
        if last_int(stdout) == answer:
            wrapped = wrap_last_number(source)
        else:
            tokens = re.findall(r"\d+", stdout)
            nonbin = [token for token in tokens if any(ch in token for ch in "23456789")]
            if not nonbin or nonbin[-1] != answer:
                continue
            wrapped = wrap_last_nonbinary(source)
        statement = statements[number]
        raw = raw_problem(
            problem_id=problem_id,
            title=f"ЕГЭ {topic}.{number} — задача сборника",
            topic=f"ЕГЭ {topic}",
            statement=statement,
            answer=answer,
            source=wrapped,
            files=[],
            doc_name=doc,
            number=topic,
            tags=[f"ege{topic}", "single_int_out"],
        )
        before = len(bucket)
        remember(bucket, raw, seen)
        have += len(bucket) - before


# --- ЕГЭ 1: shortest paths and timetables ---------------------------------


def parse_letter_graph(statement: str):
    lines = [line.strip() for line in statement.splitlines() if "|" in line]
    if len(lines) < 3:
        return None
    labels = [cell.strip() for cell in lines[0].split("|") if cell.strip()]
    if len(labels) < 3 or not all(re.fullmatch(r"[A-ZА-ЯЁ]", cell) for cell in labels):
        return None
    graph = {label: {} for label in labels}
    for line in lines[1:]:
        cells = [cell.strip() for cell in line.split("|")]
        if not cells or cells[0] not in graph:
            continue
        for label, cell in zip(labels, cells[1:]):
            if re.fullmatch(r"\d+", cell):
                weight = int(cell)
                graph[cells[0]][label] = weight
                graph[label][cells[0]] = weight
    if not any(graph[label] for label in graph):
        return None
    return graph


def shortest(graph: dict, start: str, goal: str) -> int | None:
    best = {start: 0}
    heap = [(0, start)]
    while heap:
        dist, node = heapq.heappop(heap)
        if dist != best.get(node):
            continue
        if node == goal:
            return dist
        for nxt, weight in graph.get(node, {}).items():
            alt = dist + weight
            if alt < best.get(nxt, 10**9):
                best[nxt] = alt
                heapq.heappush(heap, (alt, nxt))
    return None


def graph_source(graph: dict, start: str, goal: str) -> str:
    lines = ["graph = {"]
    for node in graph:
        pairs = ", ".join(f"{json.dumps(nxt)}: {weight}" for nxt, weight in sorted(graph[node].items()))
        lines.append(f"    {json.dumps(node)}: {{{pairs}}},")
    lines.append("}")
    lines.append("import heapq")
    lines.append("best = {%s: 0}" % json.dumps(start))
    lines.append("heap = [(0, %s)]" % json.dumps(start))
    lines.append("while heap:")
    lines.append("    dist, node = heapq.heappop(heap)")
    lines.append("    if dist != best.get(node):")
    lines.append("        continue")
    lines.append("    if node == %s:" % json.dumps(goal))
    lines.append("        print(dist)")
    lines.append("        break")
    lines.append("    for nxt, weight in graph.get(node, {}).items():")
    lines.append("        alt = dist + weight")
    lines.append("        if alt < best.get(nxt, 10 ** 9):")
    lines.append("            best[nxt] = alt")
    lines.append("            heapq.heappush(heap, (alt, nxt))")
    return "\n".join(lines) + "\n"


def constrained_shortest(graph: dict, start: str, goal: str, must: str | None, forbid: set[str]) -> int | None:
    best = None

    def walk(node: str, dist: int, seen: set[str]) -> None:
        nonlocal best
        if best is not None and dist >= best:
            return
        if node == goal:
            if must is None or must in seen:
                best = dist
            return
        for nxt, weight in graph.get(node, {}).items():
            if nxt in seen or nxt in forbid:
                continue
            seen.add(nxt)
            walk(nxt, dist + weight, seen)
            seen.remove(nxt)

    walk(start, 0, {start})
    return best


def constrained_source(graph: dict, start: str, goal: str, must: str | None, forbid: set[str]) -> str:
    body = graph_source(graph, start, goal)
    # Replace the heap search with a walk that can require and forbid vertices.
    return (
        body.split("import heapq", 1)[0]
        + "must = %s\nforbid = %s\nbest = None\n"
        % (json.dumps(must), json.dumps(sorted(forbid)))
        + "def walk(node, dist, seen):\n"
        + "    global best\n"
        + "    if best is not None and dist >= best:\n"
        + "        return\n"
        + "    if node == %s:\n" % json.dumps(goal)
        + "        if must is None or must in seen:\n"
        + "            best = dist\n"
        + "        return\n"
        + "    for nxt, weight in graph.get(node, {}).items():\n"
        + "        if nxt in seen or nxt in forbid:\n"
        + "            continue\n"
        + "        seen.add(nxt)\n"
        + "        walk(nxt, dist + weight, seen)\n"
        + "        seen.remove(nxt)\n"
        + "walk(%s, 0, {%s})\nprint(best)\n" % (json.dumps(start), json.dumps(start))
    )


def add_shortest_paths(bucket, seen, answers) -> None:
    tasks = docx_any("ege1.doc")
    added = 0
    for number, statement in sorted(tasks.items()):
        if added >= CAP or f"ege1-{number}" in seen or number not in answers:
            continue
        if "кратчайш" not in statement.lower():
            continue
        graph = parse_letter_graph(statement)
        if not graph:
            continue
        ends = re.search(r"пунктами\s+([A-ZА-ЯЁ])\s+и\s+([A-ZА-ЯЁ])", statement)
        if not ends:
            ends = re.search(r"из пункта\s+([A-ZА-ЯЁ])\s+в пункт\s+([A-ZА-ЯЁ])", statement)
        if not ends:
            continue
        start, goal = ends.group(1), ends.group(2)
        folded = statement.translate(str.maketrans("АВЕКМНОРСТХ", "ABEKMHOPCTX"))
        must = re.findall(r"(?<!не )проходящего через пункт\s+([A-Z])", folded)
        forbid = set(re.findall(r"не проходящего через пункт\s+([A-Z])", folded))
        graph = parse_letter_graph(folded) or graph
        ends = re.search(r"пунктами\s+([A-Z])\s+и\s+([A-Z])", folded) or ends
        start, goal = ends.group(1), ends.group(2)
        if must or forbid:
            dist = constrained_shortest(graph, start, goal, must[0] if must else None, forbid)
            source = constrained_source(graph, start, goal, must[0] if must else None, forbid)
        else:
            dist = shortest(graph, start, goal)
            source = graph_source(graph, start, goal)
        if dist is None:
            continue
        answer = answers[number].split()[0]
        if str(dist) != answer:
            options = re.findall(r"(\d+)\)\s*(\d+)", statement)
            choice = next((opt for opt, value in options if value == str(dist)), None)
            if choice != answer:
                continue
            printed = choice
        else:
            printed = str(dist)
        raw = raw_problem(
            problem_id=f"ege1-{number}",
            title=f"ЕГЭ 1.{number} — кратчайший путь",
            topic="ЕГЭ 1",
            statement=statement,
            answer=printed,
            source=source,
            files=[],
            doc_name="ege1.doc",
            number=1,
            tags=["ege1", "single_int_out"],
        )
        # The option branch above is awkward if printed != dist. Rebuild simply.
        if printed != str(dist):
            continue
        before = len(bucket)
        remember(bucket, raw, seen)
        added += len(bucket) - before


def to_minutes(stamp: str) -> int:
    hour, minute = stamp.split(":")
    return int(hour) * 60 + int(minute)


def split_cities(blob: str, cities: set[str]):
    for city in sorted(cities, key=len, reverse=True):
        if blob.startswith(city) and blob[len(city):] in cities:
            return city, blob[len(city):]
    return None


def parse_timetable(statement: str):
    cities: set[str] = set()
    trips = []
    glued = []
    for line in statement.splitlines():
        times = re.findall(r"\d{1,2}:\d{2}", line)
        if len(times) != 2:
            continue
        words = re.findall(r"[А-ЯЁ]{3,}", re.sub(r"\d{1,2}:\d{2}", " ", line))
        if len(words) == 2:
            cities.update(words)
            trips.append((words[0], words[1], times[0], times[1]))
        elif len(words) == 1:
            glued.append((words[0], times[0], times[1]))
    for blob, depart, arrive in glued:
        pair = split_cities(blob, cities)
        if pair:
            trips.append((pair[0], pair[1], depart, arrive))
    start = re.search(r"пришел в\s+(\d{1,2}:\d{2})", statement) or re.search(r"\((\d{1,2}:\d{2})\)", statement)
    origin = re.search(r"(?:аэропорту|посёлка|поселка|станци\w*|пункта)\s+([А-ЯЁ]{3,})", statement)
    dest = re.search(r"(?:попасть в аэропорт|попасть в пункт|оказаться в пункте)\s+([А-ЯЁ]{3,})", statement) or re.search(r"в пункте\s+([А-ЯЁ]{3,})", statement)
    if not trips or not start or not origin or not dest:
        return None
    return trips, origin.group(1), dest.group(1), start.group(1)


def earliest(trips, origin: str, dest: str, start: str) -> str | None:
    best = {origin: to_minutes(start)}
    heap = [(best[origin], origin)]
    while heap:
        moment, place = heapq.heappop(heap)
        if moment != best.get(place):
            continue
        if place == dest and not (place == origin and moment == to_minutes(start)):
            hour, minute = divmod(moment, 60)
            return f"{hour}:{minute:02d}" if False else f"{hour:02d}:{minute:02d}".lstrip("0") if hour < 10 else f"{hour}:{minute:02d}"
        for src, dst, depart, arrive in trips:
            if src != place:
                continue
            leave = to_minutes(depart)
            land = to_minutes(arrive)
            if leave >= moment and land < best.get(dst, 10**9):
                best[dst] = land
                heapq.heappush(heap, (land, dst))
    if dest in best and not (dest == origin):
        hour, minute = divmod(best[dest], 60)
        text = f"{hour}:{minute:02d}"
        return text[1:] if text.startswith("0") else text
    return None


def add_timetables(bucket, seen, answers) -> None:
    tasks = docx_any("ege1.doc")
    for number, statement in sorted(tasks.items()):
        if f"ege1-{number}" in seen or number not in answers:
            continue
        if "расписан" not in statement.lower():
            continue
        parsed = parse_timetable(statement)
        if not parsed:
            continue
        trips, origin, dest, start = parsed
        arrival = earliest(trips, origin, dest, start)
        if not arrival:
            continue
        options = re.findall(r"(\d+)\)\s*(\d{1,2}:\d{2})", statement)
        choice = next((opt for opt, stamp in options if stamp == arrival or stamp.lstrip("0") == arrival.lstrip("0")), None)
        answer = answers[number].split()[0]
        if choice != answer:
            continue
        payload = repr([(a, b, c, d) for a, b, c, d in trips])
        source = (
            "trips = " + payload + "\n"
            "def minutes(stamp):\n"
            "    hour, minute = stamp.split(':')\n"
            "    return int(hour) * 60 + int(minute)\n"
            f"origin, dest, start = {origin!r}, {dest!r}, {start!r}\n"
            "best = {origin: minutes(start)}\n"
            "heap = [(best[origin], origin)]\n"
            "import heapq\n"
            "while heap:\n"
            "    moment, place = heapq.heappop(heap)\n"
            "    if moment != best.get(place):\n"
            "        continue\n"
            "    for src, dst, depart, arrive in trips:\n"
            "        if src != place:\n"
            "            continue\n"
            "        leave, land = minutes(depart), minutes(arrive)\n"
            "        if leave >= moment and land < best.get(dst, 10 ** 9):\n"
            "            best[dst] = land\n"
            "            heapq.heappush(heap, (land, dst))\n"
            "hour, minute = divmod(best[dest], 60)\n"
            "stamp = f'{hour}:{minute:02d}'\n"
            f"options = { {opt: stamp for opt, stamp in options}!r }\n"
            "for opt, value in options.items():\n"
            "    if value == stamp or value.lstrip('0') == stamp.lstrip('0'):\n"
            "        print(opt)\n"
        )
        raw = raw_problem(
            problem_id=f"ege1-{number}",
            title=f"ЕГЭ 1.{number} — расписание",
            topic="ЕГЭ 1",
            statement=statement,
            answer=choice,
            source=source,
            files=[],
            doc_name="ege1.doc",
            number=1,
            tags=["ege1", "single_int_out"],
        )
        remember(bucket, raw, seen)


# --- ЕГЭ 10: word search ----------------------------------------------------


def literary_texts() -> dict[str, str]:
    archive = zipfile.ZipFile(KP / "10data.zip")
    found = {}
    for name in archive.namelist():
        if name.lower().endswith(".txt"):
            found[Path(name).stem.lower()] = archive.read(name).decode("cp1251", "replace")
    return found


def word_count(text: str, word: str, mode: str) -> int:
    if mode == "any":
        pattern = r"(?i)(?<![А-Яа-яЁёA-Za-z])" + re.escape(word) + r"(?![А-Яа-яЁёA-Za-z])"
    else:
        pattern = r"(?<![А-Яа-яЁёA-Za-z])" + re.escape(word) + r"(?![А-Яа-яЁёA-Za-z])"
    return len(re.findall(pattern, text))


def add_word_search(bucket, seen, answers) -> None:
    original = bank.ensure_docx
    bank.ensure_docx = lambda _name: WORDS_DOCX
    try:
        tasks = docx_any("ege10-words.doc")
    finally:
        bank.ensure_docx = original
    files = literary_texts()
    added = 0
    for number, statement in sorted(tasks.items()):
        if added >= CAP or number not in answers:
            continue
        mention = re.search(r"(10[-A-Za-z0-9]+)", statement)
        if not mention:
            continue
        key = re.sub(r"\.(txt|docx|doc|odt)$", "", mention.group(1).lower())
        if key not in files:
            continue
        head = re.split(r"Другие формы|такие как", statement)[0]
        if "строчной" in statement.lower():
            mode = "lower"
        elif "заглавной" in statement.lower():
            mode = "upper"
        else:
            mode = "any"
        words = [item.strip() for item in re.findall(r"«([^»]{1,40})»", head) if item.strip() and " " not in item.strip()]
        forms = []
        used = set()
        for word in words:
            token = word.casefold() if mode == "any" else word
            if token not in used:
                used.add(token)
                forms.append(word)
        if not forms:
            continue
        if mode == "any":
            total = word_count(files[key], forms[0], "any")
            pattern_word = forms[0]
            flags = "(?i)"
        else:
            total = sum(word_count(files[key], word, mode) for word in forms)
            pattern_word = forms[0]
            flags = ""
        if str(total) != answers[number].split()[0]:
            continue
        real_name = key + ".txt" if not any(ch.isupper() for ch in mention.group(1)) else mention.group(1)
        # Keep a readable real filename. The zip stems are already the public names.
        filename = f"{key}.txt"
        # Preserve the original stem case when the statement names a txt.
        named = re.search(r"(10[-A-Za-z0-9]+\.txt)", statement, re.I)
        if named:
            filename = named.group(1)
        relative = f"ege10/{filename}"
        write_bytes(relative, files[key].encode("utf-8"))
        source = (
            "import re\n"
            f"text = open({filename!r}, encoding='utf-8').read()\n"
            f"words = {forms!r}\n"
            "total = 0\n"
            "seen = set()\n"
            "for word in words:\n"
            f"    token = word.casefold() if {mode == 'any'!r} else word\n"
            "    if token in seen:\n"
            "        continue\n"
            "    seen.add(token)\n"
            f"    flags = re.I if {mode == 'any'!r} else 0\n"
            "    total += len(re.findall(r'(?<![А-Яа-яЁёA-Za-z])' + re.escape(word) + r'(?![А-Яа-яЁёA-Za-z])', text, flags))\n"
            "print(total)\n"
        )
        # silence unused
        del pattern_word, flags
        raw = raw_problem(
            problem_id=f"ege10-{number}",
            title=f"ЕГЭ 10.{number} — поиск слова",
            topic="ЕГЭ 10",
            statement=statement + f"\nФайл приложен в кодировке UTF-8 под именем {filename}.",
            answer=str(total),
            source=source,
            files=[relative],
            doc_name="ege10.doc",
            number=10,
            tags=["ege10", "file_input", "single_int_out"],
        )
        raw["provenance"] = (
            f"Сборник К. Ю. Полякова, поиск в тексте, задача {number}. "
            "Формулировка с kpolyakov.spb.ru/download/ege10.doc; локальный ege2027kp/ege10.doc — это другая тема (IP-адреса, в банке это ЕГЭ 13)."
        )
        before = len(bucket)
        remember(bucket, raw, seen)
        added += len(bucket) - before


# --- ЕГЭ 6: turtle ----------------------------------------------------------


def turtle_algorithm(statement: str) -> str | None:
    text = statement.replace("ё", "е").replace("Ё", "Е")
    match = re.search(r"алгоритм[а]?:\s*(.+)", text, re.S)
    if not match or "Повтори" not in match.group(1):
        return None
    body = re.split(r"\n\s*(?:Определите|Найдите|Укажите|Сколько)", match.group(1))[0]
    return re.sub(r"\s+", " ", body).strip()


def turtle_segments(body: str, angle0: float):
    source = body.replace("ё", "е").replace("Ё", "Е")
    pos = 0
    x = y = 0.0
    angle = angle0
    pen = True
    segments = []

    def walk(step: int) -> None:
        nonlocal x, y
        rad = math.radians(angle)
        nx = round(x + step * math.cos(rad), 8)
        ny = round(y + step * math.sin(rad), 8)
        if pen:
            segments.append((round(x, 8), round(y, 8), nx, ny))
        x, y = nx, ny

    def parse(limit: int) -> None:
        nonlocal angle, pen, pos, source
        while pos < limit:
            while pos < limit and source[pos] == " ":
                pos += 1
            if pos >= limit:
                return
            if source.startswith("Повтори ", pos):
                match = re.match(r"Повтори (\d+) \[", source[pos:])
                if not match:
                    pos += 1
                    continue
                times = int(match.group(1))
                start = pos + match.end()
                depth = 1
                cursor = start
                while cursor < len(source) and depth:
                    if source[cursor] == "[":
                        depth += 1
                    elif source[cursor] == "]":
                        depth -= 1
                    cursor += 1
                inner = source[start : cursor - 1]
                saved = (source, pos)
                for _ in range(times):
                    source = inner
                    pos = 0
                    parse(len(inner))
                source, pos = saved
                pos = cursor
                continue
            moved = False
            for pattern, sign in ((r"Вперед (-?\d+)", 1), (r"Назад (-?\d+)", -1)):
                match = re.match(pattern, source[pos:])
                if match:
                    walk(sign * int(match.group(1)))
                    pos += match.end()
                    moved = True
                    break
            if moved:
                continue
            match = re.match(r"Направо (-?\d+)", source[pos:])
            if match:
                angle = (angle - int(match.group(1))) % 360
                pos += match.end()
                continue
            match = re.match(r"Налево (-?\d+)", source[pos:])
            if match:
                angle = (angle + int(match.group(1))) % 360
                pos += match.end()
                continue
            if source.startswith("Поднять хвост", pos):
                pen = False
                pos += len("Поднять хвост")
                continue
            if source.startswith("Опустить хвост", pos):
                pen = True
                pos += len("Опустить хвост")
                continue
            pos += 1

    parse(len(source))
    return segments


def interior_points(segments) -> int | None:
    if not segments:
        return None
    polygons = []
    current = [(segments[0][0], segments[0][1])]
    for x1, y1, x2, y2 in segments:
        if abs(current[-1][0] - x1) > 1e-5 or abs(current[-1][1] - y1) > 1e-5:
            current = [(x1, y1)]
        current.append((x2, y2))
        if len(current) >= 4 and abs(current[0][0] - current[-1][0]) < 1e-5 and abs(current[0][1] - current[-1][1]) < 1e-5:
            polygons.append(current[:-1])
            current = [(x2, y2)]
    unique = []
    used = set()
    for poly in polygons:
        key = tuple(sorted((round(px, 4), round(py, 4)) for px, py in poly))
        if key not in used:
            used.add(key)
            unique.append(poly)
    if not unique:
        return None

    def inside(px: float, py: float, poly) -> bool:
        count = 0
        size = len(poly)
        for index in range(size):
            x1, y1 = poly[index]
            x2, y2 = poly[(index + 1) % size]
            cross = (px - x1) * (y2 - y1) - (py - y1) * (x2 - x1)
            if abs(cross) < 1e-5:
                dot = (px - x1) * (x2 - x1) + (py - y1) * (y2 - y1)
                if -1e-6 <= dot <= (x2 - x1) ** 2 + (y2 - y1) ** 2 + 1e-6:
                    return False
            if (y1 > py) != (y2 > py):
                xint = (x2 - x1) * (py - y1) / (y2 - y1) + x1
                if xint > px + 1e-7:
                    count += 1
        return count % 2 == 1

    xs = [px for poly in unique for px, _py in poly]
    ys = [py for poly in unique for _px, py in poly]
    total = 0
    for px in range(math.floor(min(xs)) - 1, math.ceil(max(xs)) + 2):
        for py in range(math.floor(min(ys)) - 1, math.ceil(max(ys)) + 2):
            if any(inside(float(px), float(py), poly) for poly in unique):
                total += 1
    return total


TURTLE_SOURCE = '''
import math, re
body = BODY
angle = ANGLE
source = body.replace("ё", "е")
pos = 0
x = y = 0.0
pen = True
segments = []

def walk(step):
    global x, y
    rad = math.radians(angle)
    nx = round(x + step * math.cos(rad), 8)
    ny = round(y + step * math.sin(rad), 8)
    if pen:
        segments.append((round(x, 8), round(y, 8), nx, ny))
    x, y = nx, ny

def parse(limit):
    global angle, pen, pos, source
    while pos < limit:
        while pos < limit and source[pos] == " ":
            pos += 1
        if pos >= limit:
            return
        if source.startswith("Повтори ", pos):
            match = re.match(r"Повтори (\\d+) \\[", source[pos:])
            if not match:
                pos += 1
                continue
            times = int(match.group(1))
            start = pos + match.end()
            depth = 1
            cursor = start
            while cursor < len(source) and depth:
                if source[cursor] == "[":
                    depth += 1
                elif source[cursor] == "]":
                    depth -= 1
                cursor += 1
            inner = source[start:cursor - 1]
            saved = (source, pos)
            for _ in range(times):
                source = inner
                pos = 0
                parse(len(inner))
            source, pos = saved
            pos = cursor
            continue
        match = re.match(r"Вперед (-?\\d+)", source[pos:])
        if match:
            walk(int(match.group(1))); pos += match.end(); continue
        match = re.match(r"Назад (-?\\d+)", source[pos:])
        if match:
            walk(-int(match.group(1))); pos += match.end(); continue
        match = re.match(r"Направо (-?\\d+)", source[pos:])
        if match:
            angle = (angle - int(match.group(1))) % 360; pos += match.end(); continue
        match = re.match(r"Налево (-?\\d+)", source[pos:])
        if match:
            angle = (angle + int(match.group(1))) % 360; pos += match.end(); continue
        if source.startswith("Поднять хвост", pos):
            pen = False; pos += len("Поднять хвост"); continue
        if source.startswith("Опустить хвост", pos):
            pen = True; pos += len("Опустить хвост"); continue
        pos += 1

parse(len(source))
polygons = []
current = [(segments[0][0], segments[0][1])] if segments else []
for x1, y1, x2, y2 in segments:
    if abs(current[-1][0] - x1) > 1e-5 or abs(current[-1][1] - y1) > 1e-5:
        current = [(x1, y1)]
    current.append((x2, y2))
    if len(current) >= 4 and abs(current[0][0] - current[-1][0]) < 1e-5 and abs(current[0][1] - current[-1][1]) < 1e-5:
        polygons.append(current[:-1])
        current = [(x2, y2)]
unique = []
used = set()
for poly in polygons:
    key = tuple(sorted((round(px, 4), round(py, 4)) for px, py in poly))
    if key not in used:
        used.add(key)
        unique.append(poly)

def inside(px, py, poly):
    count = 0
    size = len(poly)
    for index in range(size):
        x1, y1 = poly[index]
        x2, y2 = poly[(index + 1) % size]
        cross = (px - x1) * (y2 - y1) - (py - y1) * (x2 - x1)
        if abs(cross) < 1e-5:
            dot = (px - x1) * (x2 - x1) + (py - y1) * (y2 - y1)
            if -1e-6 <= dot <= (x2 - x1) ** 2 + (y2 - y1) ** 2 + 1e-6:
                return False
        if (y1 > py) != (y2 > py):
            xint = (x2 - x1) * (py - y1) / (y2 - y1) + x1
            if xint > px + 1e-7:
                count += 1
    return count % 2 == 1

xs = [px for poly in unique for px, py in poly]
ys = [py for poly in unique for px, py in poly]
total = 0
for px in range(math.floor(min(xs)) - 1, math.ceil(max(xs)) + 2):
    for py in range(math.floor(min(ys)) - 1, math.ceil(max(ys)) + 2):
        if any(inside(float(px), float(py), poly) for poly in unique):
            total += 1
print(total)
'''


def add_turtles(bucket, seen, answers) -> None:
    tasks = docx_any("ege6.doc")
    added = 0
    for number, statement in sorted(tasks.items()):
        if added >= CAP or f"ege6-{number}" in seen or number not in answers:
            continue
        if "целочисл" not in statement.lower() and "целых координат" not in statement.lower():
            continue
        algorithm = turtle_algorithm(statement)
        if not algorithm:
            continue
        angle = 0.0 if "абсцисс" in statement.replace("ё", "е").lower() else 90.0
        count = interior_points(turtle_segments(algorithm, angle))
        if str(count) != answers[number].split()[0]:
            continue
        note = (
            "\nСтарт в точке (0, 0). В начале голова смотрит вдоль положительного направления "
            + ("оси абсцисс." if angle == 0 else "оси ординат.")
            + " Хвост опущен, если в командах не сказано иначе. Считаются точки с целыми координатами строго внутри контура, точки на линии не входят."
        )
        source = TURTLE_SOURCE.replace("BODY", repr(algorithm)).replace("ANGLE", repr(angle))
        raw = raw_problem(
            problem_id=f"ege6-{number}",
            title=f"ЕГЭ 6.{number} — черепаха",
            topic="ЕГЭ 6",
            statement=statement + note,
            answer=str(count),
            source=source,
            files=[],
            doc_name="ege6.doc",
            number=6,
            tags=["ege6", "single_int_out"],
        )
        before = len(bucket)
        remember(bucket, raw, seen)
        added += len(bucket) - before


# --- ЕГЭ 18 -----------------------------------------------------------------


def robot_grid(payload: bytes, suffix: str):
    if suffix == ".csv":
        text = payload.decode("utf-8", "replace")
        grid = []
        for line in text.splitlines():
            if not line.strip():
                continue
            grid.append([int(float(item)) for item in line.replace(",", ";").split(";") if item.strip()])
        return grid
    book = __import__("xlrd").open_workbook(file_contents=payload)
    sheet = book.sheet_by_index(0)
    grid = []
    for row in range(sheet.nrows):
        values = []
        for col in range(sheet.ncols):
            value = sheet.cell_value(row, col)
            if value == "":
                continue
            if not isinstance(value, (int, float)):
                return None
            values.append(int(value))
        if values:
            grid.append(values)
    if not grid or len({len(row) for row in grid}) != 1:
        return None
    return grid


def robot_answer(grid) -> str | None:
    rows, cols = len(grid), len(grid[0])
    inf = 10**18
    mx = [[-inf] * cols for _ in range(rows)]
    mn = [[inf] * cols for _ in range(rows)]
    mx[rows - 1][0] = mn[rows - 1][0] = grid[rows - 1][0]
    for row in range(rows - 1, -1, -1):
        for col in range(cols):
            if row == rows - 1 and col == 0:
                continue
            choices = []
            if col and mx[row][col - 1] != -inf:
                choices.append((mx[row][col - 1], mn[row][col - 1]))
            if row + 1 < rows and mx[row + 1][col] != -inf:
                choices.append((mx[row + 1][col], mn[row + 1][col]))
            if choices:
                mx[row][col] = grid[row][col] + max(item[0] for item in choices)
                mn[row][col] = grid[row][col] + min(item[1] for item in choices)
    if mx[0][cols - 1] <= -inf // 2:
        return None
    return f"{mx[0][cols - 1]} {mn[0][cols - 1]}"


def robot_with_rule(grid, value, wall) -> str | None:
    rows, cols = len(grid), len(grid[0])
    if wall(grid[rows - 1][0]) or wall(grid[0][cols - 1]):
        return None
    inf = 10**18
    mx = [[-inf] * cols for _ in range(rows)]
    mn = [[inf] * cols for _ in range(rows)]
    mx[rows - 1][0] = mn[rows - 1][0] = value(grid[rows - 1][0])
    for row in range(rows - 1, -1, -1):
        for col in range(cols):
            if wall(grid[row][col]):
                continue
            if row == rows - 1 and col == 0:
                continue
            choices = []
            if col and mx[row][col - 1] != -inf:
                choices.append((mx[row][col - 1], mn[row][col - 1]))
            if row + 1 < rows and mx[row + 1][col] != -inf:
                choices.append((mx[row + 1][col], mn[row + 1][col]))
            if choices:
                cell = value(grid[row][col])
                mx[row][col] = cell + max(item[0] for item in choices)
                mn[row][col] = cell + min(item[1] for item in choices)
    if mx[0][cols - 1] <= -inf // 2:
        return None
    return f"{mx[0][cols - 1]} {mn[0][cols - 1]}"


def robot_variant(grid, low: str):
    if "только с тех клеток, где количество монет чётно" in low:
        got = robot_with_rule(grid, lambda cell: cell if cell % 2 == 0 else 0, lambda cell: False)
        return got, "Берутся монеты только из клеток с чётным числом, в нечётной клетке берётся 0.", "return cell if cell % 2 == 0 else 0", "return False"
    if "только с тех клеток, где количество монет нечётно" in low:
        got = robot_with_rule(grid, lambda cell: cell if cell % 2 else 0, lambda cell: False)
        return got, "Берутся монеты только из клеток с нечётным числом, в чётной клетке берётся 0.", "return cell if cell % 2 else 0", "return False"
    capacity = re.search(r"вместимостью\s+(\d+)", low)
    if capacity and "контейнер" in low:
        size = int(capacity.group(1))
        got = robot_with_rule(grid, lambda cell, size=size: (cell // size) * size, lambda cell: False)
        return got, f"С клетки берётся наибольшее число контейнеров вместимостью {size}: (число // {size}) * {size}.", f"return (cell // {size}) * {size}", "return False"
    if "стена" in low and "кратно 3" in low:
        got = robot_with_rule(
            grid,
            lambda cell: 0 if 100 < cell < 500 else (cell if cell % 3 == 0 or cell % 4 == 0 else 0),
            lambda cell: 100 < cell < 500,
        )
        return got, "Клетка со значением больше 100 и меньше 500 — стена, на неё заходить нельзя. Иначе берутся все монеты, если их число кратно 3 или 4, иначе 0.", "return cell if cell % 3 == 0 or cell % 4 == 0 else 0", "return 100 < cell < 500"
    return None


def add_robots(bucket, seen, answers) -> None:
    tasks = docx_any("ege18.doc")
    archive = zipfile.ZipFile(KP / "18data.zip")
    names = set(archive.namelist())
    added = 0
    for number, statement in sorted(tasks.items()):
        if added >= CAP or f"ege18-{number}" in seen or number not in answers:
            continue
        low = statement.lower()
        if "вверх" not in low or "вправо" not in low or "диаг" in low:
            continue
        found = re.findall(r"(18[-\w]*\.(?:xls|csv))", statement)
        match = None if not found else type("M", (), {"group": lambda self, _i: found[-1]})()
        if not match:
            continue
        filename = match.group(1)
        if filename not in names and filename.endswith(".csv"):
            filename = filename.replace(".csv", ".xls")
        if filename not in names:
            continue
        grid = robot_grid(archive.read(filename), Path(filename).suffix.lower())
        if not grid:
            continue
        got = robot_answer(grid)
        rule_note = "В каждую клетку прибавляется записанное в ней число."
        value_code = "return cell"
        wall_code = "return False"
        if not got or not same_tokens(got, answers[number]):
            variant = robot_variant(grid, low)
            if not variant:
                continue
            got, rule_note, value_code, wall_code = variant
            if not got or not same_tokens(got, answers[number]):
                continue
        csv_name = Path(filename).stem + ".csv"
        payload = "\n".join(";".join(str(cell) for cell in row) for row in grid).encode("utf-8")
        relative = f"ege18/{csv_name}"
        write_bytes(relative, payload)
        source = (
            "def cell_value(cell):\n"
            f"    {value_code}\n"
            "def wall(cell):\n"
            f"    {wall_code}\n"
            "grid = []\n"
            f"for line in open({csv_name!r}):\n"
            "    if line.strip():\n"
            "        grid.append([int(item) for item in line.replace(',', ';').split(';') if item.strip()])\n"
            "rows, cols = len(grid), len(grid[0])\n"
            "inf = 10 ** 18\n"
            "mx = [[-inf] * cols for _ in range(rows)]\n"
            "mn = [[inf] * cols for _ in range(rows)]\n"
            "mx[rows - 1][0] = mn[rows - 1][0] = cell_value(grid[rows - 1][0])\n"
            "for row in range(rows - 1, -1, -1):\n"
            "    for col in range(cols):\n"
            "        if wall(grid[row][col]):\n"
            "            continue\n"
            "        if row == rows - 1 and col == 0:\n"
            "            continue\n"
            "        choices = []\n"
            "        if col and mx[row][col - 1] != -inf:\n"
            "            choices.append((mx[row][col - 1], mn[row][col - 1]))\n"
            "        if row + 1 < rows and mx[row + 1][col] != -inf:\n"
            "            choices.append((mx[row + 1][col], mn[row + 1][col]))\n"
            "        if choices:\n"
            "            cell = cell_value(grid[row][col])\n"
            "            mx[row][col] = cell + max(item[0] for item in choices)\n"
            "            mn[row][col] = cell + min(item[1] for item in choices)\n"
            "print(mx[0][cols - 1], mn[0][cols - 1])\n"
        )
        note = (
            f"\nТаблица из файла {match.group(1)} приложена как {csv_name}: "
            "первая строка файла — верх таблицы. Робот стартует в левой нижней клетке и может шагать только вверх или вправо, в правую верхнюю клетку.\n"
            + rule_note
            + "\nНапечатай максимальную сумму, затем минимальную."
        )
        raw = raw_problem(
            problem_id=f"ege18-{number}",
            title=f"ЕГЭ 18.{number} — робот",
            topic="ЕГЭ 18",
            statement=statement.split("Типовой")[0].strip() + note,
            answer=got,
            source=source,
            files=[relative],
            doc_name="ege18.doc",
            number=18,
            tags=["ege18", "file_input", "two_int_out"],
        )
        before = len(bucket)
        remember(bucket, raw, seen)
        added += len(bucket) - before


# --- ЕГЭ 22 -----------------------------------------------------------------


def load_processes(payload: bytes):
    book = __import__("xlrd").open_workbook(file_contents=payload)
    sheet = book.sheet_by_index(0)
    procs = {}
    for row in range(1, sheet.nrows):
        try:
            pid = int(float(sheet.cell_value(row, 0)))
            duration = int(float(sheet.cell_value(row, 1)))
        except (TypeError, ValueError):
            return None
        raw = sheet.cell_value(row, 2) if sheet.ncols > 2 else 0
        if "?" in str(raw):
            return None
        deps = []
        for part in str(raw).replace(",", ";").split(";"):
            part = part.strip()
            if not part:
                continue
            try:
                dep = int(float(part))
            except ValueError:
                return None
            if dep:
                deps.append(dep)
        procs[pid] = (duration, deps)
    return procs or None


def schedule(procs: dict, mode: str) -> dict[int, tuple[int, int]] | None:
    memo: dict[int, int] = {}

    def start(pid: int, seen: frozenset) -> int:
        if pid in memo:
            return memo[pid]
        if pid not in procs or pid in seen:
            return 0
        _duration, deps = procs[pid]
        values = [start(dep, seen | {pid}) + procs[dep][0] for dep in deps if dep in procs]
        base = (max(values) if mode == "and" else min(values)) if values else 0
        memo[pid] = base
        return base

    spans = {}
    for pid, (duration, _deps) in procs.items():
        begin = start(pid, frozenset())
        spans[pid] = (begin, begin + duration)
    return spans


def process_source(csv_name: str, mode: str, kind: str) -> str:
    combine = "max" if mode == "and" else "min"
    tail = {
        "finish": "print(max(finish for _pid, finish in spans.values()))\n",
        "last": "print(max(spans, key=lambda pid: (spans[pid][0], -pid)))\n",
        "peak": (
            "events = {}\n"
            "for begin, finish in spans.values():\n"
            "    events[begin] = events.get(begin, 0) + 1\n"
            "    events[finish] = events.get(finish, 0) - 1\n"
            "current = peak = 0\n"
            "for moment in sorted(events):\n"
            "    current += events[moment]\n"
            "    peak = max(peak, current)\n"
            "print(peak)\n"
        ),
    }[kind]
    return (
        "procs = {}\n"
        f"for line in open({csv_name!r}, encoding='utf-8'):\n"
        "    if not line.strip() or line.startswith('ID'):\n"
        "        continue\n"
        "    pid, duration, deps = line.strip().split(';')\n"
        "    parents = [int(item) for item in deps.split(',') if item and int(item)]\n"
        "    procs[int(pid)] = (int(duration), parents)\n"
        "memo = {}\n"
        "def start(pid, seen):\n"
        "    if pid in memo:\n"
        "        return memo[pid]\n"
        "    if pid not in procs or pid in seen:\n"
        "        return 0\n"
        "    parents = procs[pid][1]\n"
        f"    values = [start(dep, seen | {{pid}}) + procs[dep][0] for dep in parents if dep in procs]\n"
        f"    memo[pid] = {combine}(values) if values else 0\n"
        "    return memo[pid]\n"
        "spans = {}\n"
        "for pid, (duration, parents) in procs.items():\n"
        "    begin = start(pid, frozenset())\n"
        "    spans[pid] = (begin, begin + duration)\n"
        + tail
    )


def add_processes(bucket, seen, answers) -> None:
    tasks = docx_any("ege22.doc")
    archive = zipfile.ZipFile(KP / "22data.zip")
    added = 0
    for number, statement in sorted(tasks.items()):
        if added >= CAP or f"ege22-{number}" in seen or number not in answers:
            continue
        match = re.search(r"(22-\d+\.xls)", statement)
        if not match or match.group(1) not in archive.namelist():
            continue
        low = statement.lower()
        example = low[low.find("типовой") :] if "типовой" in low else ""
        if "обоих" in example or "всех перечислен" in example or "после завершения всех" in example:
            mode = "and"
        elif "или" in example:
            mode = "or"
        else:
            mode = "and"
        procs = load_processes(archive.read(match.group(1)))
        if not procs:
            continue
        spans = schedule(procs, mode)
        if not spans:
            continue
        if "минимальное время" in low or "выполнить все процессы" in low:
            kind = "finish"
            got = str(max(finish for _begin, finish in spans.values()))
            rule = "Процесс стартует после " + ("завершения всех перечисленных предшественников." if mode == "and" else "самого раннего из перечисленных предшественников.")
        elif "начать сво" in low and "последним" in low:
            kind = "last"
            got = str(max(spans, key=lambda pid: (spans[pid][0], -pid)))
            rule = "Нужен ID процесса с самым поздним возможным стартом."
        elif "максимальное количество процессов" in low and ("параллельно" in low or "одновремен" in low):
            kind = "peak"
            events: dict[int, int] = defaultdict(int)
            for begin, finish in spans.values():
                events[begin] += 1
                events[finish] -= 1
            current = peak = 0
            for moment in sorted(events):
                current += events[moment]
                peak = max(peak, current)
            got = str(peak)
            rule = "Процессы стартуют сразу, как только предшественники закончены. Нужен максимум одновременно идущих процессов."
        else:
            continue
        if got != answers[number].split()[0]:
            continue
        csv_name = Path(match.group(1)).stem + ".csv"
        lines = ["ID;время;зависимости"]
        for pid, (duration, deps) in sorted(procs.items()):
            lines.append(f"{pid};{duration};{','.join(str(dep) for dep in deps) or '0'}")
        relative = f"ege22/{csv_name}"
        write_bytes(relative, ("\n".join(lines) + "\n").encode("utf-8"))
        note = (
            f"\nТаблица из {match.group(1)} приложена как {csv_name}. "
            "Столбцы: ID процесса, время в миллисекундах, ID предшественников через запятую (0 — нет).\n"
            + rule
            + "\nНезависимые процессы идут параллельно."
        )
        body = statement.split("Типовой")[0].strip()
        raw = raw_problem(
            problem_id=f"ege22-{number}",
            title=f"ЕГЭ 22.{number} — процессы",
            topic="ЕГЭ 22",
            statement=body + note,
            answer=got,
            source=process_source(csv_name, mode, kind),
            files=[relative],
            doc_name="ege22.doc",
            number=22,
            tags=["ege22", "file_input", "single_int_out"],
        )
        before = len(bucket)
        remember(bucket, raw, seen)
        added += len(bucket) - before


# --- ЕГЭ 27 -----------------------------------------------------------------


def cluster_function(source: str) -> str:
    lines = []
    started = False
    for line in source.splitlines():
        if line.startswith("def findClusterNo"):
            started = True
        elif started and line and not line[0].isspace() and not line.startswith("#"):
            break
        if started:
            lines.append(line.rstrip())
    return "\n".join(lines).strip()


def add_clusters(bucket, seen, answers) -> None:
    archive = zipfile.ZipFile(KP / "27data.zip")
    names = set(archive.namelist())
    added = 0
    for number, answer in sorted(answers.items()):
        if added >= CAP or f"ege27-{number}" in seen:
            continue
        a_py = f"{number}/27-{number}a.py"
        a_txt = f"{number}/27-{number}a.txt"
        b_txt = f"{number}/27-{number}b.txt"
        b_py = f"{number}/27-{number}b.py"
        if a_py not in names or a_txt not in names or b_txt not in names:
            continue
        source = bank.decode(archive.read(a_py)).replace("\ufeff", "")
        if "findClusterNo" not in source:
            continue
        if b_py not in names:
            continue
        wanted = [line.strip() for line in answer.splitlines() if line.strip()]
        if len(wanted) < 2:
            continue
        stdout_a, _stderr, code = run_source(source, {f"27-{number}a.txt": archive.read(a_txt)}, 6)
        source_b = bank.decode(archive.read(b_py)).replace("\ufeff", "")
        stdout_b, _stderr_b, code_b = run_source(source_b, {f"27-{number}b.txt": archive.read(b_txt)}, 7.5) if code == 0 else ("", "", -1)
        def abs_pair(line: str | None) -> str | None:
            if not line or not re.fullmatch(r"-?\d+\s+-?\d+", line.strip()):
                return None
            return " ".join(str(abs(int(part))) for part in line.split())

        pair_a = abs_pair(next((line.strip() for line in reversed(stdout_a.splitlines()) if re.fullmatch(r"-?\d+\s+-?\d+", line.strip())), None))
        pair_b = abs_pair(next((line.strip() for line in reversed(stdout_b.splitlines()) if re.fullmatch(r"-?\d+\s+-?\d+", line.strip())), None))
        if code != 0 or code_b != 0 or not pair_a or not pair_b:
            continue
        if not same_tokens(pair_a, wanted[0]) or not same_tokens(pair_b, wanted[1]):
            continue
        rule_a = cluster_function(source).replace("findClusterNo", "find_a")
        rule_b = cluster_function(source_b).replace("findClusterNo", "find_b")
        if not rule_a or not rule_b:
            continue
        a_name = f"27-{number}a.txt"
        b_name = f"27-{number}b.txt"
        write_bytes(f"ege27/{a_name}", archive.read(a_txt))
        write_bytes(f"ege27/{b_name}", archive.read(b_txt))
        statement = (
            f"Кластеризация точек. В файлах {a_name} и {b_name} каждая непустая строка — координаты точки x y. "
            "Десятичная запятая заменяется на точку.\n\n"
            "Центр кластера — его точка с минимальной суммой евклидовых расстояний до остальных точек кластера. "
            "Px и Py — средние арифметические координат центров. "
            "Напечатай две строки: сначала модули int(Px * 10000) и int(Py * 10000) для файла A, затем те же два модуля для файла B.\n\n"
            f"Правило файла A (разбиение с рисунка, скопировано из решения сборника):\n{rule_a}\n\n"
            f"Правило файла B:\n{rule_b}\n"
        )
        wrapped = (
            rule_a
            + "\n\n"
            + rule_b
            + "\n\nimport math\n"
            + "def solve(filename, rule):\n"
            + "    clusters = {}\n"
            + "    for line in open(filename):\n"
            + "        if not line.strip():\n"
            + "            continue\n"
            + "        x, y = [float(item) for item in line.replace(',', '.').split()]\n"
            + "        clusters.setdefault(rule(x, y), []).append((x, y))\n"
            + "    centers = []\n"
            + "    for pts in clusters.values():\n"
            + "        if pts:\n"
            + "            centers.append(min(pts, key=lambda p: sum(math.hypot(p[0] - q[0], p[1] - q[1]) for q in pts)))\n"
            + "    sx = sum(p[0] for p in centers) / len(centers)\n"
            + "    sy = sum(p[1] for p in centers) / len(centers)\n"
            + "    print(abs(int(sx * 10000)), abs(int(sy * 10000)))\n"
            + f"solve({a_name!r}, find_a)\nsolve({b_name!r}, find_b)\n"
        )
        raw = raw_problem(
            problem_id=f"ege27-{number}",
            title=f"ЕГЭ 27.{number} — кластеры",
            topic="ЕГЭ 27",
            statement=statement,
            answer=wanted[0] + "\n" + wanted[1],
            source=wrapped,
            files=[f"ege27/{a_name}", f"ege27/{b_name}"],
            doc_name="27data.zip",
            number=27,
            tags=["ege27", "file_input", "multi_line_out"],
            level="сложно",
        )
        before = len(bucket)
        remember(bucket, raw, seen)
        added += len(bucket) - before


# --- ЕГЭ 3 ------------------------------------------------------------------


def sheet_rows(book, name: str):
    sheet = book.sheet_by_name(name) if name in book.sheet_names() else book.sheet_by_index(0)
    headers = [str(sheet.cell_value(0, col)).strip() for col in range(sheet.ncols)]
    rows = []
    for row in range(1, sheet.nrows):
        item = {}
        for col, header in enumerate(headers):
            item[header] = sheet.cell_value(row, col)
        rows.append(item)
    return headers, rows


def csv_bytes(headers, rows) -> bytes:
    lines = [";".join(headers)]
    for row in rows:
        cells = []
        for header in headers:
            value = row[header]
            if isinstance(value, float) and value == int(value):
                value = int(value)
            cells.append(str(value).replace(";", ","))
        lines.append(";".join(cells))
    return ("\n".join(lines) + "\n").encode("utf-8")


def add_databases(bucket, seen, answers) -> None:
    import xlrd

    tasks = docx_any("ege3.doc")
    archive = zipfile.ZipFile(KP / "3data.zip")
    cache = {}

    def book_of(filename: str):
        if filename not in cache:
            cache[filename] = xlrd.open_workbook(file_contents=archive.read(filename))
        return cache[filename]

    def attach(filename: str):
        book = book_of(filename)
        rels = []
        desc = []
        if book.nsheets == 1:
            headers, rows = sheet_rows(book, book.sheet_names()[0])
            name = Path(filename).stem + ".csv"
            write_bytes(f"ege3/{name}", csv_bytes(headers, rows))
            rels.append(f"ege3/{name}")
            desc.append(f"Файл {name}, столбцы: {' | '.join(headers)}")
        else:
            for sheet_name in book.sheet_names():
                headers, rows = sheet_rows(book, sheet_name)
                name = f"{Path(filename).stem}_{sheet_name}.csv"
                write_bytes(f"ege3/{name}", csv_bytes(headers, rows))
                rels.append(f"ege3/{name}")
                desc.append(f"Файл {name}, столбцы: {' | '.join(headers)}")
        return rels, "\n".join(desc)

    added = 0
    for number, statement in sorted(tasks.items()):
        if added >= CAP or f"ege3-{number}" in seen or number not in answers:
            continue
        match = re.search(r"(3-\d+\.xls)", statement)
        if not match or match.group(1) not in archive.namelist():
            continue
        try:
            solved = solve_database(statement, book_of(match.group(1)))
        except (ValueError, KeyError, StopIteration, ZeroDivisionError, IndexError):
            continue
        if not solved:
            continue
        got, source = solved
        if not same_tokens(got, answers[number].splitlines()[0]):
            continue
        rels, desc = attach(match.group(1))
        # Rewrite open() names in the generated source to the attached basenames.
        # solve_database uses logical names; the source it returns already opens the csv names we choose below.
        source = source.replace("__FILES__", ", ".join(repr(Path(item).name) for item in rels))
        body = drop_picture(statement)
        raw = raw_problem(
            problem_id=f"ege3-{number}",
            title=f"ЕГЭ 3.{number} — база данных",
            topic="ЕГЭ 3",
            statement=body + "\n" + desc + "\nНапечатай одно число — ответ на вопрос.",
            answer=got.split()[0],
            source=source,
            files=rels,
            doc_name="ege3.doc",
            number=3,
            tags=["ege3", "file_input", "single_int_out"],
        )
        before = len(bucket)
        remember(bucket, raw, seen)
        added += len(bucket) - before


def read_generated(names: list[str]):
    books = {}
    for name in names:
        rows = []
        with open(name, encoding="utf-8") as handle:
            header = handle.readline().rstrip("\n").split(";")
            for line in handle:
                cells = line.rstrip("\n").split(";")
                if len(cells) == len(header):
                    rows.append(dict(zip(header, cells)))
        books[name] = rows
    return books


def solve_database(statement: str, book):
    """Return (answer, source) for a question whose columns we can query, else None.

    The source is a complete program. It is accepted only when the computed
    value matches the answer key, which the caller checks.
    """
    names = book.sheet_names()
    sheets = {name: sheet_rows(book, name)[1] for name in names}
    low = statement.lower()

    def num(value):
        if isinstance(value, (int, float)):
            return float(value)
        return float(str(value).replace(",", "."))

    def main_rows():
        return sheets[names[0]]

    # Cargo: one sheet with Тип операции.
    if sheets[names[0]] and "Тип операции" in sheets[names[0]][0]:
        rows = main_rows()
        drivers = {str(row["Фамилия водителя"]) for row in rows}
        if "отличается" in low and "вывез" in low:
            mentioned = [driver for driver in drivers if driver[:5].lower() in low]
            if len(mentioned) != 1:
                return None
            driver = mentioned[0]
            out = sum(num(row["Объем груза"]) for row in rows if row["Фамилия водителя"] == driver and row["Тип операции"] == "Вывоз")
            inn = sum(num(row["Объем груза"]) for row in rows if row["Фамилия водителя"] == driver and row["Тип операции"] == "Привоз")
            source = cargo_source("diff", driver, 0, 0)
            return str(int(abs(out - inn))), source
        if "больше" in low and "объ" in low:
            match = re.search(r"больше\s+(\d+)", low)
            if not match:
                return None
            limit = int(match.group(1))
            total = sum(1 for row in rows if num(row["Объем груза"]) > limit)
            return str(total), cargo_source("gt", "", limit, 0)
        if "не менее" in low and "не более" in low and "вывез" in low:
            match = re.search(r"не менее\s+(\d+).{0,40}не более\s+(\d+)", low)
            mentioned = [driver for driver in drivers if driver.lower() in low]
            if not match or len(mentioned) < 2:
                return None
            lo, hi = int(match.group(1)), int(match.group(2))
            total = sum(1 for row in rows if row["Фамилия водителя"] in mentioned and row["Тип операции"] == "Вывоз" and lo <= num(row["Объем груза"]) <= hi)
            return str(total), cargo_source("band", "|".join(mentioned), lo, hi)
    if len(names) == 1 and "Номер борта" in sheets[names[0]][0]:
        rows = main_rows()
        if "больше всего летал по маршруту" in low:
            match = re.search(r"маршруту\s+(.+?)\s+[—-]\s+(.+?)\.", statement)
            if not match:
                return None
            src, dst = match.group(1).strip(), match.group(2).strip()
            counts = Counter(int(row["Номер борта"]) for row in rows if row["Город отправления"] == src and row["Город прибытия"] == dst)
            if not counts:
                return None
            best = max(counts, key=lambda key: (counts[key], -key))
            return str(best), flight_source("route", src, dst, 0)
        match = re.search(r"борт[а]?\s+(\d+)", low)
        if match and "одним из концов" in low and "москв" in low:
            board = int(match.group(1))
            total = sum(1 for row in rows if int(row["Номер борта"]) == board and (row["Город отправления"] == "Москва" or row["Город прибытия"] == "Москва"))
            return str(total), flight_source("end", "Москва", "", board)
        if match and "сколько рейсов" in low:
            board = int(match.group(1))
            total = sum(1 for row in rows if int(row["Номер борта"]) == board)
            return str(total), flight_source("count", "", "", board)
    if "Оказанные услуги" in sheets and "Услуги" in sheets and "Клиенты" in sheets:
        solved = solve_services(statement, sheets)
        if solved:
            return solved
    if "Люди" in sheets and "Родственные связи" in sheets:
        solved = solve_family(statement, sheets)
        if solved:
            return solved
    if "Треки" in sheets and "Артисты" in sheets:
        solved = solve_music(statement, sheets)
        if solved:
            return solved
    if "Фильмы" in sheets and "Жанры" in sheets and "самый короткий фильм" in low:
        solved = solve_films(statement, sheets)
        if solved:
            return solved
    if "Альбомы" in sheets and "Группы" in sheets and "Количество песен" in sheets["Альбомы"][0]:
        solved = solve_albums(statement, sheets)
        if solved:
            return solved
    return None


def cargo_source(kind: str, extra: str, lo: int, hi: int) -> str:
    return f'''
files = [__FILES__]
rows = []
name = files[0]
for line in open(name, encoding="utf-8"):
    cells = line.rstrip("\\n").split(";")
    if cells[0] == "ID":
        header = cells
        continue
    rows.append(dict(zip(header, cells)))
kind, extra, lo, hi = {kind!r}, {extra!r}, {lo}, {hi}
def volume(row):
    return float(row["Объем груза"])
if kind == "diff":
    out = sum(volume(row) for row in rows if row["Фамилия водителя"] == extra and row["Тип операции"] == "Вывоз")
    inn = sum(volume(row) for row in rows if row["Фамилия водителя"] == extra and row["Тип операции"] == "Привоз")
    print(int(abs(out - inn)))
elif kind == "gt":
    print(sum(1 for row in rows if volume(row) > lo))
else:
    names = set(extra.split("|"))
    print(sum(1 for row in rows if row["Фамилия водителя"] in names and row["Тип операции"] == "Вывоз" and lo <= volume(row) <= hi))
'''


def flight_source(kind: str, src: str, dst: str, board: int) -> str:
    return f'''
files = [__FILES__]
rows = []
header = None
for line in open(files[0], encoding="utf-8"):
    cells = line.rstrip("\\n").split(";")
    if header is None:
        header = cells
        continue
    rows.append(dict(zip(header, cells)))
kind, src, dst, board = {kind!r}, {src!r}, {dst!r}, {board}
if kind == "route":
    counts = {{}}
    for row in rows:
        if row["Город отправления"] == src and row["Город прибытия"] == dst:
            counts[int(float(row["Номер борта"]))] = counts.get(int(float(row["Номер борта"])), 0) + 1
    print(max(counts, key=lambda key: (counts[key], -key)))
elif kind == "end":
    print(sum(1 for row in rows if int(float(row["Номер борта"])) == board and (row["Город отправления"] == src or row["Город прибытия"] == src)))
else:
    print(sum(1 for row in rows if int(float(row["Номер борта"])) == board))
'''


def solve_services(statement: str, sheets):
    orders, services, clients = sheets["Оказанные услуги"], sheets["Услуги"], sheets["Клиенты"]
    svc = {int(row["ID"]): row for row in services}
    cli = {int(row["ID"]): row for row in clients}
    low = statement.lower()

    def date(value):
        day, month, year = str(value).split(".")
        return int(year), int(month), int(day)

    def district(order):
        return str(cli[int(order["ID клиента"])]["Районе"]).lower()

    if "чаще всего" in low and "услуг" in low:
        counts = Counter(int(row["ID услуги"]) for row in orders)
        return str(counts.most_common(1)[0][0]), service_source("top", "", "", "", "")
    if "на сколько чаще" in low or "на сколько чаще" in statement.lower() or "оплачивали услугу" in low:
        ip = [key for key, row in svc.items() if "ip" in str(row["Наименование"]).lower()]
        a = sum(1 for row in orders if int(row["ID услуги"]) in ip and "остров" in district(row))
        b = sum(1 for row in orders if int(row["ID услуги"]) in ip and "поляр" in district(row))
        return str(abs(a - b)), service_source("ipdiff", "", "", "", "")
    if "телевид" in low and "по" in low:
        ids = [key for key, row in svc.items() if "телевид" in str(row["Наименование"]).lower()]
        match = re.search(r"с\s+(\d+)\s+по\s+(\d+)\s+августа", low)
        if not match:
            return None
        lo, hi = int(match.group(1)), int(match.group(2))
        total = sum(1 for row in orders if int(row["ID услуги"]) in ids and "речн" in district(row) and (2022, 8, lo) <= date(row["Дата"]) <= (2022, 8, hi))
        return str(total), service_source("tv", "", str(lo), str(hi), "речн")
    if "сумму" in low or "выручку" in low or "на какую сумму" in low:
        if "хостинг" in low:
            ids = [key for key, row in svc.items() if any(token in str(row["Наименование"]).lower() for token in ("хостинг", "видеонаблюд", "антивирус"))]
            total = sum(num(svc[int(row["ID услуги"])]["Цена"]) for row in orders if int(row["ID услуги"]) in ids and "нов" in district(row))
            return str(int(total)), service_source("sumnew", "", "", "", "")
        match = re.search(r"с\s+(\d+)\s+по\s+(\d+)\s+августа", low)
        if match and "центральн" in low and "речн" in low:
            lo, hi = int(match.group(1)), int(match.group(2))
            total = sum(num(svc[int(row["ID услуги"])]["Цена"]) for row in orders if any(token in district(row) for token in ("центральн", "речн")) and (2022, 8, lo) <= date(row["Дата"]) <= (2022, 8, hi))
            return str(int(total)), service_source("revenue", "", str(lo), str(hi), "")
    if "количество услуг" in low or "услуг было оказано" in low or "было оказано жителям" in low:
        stem = ""
        for token, stem in (("центральн", "центральн"), ("речн", "речн"), ("поляр", "поляр"), ("остров", "остров"), ("нов", "нов")):
            if token in low:
                break
        else:
            return None
        total = sum(1 for row in orders if stem in district(row))
        return str(total), service_source("district", stem, "", "", "")
    return None


def num(value):
    if isinstance(value, (int, float)):
        return float(value)
    return float(str(value).replace(",", "."))


def service_source(kind, stem, lo, hi, extra) -> str:
    return f'''
files = [__FILES__]
books = {{}}
for name in files:
    rows = []
    header = None
    for line in open(name, encoding="utf-8"):
        cells = line.rstrip("\\n").split(";")
        if header is None:
            header = cells
            continue
        rows.append(dict(zip(header, cells)))
    books[name] = rows
orders = next(rows for name, rows in books.items() if "Дата" in rows[0])
services = next(rows for name, rows in books.items() if "Наименование" in rows[0])
clients = next(rows for name, rows in books.items() if "Районе" in rows[0])
svc = {{int(float(row["ID"])): row for row in services}}
cli = {{int(float(row["ID"])): row for row in clients}}
kind, stem, lo, hi = {kind!r}, {stem!r}, {lo!r}, {hi!r}

def district(row):
    return cli[int(float(row["ID клиента"]))]["Районе"].lower()

def date(value):
    day, month, year = value.split(".")
    return int(year), int(month), int(day)

if kind == "top":
    counts = {{}}
    for row in orders:
        key = int(float(row["ID услуги"]))
        counts[key] = counts.get(key, 0) + 1
    print(max(counts, key=counts.get))
elif kind == "district":
    print(sum(1 for row in orders if stem in district(row)))
elif kind == "tv":
    ids = [key for key, row in svc.items() if "телевид" in row["Наименование"].lower()]
    print(sum(1 for row in orders if int(float(row["ID услуги"])) in ids and "речн" in district(row) and (2022, 8, int(lo)) <= date(row["Дата"]) <= (2022, 8, int(hi))))
elif kind == "sumnew":
    ids = [key for key, row in svc.items() if any(token in row["Наименование"].lower() for token in ("хостинг", "видеонаблюд", "антивирус"))]
    print(int(sum(float(svc[int(float(row["ID услуги"]))]["Цена"]) for row in orders if int(float(row["ID услуги"])) in ids and "нов" in district(row))))
elif kind == "ipdiff":
    ids = [key for key, row in svc.items() if "ip" in row["Наименование"].lower()]
    a = sum(1 for row in orders if int(float(row["ID услуги"])) in ids and "остров" in district(row))
    b = sum(1 for row in orders if int(float(row["ID услуги"])) in ids and "поляр" in district(row))
    print(abs(a - b))
elif kind == "revenue":
    print(int(sum(float(svc[int(float(row["ID услуги"]))]["Цена"]) for row in orders if any(token in district(row) for token in ("центральн", "речн")) and (2022, 8, int(lo)) <= date(row["Дата"]) <= (2022, 8, int(hi)))))
'''


def solve_family(statement: str, sheets):
    people = {int(row["ID"]): row for row in sheets["Люди"]}
    links = sheets["Родственные связи"]
    low = statement.lower()
    parents = {int(row["ID_родителя"]) for row in links}
    if "мужчин" in low and "ребен" in low:
        total = sum(1 for pid in parents if str(people[pid]["Пол"]).lower().startswith("м"))
        return str(total), family_source("men")
    if "максимальное количество детей" in low:
        kids = Counter(int(row["ID_родителя"]) for row in links)
        return str(max(kids.values())), family_source("maxkids")
    child_parents = defaultdict(list)
    for row in links:
        child_parents[int(row["ID_ребенка"])].append(int(row["ID_родителя"]))
    if "только один родитель" in low:
        total = sum(1 for pars in child_parents.values() if len(pars) == 1)
        return str(total), family_source("one")
    if "том же городе" in low and "родител" in low:
        total = 0
        for child, pars in child_parents.items():
            city = people[child]["Город рождения"]
            if any(people[parent]["Город рождения"] == city for parent in pars):
                total += 1
        return str(total), family_source("same")
    if "родились в одном городе" in low or "родились в одном городе" in statement.lower() or "родители которых родились" in low:
        total = sum(1 for pars in child_parents.values() if len(pars) >= 2 and len({people[parent]["Город рождения"] for parent in pars}) == 1)
        return str(total), family_source("both")
    return None


def family_source(kind: str) -> str:
    return f'''
files = [__FILES__]
books = {{}}
for name in files:
    rows = []
    header = None
    for line in open(name, encoding="utf-8"):
        cells = line.rstrip("\\n").split(";")
        if header is None:
            header = cells
            continue
        rows.append(dict(zip(header, cells)))
    books[name] = rows
people_rows = next(rows for name, rows in books.items() if "Пол" in rows[0])
links = next(rows for name, rows in books.items() if "ID_родителя" in rows[0])
people = {{int(float(row["ID"])): row for row in people_rows}}
kind = {kind!r}
if kind == "men":
    parents = {{int(float(row["ID_родителя"])) for row in links}}
    print(sum(1 for pid in parents if people[pid]["Пол"].lower().startswith("м")))
elif kind == "maxkids":
    kids = {{}}
    for row in links:
        pid = int(float(row["ID_родителя"]))
        kids[pid] = kids.get(pid, 0) + 1
    print(max(kids.values()))
else:
    child = {{}}
    for row in links:
        child.setdefault(int(float(row["ID_ребенка"])), []).append(int(float(row["ID_родителя"])))
    if kind == "same":
        total = 0
        for cid, pars in child.items():
            city = people[cid]["Город рождения"]
            if any(people[pid]["Город рождения"] == city for pid in pars):
                total += 1
        print(total)
    elif kind == "one":
        print(sum(1 for pars in child.values() if len(pars) == 1))
    else:
        print(sum(1 for pars in child.values() if len(pars) >= 2 and len({{people[pid]["Город рождения"] for pid in pars}}) == 1))
'''


def solve_music(statement: str, sheets):
    artists = {int(row["ID"]): row["Имя"] for row in sheets["Артисты"]}
    albums = {int(row["ID"]): row for row in sheets["Альбомы"]}
    tracks = sheets["Треки"]
    genres = {int(row["ID"]): row["Название"] for row in sheets["Жанры"]}
    low = statement.lower()

    def artist_id(name: str):
        if not name:
            return None
        for key, value in artists.items():
            if name.lower() in str(value).lower():
                return key
        return None

    def albums_of(aid):
        return {key for key, row in albums.items() if int(row["ID Исполнителя"]) == aid}

    match = re.search(r"группы\s+([A-Z0-9][^.]{0,40}?)\s*(?:\.|В ответе|,)", statement)
    name = match.group(1).strip() if match else ""
    if "сколько минут" in low and "группы" in low and "альбом" not in low:
        aid = artist_id(name)
        if aid is None:
            return None
        owned = albums_of(aid)
        total = sum(num(row["Длительность"]) for row in tracks if int(row["ID альбома"]) in owned)
        return str(int(total / 60000)), music_source("minutes", name, "")
    if "сколько рублей" in low and "группы" in low and "альбом" not in low:
        aid = artist_id(name)
        if aid is None:
            return None
        owned = albums_of(aid)
        total = sum(num(row["Стоимость"]) for row in tracks if int(row["ID альбома"]) in owned)
        return str(int(total)), music_source("rubles", name, "")
    if "мегабайт" in low and "группы" in low and "альбом" not in low and "наибольш" not in low:
        aid = artist_id(name)
        if aid is None:
            return None
        owned = albums_of(aid)
        total = sum(num(row["Размер"]) for row in tracks if int(row["ID альбома"]) in owned)
        return str(int(total / 1024 / 1024)), music_source("mb", name, "")
    if "самый продолжительный альбом" in low:
        aid = artist_id(name)
        if aid is None:
            return None
        best = 0
        for album in albums_of(aid):
            best = max(best, sum(num(row["Длительность"]) for row in tracks if int(row["ID альбома"]) == album))
        return str(int(best / 60000)), music_source("longalbum", name, "")
    if "самый деш" in low:
        aid = artist_id(name)
        if aid is None:
            return None
        costs = []
        for album in albums_of(aid):
            costs.append(sum(num(row["Стоимость"]) for row in tracks if int(row["ID альбома"]) == album))
        return str(int(min(costs))), music_source("cheap", name, "")
    if "наибольший по размеру альбом" in low:
        aid = artist_id(name)
        if aid is None:
            return None
        best = 0
        for album in albums_of(aid):
            best = max(best, sum(num(row["Размер"]) for row in tracks if int(row["ID альбома"]) == album))
        return str(int(best / 1024 / 1024)), music_source("bigalbum", name, "")
    if "наибольшей суммарной длительностью" in low:
        best = 0
        for aid in artists:
            owned = albums_of(aid)
            best = max(best, sum(num(row["Длительность"]) for row in tracks if int(row["ID альбома"]) in owned))
        return str(int(best / 60000)), music_source("maxminutes", "", "")
    if "наибольшим суммарным размером" in low:
        best = 0
        for aid in artists:
            owned = albums_of(aid)
            best = max(best, sum(num(row["Размер"]) for row in tracks if int(row["ID альбома"]) in owned))
        return str(int(best / 1024 / 1024)), music_source("maxmb", "", "")
    if "наибольшей суммарной стоимостью" in low:
        best = 0
        for aid in artists:
            owned = albums_of(aid)
            best = max(best, sum(num(row["Стоимость"]) for row in tracks if int(row["ID альбома"]) in owned))
        return str(int(best)), music_source("maxrub", "", "")
    genre = re.search(r"жанре\s+([A-Za-z]+)", statement)
    if genre and "наименьшей суммарной стоимостью" in low:
        gid = next(key for key, value in genres.items() if value.lower() == genre.group(1).lower())
        totals = defaultdict(float)
        for row in tracks:
            if int(row["ID жанра"]) == gid:
                aid = int(albums[int(row["ID альбома"])]["ID Исполнителя"])
                totals[aid] += num(row["Стоимость"])
        return str(int(min(totals.values()))), music_source("genremaincost", "", genre.group(1))
    if genre and "наименьшей суммарной длительностью" in low:
        gid = next(key for key, value in genres.items() if value.lower() == genre.group(1).lower())
        totals = defaultdict(float)
        for row in tracks:
            if int(row["ID жанра"]) == gid:
                aid = int(albums[int(row["ID альбома"])]["ID Исполнителя"])
                totals[aid] += num(row["Длительность"])
        amount = min(totals.values())
        if "секунд" in low:
            return str(int(amount / 1000)), music_source("genresec", "", genre.group(1))
        if "минут" in low:
            return str(int(amount / 60000)), music_source("genremintime", "", genre.group(1))
    if genre and "наименьшим суммарным размером" in low:
        gid = next(key for key, value in genres.items() if value.lower() == genre.group(1).lower())
        totals = defaultdict(float)
        for row in tracks:
            if int(row["ID жанра"]) == gid:
                aid = int(albums[int(row["ID альбома"])]["ID Исполнителя"])
                totals[aid] += num(row["Размер"])
        return str(int(min(totals.values()) / 1024 / 1024)), music_source("genremainmb", "", genre.group(1))
    return None


def music_source(kind: str, name: str, genre: str) -> str:
    return f'''
files = [__FILES__]
books = {{}}
for fname in files:
    rows = []
    header = None
    for line in open(fname, encoding="utf-8"):
        cells = line.rstrip("\\n").split(";")
        if header is None:
            header = cells
            continue
        rows.append(dict(zip(header, cells)))
    books[fname] = rows
artists = next(rows for fname, rows in books.items() if "Имя" in rows[0] and "ID" in rows[0] and len(rows[0]) == 2)
albums = next(rows for fname, rows in books.items() if "ID Исполнителя" in rows[0])
tracks = next(rows for fname, rows in books.items() if "Длительность" in rows[0])
genres = next(rows for fname, rows in books.items() if set(rows[0]) == {{"ID", "Название"}} or (len(rows[0]) == 2 and "Название" in rows[0] and "Имя" not in rows[0]))
kind, name, genre = {kind!r}, {name!r}, {genre!r}
art = {{int(float(row["ID"])): row["Имя"] for row in artists}}
alb = {{int(float(row["ID"])): row for row in albums}}
gen = {{int(float(row["ID"])): row["Название"] for row in genres}}

def owned(aid):
    return {{key for key, row in alb.items() if int(float(row["ID Исполнителя"])) == aid}}

def find_artist():
    for key, value in art.items():
        if name.lower() in value.lower():
            return key
    return None

if kind == "minutes":
    ids = owned(find_artist())
    print(int(sum(float(row["Длительность"]) for row in tracks if int(float(row["ID альбома"])) in ids) / 60000))
elif kind == "rubles":
    ids = owned(find_artist())
    print(int(sum(float(row["Стоимость"]) for row in tracks if int(float(row["ID альбома"])) in ids)))
elif kind == "mb":
    ids = owned(find_artist())
    print(int(sum(float(row["Размер"]) for row in tracks if int(float(row["ID альбома"])) in ids) / 1024 / 1024))
elif kind == "longalbum":
    best = 0
    for album in owned(find_artist()):
        best = max(best, sum(float(row["Длительность"]) for row in tracks if int(float(row["ID альбома"])) == album))
    print(int(best / 60000))
elif kind == "cheap":
    costs = []
    for album in owned(find_artist()):
        costs.append(sum(float(row["Стоимость"]) for row in tracks if int(float(row["ID альбома"])) == album))
    print(int(min(costs)))
elif kind == "bigalbum":
    best = 0
    for album in owned(find_artist()):
        best = max(best, sum(float(row["Размер"]) for row in tracks if int(float(row["ID альбома"])) == album))
    print(int(best / 1024 / 1024))
elif kind == "maxminutes":
    best = 0
    for aid in art:
        ids = owned(aid)
        best = max(best, sum(float(row["Длительность"]) for row in tracks if int(float(row["ID альбома"])) in ids))
    print(int(best / 60000))
elif kind == "maxmb":
    best = 0
    for aid in art:
        ids = owned(aid)
        best = max(best, sum(float(row["Размер"]) for row in tracks if int(float(row["ID альбома"])) in ids))
    print(int(best / 1024 / 1024))
elif kind == "maxrub":
    best = 0
    for aid in art:
        ids = owned(aid)
        best = max(best, sum(float(row["Стоимость"]) for row in tracks if int(float(row["ID альбома"])) in ids))
    print(int(best))
elif kind == "genremintime":
    gid = next(key for key, value in gen.items() if value.lower() == genre.lower())
    totals = {{}}
    for row in tracks:
        if int(float(row["ID жанра"])) == gid:
            aid = int(float(alb[int(float(row["ID альбома"]))]["ID Исполнителя"]))
            totals[aid] = totals.get(aid, 0) + float(row["Длительность"])
    print(int(min(totals.values()) / 60000))
elif kind == "genresec":
    gid = next(key for key, value in gen.items() if value.lower() == genre.lower())
    totals = {{}}
    for row in tracks:
        if int(float(row["ID жанра"])) == gid:
            aid = int(float(alb[int(float(row["ID альбома"]))]["ID Исполнителя"]))
            totals[aid] = totals.get(aid, 0) + float(row["Длительность"])
    print(int(min(totals.values()) / 1000))
elif kind == "genremaincost":
    gid = next(key for key, value in gen.items() if value.lower() == genre.lower())
    totals = {{}}
    for row in tracks:
        if int(float(row["ID жанра"])) == gid:
            aid = int(float(alb[int(float(row["ID альбома"]))]["ID Исполнителя"]))
            totals[aid] = totals.get(aid, 0) + float(row["Стоимость"])
    print(int(min(totals.values())))
elif kind == "genremainmb":
    gid = next(key for key, value in gen.items() if value.lower() == genre.lower())
    totals = {{}}
    for row in tracks:
        if int(float(row["ID жанра"])) == gid:
            aid = int(float(alb[int(float(row["ID альбома"]))]["ID Исполнителя"]))
            totals[aid] = totals.get(aid, 0) + float(row["Размер"])
    print(int(min(totals.values()) / 1024 / 1024))
'''


def solve_films(statement: str, sheets):
    films = sheets["Фильмы"]
    genres = {int(row["ID жанра"]): str(row["Жанры"]) for row in sheets["Жанры"]}
    match = re.search(r"жанре\s+([А-ЯЁа-яё]+)", statement)
    if not match:
        return None
    genre = match.group(1)
    gid = next((key for key, name in genres.items() if genre.lower() in name.lower()), None)
    if gid is None:
        return None
    duration = min(num(row["Продолжительность"]) for row in films if int(row["ID жанра"]) == gid)
    return str(int(duration / 60)), film_source(genre)


def film_source(genre: str) -> str:
    return f'''
files = [__FILES__]
books = {{}}
for name in files:
    rows = []
    header = None
    for line in open(name, encoding="utf-8"):
        cells = line.rstrip("\\n").split(";")
        if header is None:
            header = cells
            continue
        rows.append(dict(zip(header, cells)))
    books[name] = rows
films = next(rows for name, rows in books.items() if "Продолжительность" in rows[0])
genres = next(rows for name, rows in books.items() if "Жанры" in rows[0])
genre = {genre!r}
gid = next(row["ID жанра"] for row in genres if genre.lower() in row["Жанры"].lower())
duration = min(float(row["Продолжительность"]) for row in films if row["ID жанра"] == gid)
print(int(duration / 60))
'''


def solve_albums(statement: str, sheets):
    albums = sheets["Альбомы"]
    groups = {int(row["ID"]): row for row in sheets["Группы"]}
    low = statement.lower()
    by = defaultdict(list)
    for album in albums:
        by[int(album["ID группы"])].append(album)
    if "максимальным количеством песен" in low and "id группы" in low:
        best = max(albums, key=lambda album: num(album["Количество песен"]))
        return str(int(best["ID группы"])), album_source("maxid")
    if "минимальным количеством песен" in low and "id группы" in low:
        best = min(albums, key=lambda album: num(album["Количество песен"]))
        return str(int(best["ID группы"])), album_source("minid")
    if "не более 5 лет" in low:
        total = sum(1 for gid, items in by.items() if min(int(item["Год"]) for item in items) - int(groups[gid]["Год основания"]) <= 5)
        return str(total), album_source("young")
    if "не менее 20 лет" in low:
        total = sum(1 for gid, items in by.items() if max(int(item["Год"]) for item in items) - int(groups[gid]["Год основания"]) >= 20)
        return str(total), album_source("old")
    if "основанных до 1982" in low or "до 1982" in low:
        total = 0
        for gid, items in by.items():
            if int(groups[gid]["Год основания"]) <= 1982:
                total += sum(int(item["Количество песен"]) for item in items)
        return str(total), album_source("sum1982")
    if "минимальное суммарное количество песен" in low:
        totals = {gid: sum(int(item["Количество песен"]) for item in items) for gid, items in by.items()}
        gid = min(totals, key=lambda key: (totals[key], int(groups[key]["Год основания"])))
        return str(int(groups[gid]["Год основания"])), album_source("minyear")
    if "самым ранним и самым поздним" in low:
        span = {gid: max(int(item["Год"]) for item in items) - min(int(item["Год"]) for item in items) for gid, items in by.items()}
        gid = max(span, key=lambda key: (span[key], -int(groups[key]["Год основания"])))
        return str(int(groups[gid]["Год основания"])), album_source("span")
    if "исполнилось 10 лет" in low:
        values = [int(album["Количество песен"]) for album in albums if int(album["Год"]) - int(groups[int(album["ID группы"])]["Год основания"]) > 10]
        return str(int(sum(values) / len(values))), album_source("avg10")
    if "не исполнилось 5 лет" in low:
        years = {int(album["Год"]) for album in albums if int(album["Год"]) - int(groups[int(album["ID группы"])]["Год основания"]) < 5}
        return str(len(years)), album_source("years5")
    if "максимальное количество альбомов" in low and "алфавит" in low:
        counts = Counter(int(album["Год"]) for album in albums)
        year = max(counts, key=lambda key: (counts[key], -key))
        chosen = min((album for album in albums if int(album["Год"]) == year), key=lambda album: str(album["Название"]))
        return str(int(groups[int(chosen["ID группы"])]["Год основания"])), album_source("peakyear")
    return None


def album_source(kind: str) -> str:
    return f'''
files = [__FILES__]
books = {{}}
for name in files:
    rows = []
    header = None
    for line in open(name, encoding="utf-8"):
        cells = line.rstrip("\\n").split(";")
        if header is None:
            header = cells
            continue
        rows.append(dict(zip(header, cells)))
    books[name] = rows
albums = next(rows for name, rows in books.items() if "Количество песен" in rows[0])
groups = {{int(float(row["ID"])): row for name, rows in books.items() if "Год основания" in rows[0] for row in rows}}
kind = {kind!r}
by = {{}}
for album in albums:
    by.setdefault(int(float(album["ID группы"])), []).append(album)
if kind == "maxid":
    print(int(float(max(albums, key=lambda album: int(float(album["Количество песен"])))["ID группы"])))
elif kind == "minid":
    print(int(float(min(albums, key=lambda album: int(float(album["Количество песен"])))["ID группы"])))
elif kind == "young":
    print(sum(1 for gid, items in by.items() if min(int(float(item["Год"])) for item in items) - int(float(groups[gid]["Год основания"])) <= 5))
elif kind == "old":
    print(sum(1 for gid, items in by.items() if max(int(float(item["Год"])) for item in items) - int(float(groups[gid]["Год основания"])) >= 20))
elif kind == "sum1982":
    total = 0
    for gid, items in by.items():
        if int(float(groups[gid]["Год основания"])) <= 1982:
            total += sum(int(float(item["Количество песен"])) for item in items)
    print(total)
elif kind == "minyear":
    totals = {{gid: sum(int(float(item["Количество песен"])) for item in items) for gid, items in by.items()}}
    gid = min(totals, key=lambda key: (totals[key], int(float(groups[key]["Год основания"]))))
    print(int(float(groups[gid]["Год основания"])))
elif kind == "span":
    span = {{gid: max(int(float(item["Год"])) for item in items) - min(int(float(item["Год"])) for item in items) for gid, items in by.items()}}
    gid = max(span, key=lambda key: (span[key], -int(float(groups[key]["Год основания"]))))
    print(int(float(groups[gid]["Год основания"])))
elif kind == "avg10":
    values = [int(float(album["Количество песен"])) for album in albums if int(float(album["Год"])) - int(float(groups[int(float(album["ID группы"]))]["Год основания"])) > 10]
    print(int(sum(values) / len(values)))
elif kind == "years5":
    years = {{int(float(album["Год"])) for album in albums if int(float(album["Год"])) - int(float(groups[int(float(album["ID группы"]))]["Год основания"])) < 5}}
    print(len(years))
elif kind == "peakyear":
    counts = {{}}
    for album in albums:
        year = int(float(album["Год"]))
        counts[year] = counts.get(year, 0) + 1
    year = max(counts, key=lambda key: (counts[key], -key))
    chosen = min((album for album in albums if int(float(album["Год"])) == year), key=lambda album: album["Название"])
    print(int(float(groups[int(float(chosen["ID группы"]))]["Год основания"])))
'''


# --- ЕГЭ 19–21 --------------------------------------------------------------


def aggregate(values: list[int], question: str) -> str | None:
    if values is None:
        return None
    text = question.lower().replace("ё", "е")
    if not values:
        if "сколько" in text or "количество" in text:
            return "0"
        return None
    nums = sorted(values)
    if "два значен" in text and "наибольш" not in text and "наименьш" not in text and len(nums) == 2:
        return f"{nums[0]} {nums[1]}"
    if "два наибольш" in text or "двух наибольш" in text:
        return f"{nums[-2]} {nums[-1]}" if len(nums) >= 2 else None
    if "два наименьш" in text or "двух наименьш" in text:
        return f"{nums[0]} {nums[1]}" if len(nums) >= 2 else None
    if "наименьшее и наибольшее" in text or "минимальное и максимальное" in text:
        return f"{nums[0]} {nums[-1]}"
    if "сколько" in text or "количество" in text:
        return str(len(nums))
    if "наибольш" in text or "максимальн" in text:
        return str(nums[-1])
    if "наименьш" in text or "минимальн" in text:
        return str(nums[0])
    if len(nums) == 1 and "сколько" not in text and "количество" not in text:
        return str(nums[0])
    return None


def agg_code(kind_question: str) -> str:
    text = kind_question.lower().replace("ё", "е")
    if "два значен" in text and "наибольш" not in text and "наименьш" not in text:
        return "_vals = sorted(values)\n_show(*_vals)\n"
    if "два наибольш" in text or "двух наибольш" in text:
        return "_vals = sorted(values)\n_show(_vals[-2], _vals[-1])\n"
    if "два наименьш" in text or "двух наименьш" in text:
        return "_vals = sorted(values)\n_show(_vals[0], _vals[1])\n"
    if "наименьшее и наибольшее" in text or "минимальное и максимальное" in text:
        return "_vals = sorted(values)\n_show(_vals[0], _vals[-1])\n"
    if "сколько" in text or "количество" in text:
        return "_show(len(values))\n"
    if "наибольш" in text or "максимальн" in text:
        return "_show(max(values))\n"
    if "наименьш" in text or "минимальн" in text:
        return "_show(min(values))\n"
    if "значение" in text and "сколько" not in text and "количество" not in text and "два значен" not in text:
        return "_show(min(values))\n"
    return ""


def load_game_texts():
    path = bank.ensure_docx("ege1921.doc")
    with zipfile.ZipFile(path) as archive:
        num_ids = bank._task_num_ids(archive)
        root = ET.fromstring(archive.read("word/document.xml"))
    body = root.find(bank.WML + "body")
    blocks = list(body) if body is not None else []
    seen: dict[str, int] = {}
    for paragraph in blocks:
        if paragraph.tag != bank.WML + "p":
            continue
        props = paragraph.find(bank.WML + "pPr")
        num = props.find(bank.WML + "numPr") if props is not None else None
        if num is None:
            continue
        num_id = num.find(bank.WML + "numId")
        level = num.find(bank.WML + "ilvl")
        if num_id is None or num_id.get(bank.WML + "val") not in num_ids:
            continue
        if level is not None and level.get(bank.WML + "val") not in {None, "0"}:
            continue
        key = num_id.get(bank.WML + "val") or ""
        seen[key] = seen.get(key, 0) + 1
    best_id = max(seen, key=seen.get)
    games: dict[int, list[str]] = {}
    questions: dict[int, str] = {}
    current_q = ""
    qbuf = None
    counter = 0
    current = None
    for block in blocks:
        if block.tag != bank.WML + "p":
            continue
        props = block.find(bank.WML + "pPr")
        num = props.find(bank.WML + "numPr") if props is not None else None
        is_task = False
        if num is not None:
            num_id = num.find(bank.WML + "numId")
            level = num.find(bank.WML + "ilvl")
            if num_id is not None and num_id.get(bank.WML + "val") == best_id and (level is None or level.get(bank.WML + "val") in {None, "0"}):
                is_task = True
        text = bank._paragraph_text(block)
        if text.startswith("Вопросы 19-21"):
            qbuf = [text]
            current = None
            continue
        if qbuf is not None and not is_task:
            if text:
                qbuf.append(text)
            continue
        if is_task:
            counter += 1
            if qbuf is not None:
                current_q = "\n".join(qbuf)
                qbuf = None
            current = counter
            games[current] = []
            questions[current] = current_q
            if text:
                games[current].append(text)
            continue
        if current is not None and text:
            if re.match(r"^(Решение|Ответ)\b", text):
                current = None
                continue
            games[current].append(text)
    return games, questions


def split_questions(text: str) -> dict[int, str]:
    parts = re.split(r"(?=Задание\s+(?:19|20|21)\b)", text)
    found = {}
    for part in parts:
        match = re.match(r"Задание\s+(19|20|21)\b\.?\s*(.*)", part, re.S)
        if match:
            found[int(match.group(1))] = match.group(2).strip()
    return found


def parse_game_output(stdout: str):
    lists = [None, None, None]
    scalars = [None, None, None]
    for line in stdout.splitlines():
        match = re.match(r"\s*([123])\.\s*(.*)$", line.strip())
        if not match:
            continue
        index = int(match.group(1)) - 1
        body = match.group(2).strip()
        bracket = re.search(r"\[(.*)\]", body)
        if bracket:
            lists[index] = [int(item) for item in re.findall(r"-?\d+", bracket.group(1))]
        elif body:
            scalars[index] = body
    return lists, scalars


def game_wrapper(source: str, index: int, question: str) -> str:
    tail = agg_code(question)
    return (
        "_show = print\n_bucket = []\n"
        "def print(*args, sep=' ', end='\\n'):\n"
        "    _bucket.append(sep.join(str(item) for item in args))\n"
        + source.rstrip()
        + "\nimport re\n"
        "lists = [None, None, None]\n"
        "for line in _bucket:\n"
        "    match = re.match(r'\\s*([123])\\.\\s*(.*)$', line)\n"
        "    if not match:\n"
        "        continue\n"
        "    bracket = re.search(r'\\[(.*)\\]', match.group(2))\n"
        "    if bracket:\n"
        "        lists[int(match.group(1)) - 1] = [int(item) for item in re.findall(r'-?\\d+', bracket.group(1))]\n"
        f"values = lists[{index}]\n"
        + tail
    )


def game_wrapper_scalar(source: str, index: int) -> str:
    label = index + 1
    return (
        "_show = print\n_bucket = []\n"
        "def print(*args, sep=' ', end='\\n'):\n"
        "    _bucket.append(sep.join(str(item) for item in args))\n"
        + source.rstrip()
        + "\nimport re\n"
        "for line in _bucket:\n"
        f"    match = re.match(r'\\s*{label}\\.\\s*(.*)$', line)\n"
        "    if match and '[' not in match.group(1):\n"
        "        _show(match.group(1).strip())\n"
        "        break\n"
    )


def add_games(bucket, seen, columns: dict[int, dict[int, str]]) -> None:
    games, shared = load_game_texts()
    archive = zipfile.ZipFile(KP / "1921solve.zip")
    sources = {}
    for name in archive.namelist():
        match = re.fullmatch(r"1921-(\d+)\.py", Path(name).name)
        if match and int(match.group(1)) not in sources:
            sources[int(match.group(1))] = bank.decode(archive.read(name)).replace("\ufeff", "")
    # Confirm the numbering on task 41 before accepting the whole set.
    if 41 not in sources or 41 not in games:
        print("games: task 41 is missing, skipped")
        return
    questions = split_questions(shared.get(41, ""))
    if 19 not in questions:
        print("games: task 41 has no question 19, skipped")
        return
    stdout, _stderr, code = run_source(sources[41], timeout=3)
    if code != 0:
        print("games: task 41 did not run, skipped")
        return
    lists, _scalars = parse_game_output(stdout)
    probe = aggregate(lists[0] or [], questions[19])
    if not probe or not same_tokens(probe, columns[19].get(41, "")):
        print("games: task 41 question 19 did not match the key, skipped", probe, columns[19].get(41))
        return
    per = {19: 0, 20: 0, 21: 0}
    for number in sorted(sources):
        if all(per[item] >= 42 for item in per):
            break
        if number not in games or all(f"ege{exam}-{number}" in seen for exam in (19, 20, 21)):
            continue
        rules = "\n".join(games[number]).strip()
        own = split_questions(rules)
        block = own or split_questions(shared.get(number, ""))
        if len(block) < 3:
            continue
        stdout, _stderr, code = run_source(sources[number], timeout=3)
        if code != 0 or not stdout:
            continue
        lists, scalars = parse_game_output(stdout)
        for offset, exam in enumerate((19, 20, 21)):
            if per[exam] >= 42 or exam not in block:
                continue
            question = block[exam]
            got = aggregate(lists[offset], question) if lists[offset] is not None else None
            source = game_wrapper(sources[number], offset, question) if got else ""
            if not got and scalars[offset] and same_tokens(scalars[offset], columns[exam].get(number, "")):
                got = scalars[offset]
                source = game_wrapper_scalar(sources[number], offset)
            if not got or not same_tokens(got, columns[exam].get(number, "")):
                continue
            if lists[offset] is not None and not agg_code(question):
                continue
            statement = drop_picture(rules) + f"\n\nЗадание {exam}.\n{question}"
            raw = raw_problem(
                problem_id=f"ege{exam}-{number}",
                title=f"ЕГЭ {exam}.{number} — игра",
                topic="ЕГЭ 19–21",
                statement=statement,
                answer=got,
                source=source,
                files=[],
                doc_name="ege1921.doc",
                number=exam,
                tags=[f"ege{exam}"],
            )
            raw["provenance"] = f"Сборник К. Ю. Полякова, задание {exam} к игре {number}. Файл ege2027kp/ege1921.doc."
            before = len(bucket)
            remember(bucket, raw, seen)
            per[exam] += len(bucket) - before
    print("games added", per)


def reflow_catalog(problems: list[dict]) -> int:
    changed = 0
    for item in problems:
        if not str(item.get("topic", "")).startswith("ЕГЭ"):
            continue
        if item.get("id") in EGE5_KEEP:
            continue
        statement = item.get("statement") or ""
        updated = ensure_break(statement)
        if updated != statement:
            item["statement"] = updated
            changed += 1
    return changed


def main() -> None:
    problems = json.loads(PROBLEMS.read_text(encoding="utf-8"))
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    seen = {item["id"] for item in problems}
    changed = reflow_catalog(problems)
    print("reflowed", changed)
    bucket: list[dict] = []
    answers = bank.load_answers()
    fresh = load_column(FRESH_ANSWERS, "10") if FRESH_ANSWERS.is_file() else {}
    print("adding shortest paths")
    add_shortest_paths(bucket, seen, answers["1"])
    print("adding timetables", sum(1 for item in bucket if item["topic"] == "ЕГЭ 1"))
    add_timetables(bucket, seen, answers["1"])
    print("ege1", sum(1 for item in bucket if item["topic"] == "ЕГЭ 1"))
    print("adding words")
    add_word_search(bucket, seen, fresh)
    print("ege10", sum(1 for item in bucket if item["topic"] == "ЕГЭ 10"))
    print("adding turtles")
    add_turtles(bucket, seen, answers["6"])
    print("ege6", sum(1 for item in bucket if item["topic"] == "ЕГЭ 6"))
    print("adding robots")
    add_robots(bucket, seen, answers["18"])
    print("ege18", sum(1 for item in bucket if item["topic"] == "ЕГЭ 18"))
    print("adding processes")
    add_processes(bucket, seen, answers["22"])
    print("ege22", sum(1 for item in bucket if item["topic"] == "ЕГЭ 22"))
    print("adding databases")
    add_databases(bucket, seen, answers["3"])
    print("ege3", sum(1 for item in bucket if item["topic"] == "ЕГЭ 3"))
    print("adding wrapped 4/7/11")
    add_wrapped_solutions(bucket, seen, topic=4, doc="ege4.doc", column=answers["4"], zip_name="4solve.zip", prefix="4", limit=42)
    add_wrapped_solutions(bucket, seen, topic=7, doc="ege7.doc", column=answers["7"], zip_name="7solve.zip", prefix="7", limit=42)
    if "7-2" in answers:
        add_wrapped_solutions(bucket, seen, topic=7, doc="ege7-2.doc", column=answers["7-2"], zip_name="7solve.zip", prefix="7-2", limit=42)
    add_wrapped_solutions(bucket, seen, topic=11, doc="ege11.doc", column=answers["11"], zip_name="11solve.zip", prefix="11", limit=42)
    print("ege4", sum(1 for item in bucket if item["topic"] == "ЕГЭ 4"))
    print("ege7", sum(1 for item in bucket if item["topic"] == "ЕГЭ 7"))
    print("ege11", sum(1 for item in bucket if item["topic"] == "ЕГЭ 11"))
    print("adding clusters")
    add_clusters(bucket, seen, answers["27"])
    print("ege27", sum(1 for item in bucket if item["topic"] == "ЕГЭ 27"))
    print("adding games")
    add_games(bucket, seen, {19: answers["19"], 20: answers["20"], 21: answers["21"]})
    for raw in bucket:
        source = raw.pop("_source")
        problems.append(raw)
        manifest.append({"id": raw["id"], "source": source})
    PROBLEMS.write_text(json.dumps(problems, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("wrote", len(bucket), "new tasks; catalog", len(problems))


if __name__ == "__main__":
    main()
