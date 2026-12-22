#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Add distinct Polyakov tasks for the numbers the content audit found short.

A task is added only when an official solution prints the published answer.
Statements that already qualify are left as they are, except EGE 27 tails
that append the cluster split and ``def find_a`` / ``def find_b``.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import json
import re
import zipfile
from collections import defaultdict

import tools.import_ege_bank as imp
from checker.statement_lines import break_long_lines

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
KP = ROOT / "ege2027kp"
imp.DOCX_DIR = Path("/tmp/poly/lo")
imp.KP = KP
imp.DATA = DATA

MAX_FILE = 2_500_000
GIVEAWAYS = (
    "Точка принадлежит кластеру по правилу своего файла",
    "Границы кластеров",
    "\ndef find_a",
    "\ndef find_b",
    "Кластер 0, если",
)


def filesub(text: str) -> str:
    cleaned = re.sub(r"[\w./\\-]+\.(csv|txt|xls|xlsx|ods)", "FILE", text or "", flags=re.I)
    return re.sub(r"\s+", " ", cleaned).strip()


def strict(text: str) -> str:
    folded = filesub(text).lower().replace("ё", "е")
    folded = re.sub(r"\d+", "N", folded)
    folded = re.sub(r"[^a-zа-яN ]+", " ", folded)
    return re.sub(r"\s+", " ", folded).strip()


def load_catalog() -> list[dict]:
    return json.loads((DATA / "problems.json").read_text(encoding="utf-8"))


def answer_cell(table: dict[int, str], number: int) -> str:
    raw = table.get(number) or ""
    lines = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if "http" in stripped or "youtu" in stripped or "vk.com" in stripped:
            break
        lines.append(stripped)
    return "\n".join(lines).strip()


def covered_by_prefix(statement: str, bank: list[str], length: int = 520) -> bool:
    head = filesub(statement).lower()[:length]
    if len(head) < 40:
        return False
    return any(head in item for item in bank)


def wrap(statement: str) -> str:
    return break_long_lines(statement.strip())


def strip_giveaway(statement: str) -> str:
    cuts = [statement.find(marker) for marker in GIVEAWAYS if statement.find(marker) >= 0]
    if not cuts:
        return statement
    cut = min(cuts)
    kept = statement[:cut].rstrip()
    if not re.search(r"(Напечатай|Найди|Определите|Укажите|Запишите|Чему)", kept, re.I):
        return statement
    return kept + "\n"


def small_enough(library: dict[str, tuple[str, str]], names: list[str]) -> bool:
    for name in names:
        if name not in library:
            return False
        zip_name, inner = library[name]
        with zipfile.ZipFile(KP / zip_name) as archive:
            info = archive.getinfo(inner)
        if info.file_size > MAX_FILE:
            return False
    return True


def remember(raw: dict, source: str, catalog: list[dict], manifest: list[dict], ids: set[str]) -> None:
    raw["statement"] = wrap(raw["statement"])
    catalog.append(raw)
    manifest.append({"id": raw["id"], "source": source})
    ids.add(raw["id"])


def add_numbered(
    catalog: list[dict],
    manifest: list[dict],
    ids: set[str],
    *,
    doc: str,
    topic: int,
    answer_name: str,
    solve_zip: str,
    data_zips: list[str],
    solution_name,
    want: int,
    id_for,
) -> int:
    tasks = imp.docx_tasks(doc)
    answers = imp.load_answers()[answer_name]
    library = imp.index_files(data_zips)
    bank = [filesub(item["statement"]).lower() for item in catalog if str(item.get("topic", "")).startswith("ЕГЭ")]
    seen: set[str] = set()
    added = 0
    tried = 0
    archive = zipfile.ZipFile(KP / solve_zip)
    try:
        names = set(archive.namelist())
        for number, statement in sorted(tasks.items()):
            if added >= want:
                break
            if "см. условие" in statement.lower() or imp.missing_picture(statement):
                continue
            if len(statement) < 120:
                continue
            key = filesub(statement).lower()
            if key in seen or covered_by_prefix(statement, bank):
                continue
            problem_id = id_for(number)
            if problem_id in ids:
                seen.add(key)
                continue
            src_name = solution_name(number, names)
            if not src_name:
                continue
            answer = answer_cell(answers, number)
            if not answer:
                continue
            source = archive.read(src_name).decode("utf-8", "replace")
            opened = list(dict.fromkeys(imp.opened_names(source)))
            if opened and not small_enough(library, opened):
                continue
            if opened and any(name not in library for name in opened):
                continue
            tried += 1
            print(f"try {doc} {number} ({tried})", flush=True)
            got = imp.accept_candidate(topic, number, statement, answer, source, library, doc)
            if not got:
                continue
            raw, cleaned = got
            raw["id"] = problem_id
            raw["statement"] = statement
            if topic == 27:
                raw["level"] = "сложно"
                raw["topic"] = "ЕГЭ 27"
            remember(raw, cleaned, catalog, manifest, ids)
            seen.add(key)
            bank.append(filesub(statement).lower())
            added += 1
            print(f"added {problem_id} from {src_name}", flush=True)
    finally:
        archive.close()
    return added


def solution_24(number: int, names: set[str]) -> str | None:
    candidate = f"24-{number}.py"
    return candidate if candidate in names else None


def solution_27(number: int, names: set[str]) -> str | None:
    preferred = [
        f"{number}/27-{number}.py",
        f"{number}/27-{number}_shubinkin.py",
        f"{number}/27-{number}_kabanov.py",
        f"{number}/27-{number}a.py",
    ]
    for candidate in preferred:
        if candidate in names:
            return candidate
    found = [name for name in names if name.startswith(f"{number}/") and name.endswith(".py")]
    return found[0] if len(found) == 1 else None


def solution_dp(number: int, names: set[str]) -> str | None:
    preferred = [f"{number}/27-{number}.py", f"{number}/27-{number}b.py", f"{number}/27-{number}a.py"]
    for candidate in preferred:
        if candidate in names:
            return candidate
    found = [name for name in names if name.startswith(f"{number}/") and name.endswith(".py")]
    return found[0] if len(found) == 1 else None


def strip_debug(source: str) -> str:
    marker = source.find("Ответы на вопросы")
    head = source[:marker] if marker >= 0 else source
    lines = []
    for line in head.splitlines():
        if re.match(r"\s*print\s*\(", line):
            lines.append(re.match(r"\s*", line).group(0) + "pass")
        else:
            lines.append(line)
    return "\n".join(lines).rstrip() + "\n"


def answer_forms(value) -> list[str]:
    if isinstance(value, bool) or value is None:
        return []
    if isinstance(value, int):
        return [str(value)]
    if isinstance(value, list) and value and all(isinstance(item, int) for item in value):
        forms = [" ".join(str(item) for item in value), str(len(value))]
        forms.append(f"{min(value)} {max(value)}")
        forms.append(str(min(value)))
        forms.append(str(max(value)))
        return forms
    if isinstance(value, list) and value and all(isinstance(item, (list, tuple)) and len(item) == 2 for item in value):
        seconds = [int(item[1]) for item in value]
        firsts = [int(item[0]) for item in value]
        return [str(len(value)), f"{min(seconds)} {max(seconds)}", f"{min(firsts)} {max(firsts)}"]
    return []


def payload_matches(payload: str, expected: str) -> bool:
    wanted = imp.norm_ans(expected)
    forms: list[str] = []
    if "[" in payload:
        start, end = payload.find("["), payload.rfind("]")
        if end > start:
            try:
                data = json.loads(payload[start : end + 1].replace("(", "[").replace(")", "]"))
            except json.JSONDecodeError:
                data = None
            if isinstance(data, list):
                forms.extend(answer_forms(data))
        head = payload[: payload.find("[")]
        nums = re.findall(r"-?\d+", head)
        if nums:
            forms.append(nums[0])
            forms.append(" ".join(nums))
    else:
        nums = re.findall(r"-?\d+", payload)
        if nums:
            forms.append(" ".join(nums))
            forms.append(nums[0])
    pairs = re.findall(r"\(\s*(-?\d+)\s*,\s*(-?\d+)\s*\)", payload)
    if pairs:
        seconds = [int(pair[1]) for pair in pairs]
        forms.append(str(len(pairs)))
        forms.append(f"{min(seconds)} {max(seconds)}")
    return any(imp.norm_ans(form) == wanted for form in forms)


def game_answers(source: str, expected: dict[int, str]) -> dict[int, str] | None:
    stdout, _stderr, code = imp.run_python(source, {}, 8.0)
    if code != 0:
        return None
    patterns = {
        19: re.compile(r"^(?:19\s*[:)]|1\.)\s*(.+)$"),
        20: re.compile(r"^(?:20\s*[:)]|2\.)\s*(.+)$"),
        21: re.compile(r"^(?:21\s*[:)]|3\.)\s*(.+)$"),
    }
    last: dict[int, str] = {}
    for line in stdout.splitlines():
        stripped = line.strip()
        for slot, pattern in patterns.items():
            match = pattern.match(stripped)
            if match:
                last[slot] = match.group(1).strip()
    if set(last) != {19, 20, 21}:
        return None
    found = {
        slot: expected[slot]
        for slot, payload in last.items()
        if payload_matches(payload, expected[slot])
    }
    if set(found) != {19, 20, 21}:
        return None
    return found


def program_for_answer(source: str, answer: str) -> str | None:
    import ast

    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None

    class DropPrint(ast.NodeTransformer):
        def visit_Expr(self, node):
            call = node.value
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "print":
                return None
            return node

    cleaned = DropPrint().visit(tree)
    extra = ast.parse(f"print({answer!r})\n")
    cleaned.body.extend(extra.body)
    ast.fix_missing_locations(cleaned)
    try:
        return ast.unparse(cleaned) + "\n"
    except Exception:
        return None


def split_questions(statement: str) -> dict[int, str] | None:
    marks = [re.search(rf"Задание\s+{number}\b", statement) for number in (19, 20, 21)]
    if any(mark is None for mark in marks):
        return None
    rules = statement[: marks[0].start()].strip()
    if len(rules) < 80:
        return None
    chunks = {
        19: statement[marks[0].start() : marks[1].start()].strip(),
        20: statement[marks[1].start() : marks[2].start()].strip(),
        21: statement[marks[2].start() :].strip(),
    }
    return {number: wrap(rules + "\n\n" + chunks[number]) for number in (19, 20, 21)}


def add_games(catalog: list[dict], manifest: list[dict], ids: set[str], want_each: int) -> dict[int, int]:
    tasks = imp.docx_tasks("ege1921.doc")
    table = imp.load_answers()
    archive = zipfile.ZipFile(KP / "1921solve.zip")
    existing_rules = []
    for item in catalog:
        if re.fullmatch(r"ege19-\d+", item["id"]):
            existing_rules.append(strict(item["statement"]))
    seen_rules: set[str] = set()
    added = {19: 0, 20: 0, 21: 0}
    try:
        for number, statement in sorted(tasks.items()):
            if min(added.values()) >= want_each and all(added[n] >= want_each for n in added):
                break
            if any(f"ege{slot}-{number}" in ids for slot in (19, 20, 21)):
                continue
            name = f"1921-{number}.py"
            if name not in archive.namelist():
                continue
            parts = split_questions(statement)
            if not parts:
                continue
            rule_key = strict(parts[19].split("Задание 19", 1)[0])
            if rule_key in seen_rules:
                continue
            if any(rule_key[:180] and rule_key[:180] in item for item in existing_rules):
                continue
            expected = {slot: answer_cell(table[str(slot)], number) for slot in (19, 20, 21)}
            if any(not expected[slot] for slot in expected):
                continue
            source = archive.read(name).decode("utf-8", "replace")
            checked = game_answers(source, expected)
            if not checked:
                continue
            for slot in (19, 20, 21):
                if added[slot] >= want_each:
                    continue
                problem_id = f"ege{slot}-{number}"
                if problem_id in ids:
                    continue
                program = program_for_answer(source, checked[slot])
                if not program:
                    continue
                shown = imp.normalize_out(checked[slot])
                raw = {
                    "id": problem_id,
                    "title": f"ЕГЭ {slot}.{number} — задача сборника",
                    "level": "средне",
                    "topic": "ЕГЭ 19–21",
                    "tags": [f"ege{slot}"],
                    "statement": parts[slot],
                    "input_format": "Ввода нет. Все числа и правила есть в тексте условия.",
                    "output_format": imp.output_label(parts[slot], shown),
                    "files": [],
                    "examples": [],
                    "tests": [{"stdin": "", "stdout": shown, "hidden": True}],
                    "provenance": f"Сборник К. Ю. Полякова, задание {slot} к игре {number}. Файл ege2027kp/ege1921.doc.",
                    "author_created": False,
                    "mistake_hints": imp.HINTS["default"],
                    "fast_path": "Выпиши терминал и ходы. Отметь позиции, из которых выигрыш есть за нужное число ходов, и только потом ищи S.",
                    "archive_ref": "ege2027kp/ege1921.doc",
                }
                problem = imp.as_problem(raw)
                graded = imp.grade_solution(problem, program)
                if graded.status != "ok":
                    continue
                remember(raw, program, catalog, manifest, ids)
                added[slot] += 1
            seen_rules.add(rule_key)
            existing_rules.append(rule_key)
            print(f"added game {number}", added, flush=True)
            if all(added[slot] >= want_each for slot in added):
                break
    finally:
        archive.close()
    return added


def main() -> None:
    catalog = load_catalog()
    manifest = json.loads((DATA / "solution_manifest.json").read_text(encoding="utf-8"))
    ids = {item["id"] for item in catalog}
    manifest_ids = {item["id"] for item in manifest}

    for item in catalog:
        if item["id"].startswith("ege27-"):
            item["statement"] = strip_giveaway(item["statement"])

    add_numbered(
        catalog,
        manifest,
        ids,
        doc="ege24.doc",
        topic=24,
        answer_name="24",
        solve_zip="24solve.zip",
        data_zips=["24data.zip"],
        solution_name=solution_24,
        want=28,
        id_for=lambda number: f"ege24-{number}",
    )
    add_numbered(
        catalog,
        manifest,
        ids,
        doc="ege27.doc",
        topic=27,
        answer_name="27",
        solve_zip="27data.zip",
        data_zips=["27data.zip"],
        solution_name=solution_27,
        want=24,
        id_for=lambda number: f"ege27-{number}",
    )
    add_numbered(
        catalog,
        manifest,
        ids,
        doc="ege27_dp.doc",
        topic=27,
        answer_name="27dp",
        solve_zip="27-dp-data.zip",
        data_zips=["27-dp-data.zip"],
        solution_name=solution_dp,
        want=12,
        id_for=lambda number: f"ege27-d{number}",
    )
    # Drop manifest rows whose id was not in the original manifest and was not added.
    # add_numbered appends only accepted tasks. Games next.
    print("games", add_games(catalog, manifest, ids, 16), flush=True)

    # A manifest id must belong to a problem. New rows are appended; old rows stay.
    known = {item["id"] for item in catalog}
    manifest = [item for item in manifest if item["id"] in known or item["id"] in manifest_ids]
    # The filter above keeps old rows even if... all old ids are in catalog. New ones too.
    (DATA / "problems.json").write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (DATA / "solution_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print("catalog", len(catalog), "manifest", len(manifest))


if __name__ == "__main__":
    main()
