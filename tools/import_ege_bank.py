#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fill ЕГЭ 1–27 from the Polyakov collection shipped in ege2027kp/.

Statements come from the .doc files. Expected output is the answer in
answers.csv, and it is kept only when a solution from the collection (or a
direct reading of that answer from the statement's numbers) prints it.
"""

from __future__ import annotations

import argparse
import ast
import csv
import json
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from checker.grade import grade_solution  # noqa: E402
from checker.models import Example, Problem, TestCase  # noqa: E402
from checker.safety import find_forbidden  # noqa: E402

KP = ROOT / "ege2027kp"
TXT = Path("/tmp/poly/txt")
DATA = ROOT / "data"
TARGET = 42

# App topic -> Polyakov document, answer column, solution zip, filename prefix.
# Topic 13 in the app is IP addressing; this bundle stores those statements in
# ege10.doc and column 10. Topic 23 in the app is the calculator / program
# count; this bundle stores those statements in ege13.doc and column 13.
SPECS = [
    (2, "ege2.doc", "2", "2solve.zip", "2", None),
    (4, "ege4.doc", "4", "4solve.zip", "4", None),
    (5, "ege5.doc", "5", "5solve.zip", "5", None),
    (6, "ege6.doc", "6", "6solve.zip", "6", None),
    (7, "ege7.doc", "7", "7solve.zip", "7", None),
    (8, "ege8.doc", "8", "8solve.zip", "8", None),
    (9, "ege9.doc", "9", "9solve.zip", "9", "9data.zip"),
    (11, "ege11.doc", "11", "11solve.zip", "11", None),
    (12, "ege12.doc", "12", "12solve.zip", "12", None),
    (14, "ege14.doc", "14", "14solve.zip", "14", None),
    (15, "ege15.doc", "15", "15solve.zip", "15", None),
    (16, "ege16.doc", "16", "16solve.zip", "16", None),
    (17, "ege17.doc", "17", "17solve.zip", "17", "17data.zip"),
    (23, "ege13.doc", "13", "13solve.zip", "13", None),
    (24, "ege24.doc", "24", "24solve.zip", "24", "24data.zip"),
    (25, "ege25.doc", "25", "25solve.zip", "25", None),
    (26, "ege26.doc", "26", "26solve.zip", "26", "26data.zip"),
]

DOC_FOR_TOPIC = {
    2: "ege2.doc",
    4: "ege4.doc",
    5: "ege5.doc",
    6: "ege6.doc",
    7: "ege7.doc",
    8: "ege8.doc",
    9: "ege9.doc",
    11: "ege11.doc",
    12: "ege12.doc",
    13: "ege10.doc",
    14: "ege14.doc",
    15: "ege15.doc",
    16: "ege16.doc",
    17: "ege17.doc",
    23: "ege13.doc",
    24: "ege24.doc",
    25: "ege25.doc",
    26: "ege26.doc",
}

YEAR_RE = re.compile(
    r"(ЕГЭ\s*[-–]?\s*20\d\d|КЕГЭ|ЕГКР|демо\s*[-–]?\s*20\d\d|апробац|досрочн\w*\s+ЕГЭ|открыт\w*\s+вариант)",
    re.IGNORECASE,
)
QUESTION_RE = re.compile(
    r"(Укажите|Определите|Найдите|Найди|Сколько|Для какого|Выпишите|Запишите|Каково|Чему равно|В ответе|равен_{0,5}\.?$|равно\b)",
    re.IGNORECASE,
)
STRUCT_RE = re.compile(
    r"^(?:"
    r"\d+\."
    r"|[а-яёa-z]\)"
    r"|6\)"
    r"|Пример\b|Например\b"
    r"|Укажите\b|Определите\b|Найдите\b|Найди\b|Сколько\b"
    r"|Для какого\b|В результате\b|В ответе\b|Запишите\b"
    r"|Выпишите\b"
    r")",
    re.IGNORECASE,
)
SHORT_IDS = {"ege8-word-abc", "ege24-long-c", "ege24-pattern-bafe", "ege24-no-aa"}
EGE5_KEEP = {
    "ege5-282", "ege5-285", "ege5-291", "ege5-292", "ege5-301", "ege5-315",
    "ege5-333", "ege5-334", "ege5-372", "ege5-373", "ege5-374", "ege5-375",
    "ege5-376", "ege5-377", "ege5-397", "ege5-398", "ege5-399", "ege5-400",
    "ege5-413", "ege5-414", "ege5-428", "ege5-429", "ege5-430", "ege5-431",
    "ege5-432", "ege5-433", "ege5-434", "ege5-435", "ege5-436", "ege5-437",
}

FAST = {
    2: "Перебери перестановки столбцов и строки из 0 и 1. Импликация — это (not a) or b.",
    4: "Проверь условие Фано: ни один код не является началом другого, если так сказано.",
    5: "Перебери N, построй R по правилу из условия и оставь минимум или максимум.",
    6: "Повтори команды Черепахи на сетке и посчитай то, что спрашивают: точки, периметр или площадь.",
    7: "Переведи всё в биты, умножь и только в конце переведи в байты с округлением вверх.",
    8: "Перебери слова product или перестановками и оставь те, что подходят под условие.",
    9: "Прочитай каждую строку файла и проверь оба условия из текста.",
    11: "Найди минимальное число бит на символ и умножь на длину. Байты округляй вверх в конце.",
    12: "Заменяй первое вхождение за шаг, пока нашлось() не станет ложным.",
    13: "Адрес сети — это IP и маска по битам. Номер узла — биты, где в маске нули.",
    14: "Переведи все числа в одну систему и перебери цифры, которые ещё не заняты.",
    15: "Импликация — (not p) or q. Перебери концы отрезка A и проверь формулу на целых точках.",
    16: "Запиши рекуррентность как функцию с кэшем и посчитай то, что просят: значение, сумму или количество.",
    17: "Один проход по файлу: найди опорное число, затем пары или тройки соседних элементов.",
    23: "Посчитай число программ динамикой: из каждого числа есть только ходы из условия.",
    24: "Один проход по строке файла. В ответ обычно длина, а не сама цепочка.",
    25: "Перебери числа отрезка или маску и печатай их в том порядке, который просит условие.",
    26: "Сгруппируй записи файла и выбери рекорд по правилу из текста.",
}

HINTS = {
    "default": [
        {
            "title": "В ответ попало не то число",
            "detail": "Сверь, что печатать: исходное N, результат R, количество или оба числа. Лишний текст ломает проверку.",
            "signal": "format",
        },
        {
            "title": "Граница отрезка не та",
            "detail": "«Больше» не включает границу, «не меньше» и «не превышает» включают. Проверь оба конца.",
            "signal": "boundary",
        },
    ],
}


def decode(raw: bytes) -> str:
    for enc in ("utf-8", "cp1251"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def norm_ans(text: str) -> str:
    return " ".join((text or "").replace(",", " ").replace(";", " ").split())


def normalize_out(text: str) -> str:
    lines = [line.rstrip() for line in (text or "").replace("\r\n", "\n").split("\n")]
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines)


def load_answers() -> dict[str, dict[int, str]]:
    with (KP / "answers.csv").open(encoding="cp1251", newline="") as handle:
        rows = list(csv.reader(handle))
    header = rows[0]
    out: dict[str, dict[int, str]] = {name: {} for name in header[1:] if name}
    for row in rows[1:]:
        if not row or not row[0].strip().isdigit():
            continue
        number = int(row[0])
        for name, index in ((name, header.index(name)) for name in out):
            cell = row[index] if index < len(row) else ""
            lines = []
            for line in cell.splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                if "http" in stripped or "youtu" in stripped or "vk.com" in stripped:
                    break
                lines.append(stripped)
            out[name][number] = "\n".join(lines).strip()
    return out


WML = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
DOCX_DIR = Path("/tmp/poly/lo")


def ensure_docx(doc_name: str) -> Path:
    target = DOCX_DIR / doc_name.replace(".doc", ".docx")
    if target.is_file() and target.stat().st_size > 1000:
        return target
    DOCX_DIR.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["soffice", "--headless", "--norestore", "--convert-to", "docx", "--outdir", str(DOCX_DIR), str(KP / doc_name)],
        check=True,
        capture_output=True,
    )
    return target


# Symbol-font glyphs Polyakov uses for logic. Checked against 2-185.py and 2-211.py.
SYMBOL = {
    "f0d9": "∧",
    "f0da": "∨",
    "f0ae": "→",
    "f0ba": "≡",
    "f0d8": "¬",
    "f0b9": "≠",
    "f0d7": "·",
    "f020": " ",
}


def _paragraph_text(paragraph) -> str:
    bits: list[str] = []
    for run in paragraph.findall(WML + "r"):
        props = run.find(WML + "rPr")
        superscript = False
        if props is not None:
            align = props.find(WML + "vertAlign")
            superscript = align is not None and align.get(WML + "val") == "superscript"
        for node in list(run):
            if node.tag == WML + "t" and node.text:
                text = node.text.replace("⌐", "¬")
                bits.append(("^" + text) if superscript else text)
            elif node.tag == WML + "sym":
                bits.append(SYMBOL.get((node.get(WML + "char") or "").lower(), ""))
    return "".join(bits).strip()


def _table_text(table) -> str:
    rows: list[str] = []
    for row in table.findall(WML + "tr"):
        cells: list[str] = []
        for cell in row.findall(WML + "tc"):
            parts = [_paragraph_text(paragraph) for paragraph in cell.findall(WML + "p")]
            cells.append(" ".join(part for part in parts if part).strip())
        if any(cells):
            rows.append(" | ".join(cells))
    return "\n".join(rows)


def _task_num_ids(archive: zipfile.ZipFile) -> set[str]:
    if "word/numbering.xml" not in archive.namelist():
        return set()
    root = ET.fromstring(archive.read("word/numbering.xml"))
    abstracts: set[str] = set()
    for abstract in root.findall(WML + "abstractNum"):
        for level in abstract.findall(WML + "lvl"):
            if level.get(WML + "ilvl") != "0":
                continue
            label = level.find(WML + "lvlText")
            fmt = level.find(WML + "numFmt")
            if (
                label is not None
                and label.get(WML + "val") == "%1)"
                and fmt is not None
                and fmt.get(WML + "val") == "decimal"
            ):
                abstracts.add(abstract.get(WML + "abstractNumId") or "")
    found: set[str] = set()
    for num in root.findall(WML + "num"):
        abstract = num.find(WML + "abstractNumId")
        if abstract is not None and abstract.get(WML + "val") in abstracts:
            found.add(num.get(WML + "numId") or "")
    return {item for item in found if item}


def docx_tasks(doc_name: str) -> dict[int, str]:
    path = ensure_docx(doc_name)
    with zipfile.ZipFile(path) as archive:
        num_ids = _task_num_ids(archive)
        root = ET.fromstring(archive.read("word/document.xml"))
    body = root.find(WML + "body")
    blocks = list(body) if body is not None else []
    paragraphs = [node for node in blocks if node.tag == WML + "p"]
    seen: dict[str, int] = {}
    best_count = 0
    best_id = ""
    for paragraph in paragraphs:
        props = paragraph.find(WML + "pPr")
        if props is None:
            continue
        num = props.find(WML + "numPr")
        if num is None:
            continue
        num_id = num.find(WML + "numId")
        level = num.find(WML + "ilvl")
        if num_id is None or num_id.get(WML + "val") not in num_ids:
            continue
        if level is not None and level.get(WML + "val") not in {None, "0"}:
            continue
        key = num_id.get(WML + "val") or ""
        seen[key] = seen.get(key, 0) + 1
    if seen:
        best_id = max(seen, key=seen.get)
        best_count = seen[best_id]
    if best_count < 5:
        return {}
    tasks: dict[int, list[str]] = {}
    current: int | None = None
    counter = 0
    for block in blocks:
        if block.tag == WML + "tbl":
            rendered = _table_text(block)
            if current is not None and rendered:
                tasks[current].append(rendered)
            continue
        if block.tag != WML + "p":
            continue
        paragraph = block
        props = paragraph.find(WML + "pPr")
        num = props.find(WML + "numPr") if props is not None else None
        is_task = False
        if num is not None:
            num_id = num.find(WML + "numId")
            level = num.find(WML + "ilvl")
            if num_id is not None and num_id.get(WML + "val") == best_id and (
                level is None or level.get(WML + "val") in {None, "0"}
            ):
                is_task = True
        text = _paragraph_text(paragraph)
        if is_task:
            counter += 1
            current = counter
            tasks[current] = []
            if text:
                tasks[current].append(text)
            continue
        if current is None or not text:
            continue
        if re.match(r"^(Решение|Ответ)\b", text):
            current = None
            continue
        if text.startswith("Пример") and any(" | " in line for line in tasks.get(current, [])):
            current = None
            continue
        if text.startswith("6)") and re.match(r"^6\)\s+\S", text):
            text = "б)" + text[2:]
        tasks[current].append(text)
    found: dict[int, str] = {}
    for number, lines in tasks.items():
        statement = assemble_lines(lines)
        if len(statement) < 80 or ("?" not in statement and not QUESTION_RE.search(statement)):
            continue
        if missing_picture(statement):
            continue
        found[number] = statement
    return found


def assemble_lines(lines: list[str]) -> str:
    output: list[str] = []
    for line in lines:
        if output and re.match(
            r"^(Пример|Например|Укажите|Определите|Найдите|Сколько|Для какого|В результате|В ответе)",
            line,
        ):
            output.append("")
        output.append(line)
    return fix_subpoints("\n".join(output).strip())


def fix_subpoints(text: str) -> str:
    return re.sub(r"(?m)^6\)(?=\s+\S)", "б)", text)


def reflow(chunk: str) -> str:
    kept: list[str] = []
    for line in chunk.splitlines():
        stripped = line.strip()
        if re.match(r"^(Решение|Ответ)\b", stripped):
            break
        kept.append(line)
    paragraphs: list[str] = []
    buf = ""

    def flush() -> None:
        nonlocal buf
        if buf.strip():
            paragraphs.append(re.sub(r"\s+", " ", buf).strip())
        buf = ""

    for line in kept:
        stripped = line.strip()
        if not stripped or stripped == "|":
            flush()
            continue
        if stripped.startswith("6)") and re.match(r"^6\)\s+\S", stripped):
            stripped = "б)" + stripped[2:]
        if STRUCT_RE.match(stripped) or not buf:
            flush()
            buf = stripped
        elif buf.endswith("-") and not buf.endswith(" -"):
            buf = buf[:-1] + stripped
        else:
            buf = f"{buf} {stripped}"
    flush()
    lines: list[str] = []
    for index, paragraph in enumerate(paragraphs):
        if index and re.match(r"^(Пример|Например|Укажите|Определите|Найдите|Сколько|Для какого|В результате|В ответе)", paragraph):
            lines.append("")
        lines.append(paragraph)
    return fix_subpoints("\n".join(lines).strip())


def parse_tasks(text: str) -> dict[int, str]:
    marks = list(re.finditer(r"(?m)^(\d+)\)\s+", text))
    found: dict[int, str] = {}
    for index, mark in enumerate(marks):
        number = int(mark.group(1))
        end = marks[index + 1].start() if index + 1 < len(marks) else len(text)
        statement = reflow(text[mark.end() : end])
        if len(statement) < 80 or not QUESTION_RE.search(statement):
            continue
        if missing_picture(statement):
            continue
        previous = found.get(number, "")
        if len(statement) > len(previous):
            found[number] = statement
    return found


def missing_picture(text: str) -> bool:
    low = text.lower()
    if not any(token in low for token in ("[pic]", "на рисунке", "см. рис", "приведенного лабиринта", "приведённого лабиринта")):
        return False
    if any(token in low for token in ("вперёд", "вперед", "повтори", "заменить", "нашлось")):
        return False
    if len(re.findall(r"\d{1,2}:\d{2}", text)) >= 4:
        return False
    if text.count(" | ") >= 4 and re.search(r"[01?]", text):
        return False
    return True


def topic_allows(topic: int, statement: str) -> bool:
    low = statement.lower()
    if topic == 6 and not any(token in low for token in ("вперёд", "вперед", "повтори", "черепаш", "черепаха")):
        return False
    if topic == 12 and "замен" not in low and "нашлось" not in low and "редактор" not in low:
        return False
    if topic == 23 and "команд" not in low and "программ" not in low:
        return False
    return True


def output_label(statement: str, answer: str) -> str:
    match = re.search(r"В ответе запишите[^\n]{0,220}", statement)
    if match:
        sentence = match.group(0).strip().rstrip(".")
        return sentence + "."
    lines = [line for line in answer.splitlines() if line.strip()]
    if len(lines) > 1:
        return "Каждый результат с новой строки, без пояснений."
    parts = norm_ans(lines[0] if lines else "").split()
    if len(parts) == 1 and re.fullmatch(r"-?\d+", parts[0]):
        return "Одно целое число, без пояснений."
    if parts and all(re.fullmatch(r"-?\d+", part) for part in parts):
        return f"{len(parts)} целых чисел через пробел, без пояснений."
    return "Строка ответа без пояснений: ровно то, что просят в последнем вопросе условия."


def input_label(files: list[str]) -> str:
    if not files:
        return "Ввода нет. Все числа и правила есть в тексте условия."
    names = [Path(item).name for item in files]
    shown = ", ".join(f"open('{name}')" for name in names)
    if len(names) == 1:
        return f"Клавиатурного ввода нет. Данные в файле {names[0]}: {shown}."
    return f"Клавиатурного ввода нет. Открой каждый файл по его имени: {shown}."


def examples_from(statement: str, answer: str) -> list[dict[str, str]]:
    match = re.search(r"На экран выводится число\s+(\d+)", statement)
    if not match:
        return []
    sample = match.group(1)
    if norm_ans(sample) == norm_ans(answer):
        return []
    return [{"stdin": "", "stdout": sample}]


def year_blurb(statement: str) -> str:
    match = YEAR_RE.search(statement)
    if not match:
        return ""
    return match.group(0).strip()


def title_for(topic: int, number: int, statement: str) -> str:
    year = year_blurb(statement)
    if year:
        return f"ЕГЭ {topic}.{number} — {year}"
    return f"ЕГЭ {topic}.{number} — задача сборника"


def tags_for(topic: int, answer: str, files: list[str]) -> list[str]:
    tags = [f"ege{topic}"]
    if files:
        tags.append("file_input")
    lines = [line for line in answer.splitlines() if line.strip()]
    parts = norm_ans(lines[0]).split() if len(lines) == 1 else []
    if len(lines) > 1:
        tags.append("multi_line_out")
    elif len(parts) == 1 and re.fullmatch(r"-?\d+", parts[0]):
        tags.append("single_int_out")
    elif len(parts) == 2 and all(re.fullmatch(r"-?\d+", part) for part in parts):
        tags.append("two_int_out")
    return tags


def index_files(zip_names: list[str]) -> dict[str, tuple[str, str]]:
    found: dict[str, tuple[str, str]] = {}
    for zip_name in zip_names:
        path = KP / zip_name
        if not path.is_file():
            continue
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                base = Path(name).name
                if not base or base.endswith("/"):
                    continue
                suffix = Path(base).suffix.lower()
                if suffix not in {".txt", ".csv"}:
                    continue
                found.setdefault(base, (zip_name, name))
    return found


def read_zip(zip_name: str, inner: str) -> bytes:
    with zipfile.ZipFile(KP / zip_name) as archive:
        return archive.read(inner)


def solution_index(zip_name: str, prefix: str) -> dict[int, str]:
    found: dict[int, str] = {}
    with zipfile.ZipFile(KP / zip_name) as archive:
        for name in archive.namelist():
            base = Path(name).name
            match = re.fullmatch(rf"{re.escape(prefix)}-(\d+)\.py", base, flags=re.IGNORECASE)
            if not match:
                continue
            number = int(match.group(1))
            if number not in found:
                found[number] = name
    return found


def opened_names(source: str) -> list[str]:
    return [Path(name).name for name in re.findall(r"open\(\s*['\"]([^'\"]+)['\"]", source)]


def run_python(source: str, files: dict[str, bytes], timeout: float) -> tuple[str, str, int]:
    with tempfile.TemporaryDirectory() as folder:
        directory = Path(folder)
        (directory / "s.py").write_text(source, encoding="utf-8")
        for name, data in files.items():
            (directory / name).write_bytes(data)
        try:
            completed = subprocess.run(
                [sys.executable, "-I", "-B", "s.py"],
                cwd=directory,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return "", "timeout", -1
        return completed.stdout, completed.stderr, completed.returncode


def print_nodes(source: str) -> list[ast.Call]:
    tree = ast.parse(source)
    nodes = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print":
            nodes.append(node)
    nodes.sort(key=lambda node: (node.lineno, node.col_offset))
    return nodes


def whole_line(source: str, node: ast.AST) -> bool:
    lines = source.splitlines()
    end = getattr(node, "end_lineno", node.lineno)
    chunk = "\n".join(lines[node.lineno - 1 : end]).strip()
    return chunk.startswith("print") or chunk.startswith("exit") or chunk.startswith("quit")


def drop_lines(source: str, nodes: list[ast.AST]) -> str:
    kill: set[int] = set()
    for node in nodes:
        end = getattr(node, "end_lineno", node.lineno)
        for line in range(node.lineno, end + 1):
            kill.add(line)
    kept: list[str] = []
    for index, line in enumerate(source.splitlines(), 1):
        if index in kill:
            indent = re.match(r"\s*", line).group(0)
            if not kept or kept[-1].strip() != "pass":
                kept.append(f"{indent}pass")
            continue
        kept.append(line)
    return "\n".join(kept).rstrip() + "\n"


def prepare_source(source: str, mode: str) -> str | None:
    source = source.replace("\r\n", "\n")
    if "turtle" in source or re.search(r"(?m)^(?!\s*#).*\binput\s*\(", source):
        return None
    try:
        prints = print_nodes(source)
        tree = ast.parse(source)
    except SyntaxError:
        return None
    exits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"exit", "quit"}:
            exits.append(node)
    if any(not whole_line(source, node) for node in exits):
        return None
    source = drop_lines(source, exits) if exits else source
    try:
        prints = print_nodes(source)
    except SyntaxError:
        return None
    if mode == "full":
        return source
    if mode == "last":
        if len(prints) <= 1:
            return source
        doomed = prints[:-1]
        if any(not whole_line(source, node) for node in doomed):
            return None
        return drop_lines(source, doomed)
    if mode == "count":
        if not prints or any(not whole_line(source, node) for node in prints):
            return None
        body = drop_lines(source, prints)
        return body + "_found = _found + 1 if False else 0\n"  # placeholder, replaced below
    return None


def choose_mode(stdout: str, answer: str, statement: str) -> str | None:
    got = normalize_out(stdout)
    if not got or not answer:
        return None
    if norm_ans(got) == norm_ans(answer):
        return "full"
    last = [line for line in got.splitlines() if line.strip() and not line.strip().startswith("***")]
    if last and norm_ans(last[-1]) == norm_ans(answer):
        return "last"
    useful = [line for line in got.splitlines() if line.strip() and not line.strip().startswith("***")]
    if useful and "сколько" in statement.lower() and norm_ans(str(len(useful))) == norm_ans(answer):
        return "count"
    return None


def count_source(source: str) -> str | None:
    try:
        prints = print_nodes(source)
    except SyntaxError:
        return None
    if not prints or any(not whole_line(source, node) for node in prints):
        return None
    lines = source.splitlines()
    kill: set[int] = set()
    for node in prints:
        end = getattr(node, "end_lineno", node.lineno)
        for line in range(node.lineno, end + 1):
            kill.add(line)
    kept = []
    inserted = False
    for index, line in enumerate(lines, 1):
        if index in kill:
            if not inserted:
                kept.append("_found = []")
                inserted = True
            indent = re.match(r"\s*", line).group(0)
            kept.append(f"{indent}_found.append(1)")
            continue
        kept.append(line)
    if not inserted:
        return None
    kept.append("print(len(_found))")
    return "\n".join(kept).rstrip() + "\n"


def materialize_files(topic: int, names: list[str], library: dict[str, tuple[str, str]]) -> list[str] | None:
    relative: list[str] = []
    for name in names:
        if name not in library:
            return None
        zip_name, inner = library[name]
        folder = DATA / f"ege{topic}"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / name
        if not target.is_file():
            target.write_bytes(read_zip(zip_name, inner))
        relative.append(f"ege{topic}/{name}")
    return relative


def build_raw(topic: int, number: int, statement: str, answer: str, source: str, files: list[str], doc_name: str) -> dict:
    shown = normalize_out(answer if norm_ans(answer) == norm_ans(source_answer_placeholder(source)) else answer)
    # The caller passes the verified program output as `answer`.
    hints = HINTS["default"]
    return {
        "id": f"ege{topic}-{number}",
        "title": title_for(topic, number, statement),
        "level": "средне",
        "topic": f"ЕГЭ {topic}",
        "tags": tags_for(topic, shown, files),
        "statement": statement,
        "input_format": input_label(files),
        "output_format": output_label(statement, shown),
        "files": files,
        "examples": examples_from(statement, shown),
        "tests": [{"stdin": "", "stdout": shown, "hidden": True, **({"file": files[0]} if len(files) == 1 else {})}],
        "provenance": (
            f"Сборник К. Ю. Полякова, задача {number}"
            + (f", {year_blurb(statement)}" if year_blurb(statement) else "")
            + f". Файл ege2027kp/{doc_name}."
        ),
        "author_created": False,
        "mistake_hints": hints,
        "fast_path": FAST.get(topic, "Сначала реши маленький пример из условия, потом перенеси тот же ход на все данные."),
        "archive_ref": f"ege2027kp/{doc_name}",
    }


def source_answer_placeholder(source: str) -> str:
    return ""


def as_problem(raw: dict) -> Problem:
    return Problem(
        id=raw["id"],
        title=raw["title"],
        level=raw["level"],
        topic=raw["topic"],
        statement=raw["statement"],
        input_format=raw["input_format"],
        output_format=raw["output_format"],
        tags=list(raw["tags"]),
        examples=[Example(**item) for item in raw["examples"]],
        tests=[TestCase(**item) for item in raw["tests"]],
        files=list(raw["files"]),
        provenance=raw["provenance"],
        author_created=False,
        mistake_hints=raw["mistake_hints"],
        fast_path=raw["fast_path"],
        archive_ref=raw["archive_ref"],
    )


def accept_candidate(
    topic: int,
    number: int,
    statement: str,
    answer: str,
    original: str,
    library: dict[str, tuple[str, str]],
    doc_name: str,
) -> tuple[dict, str] | None:
    if "turtle" in original:
        return None
    file_names = opened_names(original)
    file_bytes: dict[str, bytes] = {}
    if file_names:
        for name in file_names:
            if name not in library:
                return None
            zip_name, inner = library[name]
            file_bytes[name] = read_zip(zip_name, inner)
    timeout = 4.0 if file_names else 3.2
    stdout, _stderr, code = run_python(original, file_bytes, timeout)
    if code != 0:
        return None
    mode = choose_mode(stdout, answer, statement)
    if mode is None:
        return None
    if mode == "count":
        cleaned = count_source(original)
    else:
        cleaned = prepare_source(original, mode)
    if not cleaned:
        return None
    stdout2, _stderr2, code2 = run_python(cleaned, file_bytes, timeout)
    if code2 != 0 or norm_ans(normalize_out(stdout2)) != norm_ans(answer):
        return None
    shown = normalize_out(stdout2)
    relative = []
    if file_names:
        relative = materialize_files(topic, file_names, library) or []
        if len(relative) != len(file_names):
            return None
    blocked = find_forbidden(cleaned, allow_open=bool(relative))
    if blocked:
        return None
    raw = build_raw(topic, number, statement, shown, cleaned, relative, doc_name)
    # Single-file tests should name the file so the sandbox opens that fixture.
    if len(relative) == 1:
        raw["tests"][0]["file"] = relative[0]
    problem = as_problem(raw)
    graded = grade_solution(problem, cleaned)
    if graded.status != "ok":
        return None
    return raw, cleaned


def is_drill(item: dict) -> bool:
    problem_id = str(item.get("id", ""))
    if problem_id.startswith("archive-") or problem_id.startswith("author-ege"):
        return True
    if "-start-" in problem_id or "-hard-" in problem_id or problem_id in SHORT_IDS:
        return True
    return False


def qualifying_kept(item: dict) -> bool:
    if is_drill(item):
        return False
    if not str(item.get("topic", "")).startswith("ЕГЭ"):
        return False
    statement = str(item.get("statement") or "")
    if len(statement) < 70:
        return False
    if missing_picture(statement):
        return False
    if str(item.get("provenance", "")).lower().find("адаптация") >= 0 and len(statement) < 400:
        return False
    return True


def _same_task(old: str, new: str) -> bool:
    def squash(text: str) -> str:
        return re.sub(r"^\d+", "", re.sub(r"\W+", "", text or ""))

    left = squash(old)
    right = squash(new)
    if len(right) < 24 or len(left) < 24:
        return False
    return right[:28] in left[:90] or left[:28] in right[:90]


def fix_kept(item: dict, parsed: dict[int, dict[int, str]]) -> None:
    problem_id = item["id"]
    statement = item.get("statement") or ""
    if problem_id in EGE5_KEEP:
        item["statement"] = fix_subpoints(statement)
        return
    match = re.fullmatch(r"ege(\d+)-(\d+)", problem_id)
    if match:
        topic = int(match.group(1))
        number = int(match.group(2))
        source = parsed.get(topic, {}).get(number)
        if source and _same_task(statement, source):
            single_line = statement.count("\n") == 0 and len(statement) > 160
            stray_p = statement.strip().endswith("\np") or statement.strip().splitlines()[-1:] == ["p"]
            if single_line or stray_p or problem_id == "ege13-32":
                item["statement"] = source
    output = item.get("output_format") or ""
    if "см. условие" in output or "как указано в условии" in output:
        stdout = ""
        tests = item.get("tests") or []
        if tests:
            stdout = str(tests[0].get("stdout") or "")
        item["output_format"] = output_label(item.get("statement") or "", stdout)
    if problem_id == "ege13-32":
        source = parsed.get(13, {}).get(32)
        if source:
            item["statement"] = source
            item["output_format"] = "Одно целое число — номер компьютера в сети."
            item["provenance"] = "Сборник К. Ю. Полякова, задача 32. Файл ege2027kp/ege10.doc."


def host_tasks(parsed_ip: dict[int, str], answers: dict[int, str], existing: set[str]) -> list[tuple[dict, str]]:
    made = []
    pattern = re.compile(
        r"маск[аеи]\s+подсети\s+(\d+\.\d+\.\d+\.\d+).{0,80}?(\d+\.\d+\.\d+\.\d+).{0,80}?номер компьютера",
        re.IGNORECASE | re.DOTALL,
    )
    for number, statement in sorted(parsed_ip.items()):
        problem_id = f"ege13-{number}"
        if problem_id in existing:
            continue
        match = pattern.search(statement.replace("\n", " "))
        if not match:
            continue
        mask, ip = match.group(1), match.group(2)
        source = (
            "import ipaddress\n"
            f"ip = int(ipaddress.ip_address('{ip}'))\n"
            f"mask = int(ipaddress.ip_address('{mask}'))\n"
            "print(ip & ~mask & 0xFFFFFFFF)\n"
        )
        answer = answers.get(number, "")
        stdout, _stderr, code = run_python(source, {}, 2)
        if code != 0 or norm_ans(normalize_out(stdout)) != norm_ans(answer):
            continue
        raw = build_raw(13, number, statement, normalize_out(stdout), source, [], "ege10.doc")
        problem = as_problem(raw)
        if grade_solution(problem, source).status != "ok":
            continue
        made.append((raw, source))
    return made


def collect_topic(
    topic: int,
    doc_txt: str,
    column: str,
    zip_name: str,
    prefix: str,
    answers: dict[str, dict[int, str]],
    library: dict[str, tuple[str, str]],
    existing_ids: set[str],
    need: int,
) -> list[tuple[dict, str]]:
    if need <= 0:
        return []
    tasks = docx_tasks(doc_txt)
    solutions = solution_index(zip_name, prefix)
    ranked = sorted(tasks, key=lambda number: (0 if YEAR_RE.search(tasks[number]) else 1, number))
    accepted: list[tuple[dict, str]] = []
    doc_name = DOC_FOR_TOPIC.get(topic, doc_txt.replace(".txt", ".doc"))
    for number in ranked:
        if len(accepted) >= need:
            break
        problem_id = f"ege{topic}-{number}"
        if problem_id in existing_ids or problem_id in EGE5_KEEP and topic == 5:
            continue
        statement = tasks[number]
        if not topic_allows(topic, statement):
            continue
        inner = solutions.get(number)
        if not inner:
            continue
        answer = answers.get(column, {}).get(number, "")
        if not answer:
            continue
        original = decode(read_zip(zip_name, inner))
        got = accept_candidate(topic, number, statement, answer, original, library, doc_name)
        if got:
            accepted.append(got)
            existing_ids.add(problem_id)
    return accepted


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--topics", default="")
    args = parser.parse_args()
    wanted = {int(part) for part in args.topics.split(",") if part.strip()} if args.topics else None

    answers = load_answers()
    catalog = json.loads((DATA / "problems.json").read_text(encoding="utf-8"))
    manifest = json.loads((DATA / "solution_manifest.json").read_text(encoding="utf-8"))
    sources = {item["id"]: item["source"] for item in manifest if isinstance(item, dict) and item.get("id")}

    parsed_by_topic: dict[int, dict[int, str]] = {}
    for topic, doc_txt, _column, _zip_name, _prefix, _data in SPECS:
        parsed_by_topic[topic] = docx_tasks(doc_txt)
    parsed_by_topic[13] = docx_tasks("ege10.doc")

    for item in catalog:
        if str(item.get("topic", "")).startswith("ЕГЭ"):
            fix_kept(item, parsed_by_topic)

    removed = [item["id"] for item in catalog if is_drill(item)]
    kept = [item for item in catalog if not is_drill(item)]
    for problem_id in removed:
        sources.pop(problem_id, None)

    library = index_files(
        ["9data.zip", "9solve.zip", "17data.zip", "17solve.zip", "24data.zip", "24solve.zip", "26data.zip", "26solve.zip"]
    )
    existing_ids = {item["id"] for item in kept}
    added: dict[int, list[str]] = {}
    new_items: list[dict] = []

    for topic, doc_txt, column, zip_name, prefix, _data in SPECS:
        if wanted and topic not in wanted:
            continue
        already = sum(1 for item in kept if item.get("topic") == f"ЕГЭ {topic}" and qualifying_kept(item))
        need = max(0, TARGET - already)
        batch = collect_topic(topic, doc_txt, column, zip_name, prefix, answers, library, existing_ids, need)
        added[topic] = [item["id"] for item, _source in batch]
        for raw, source in batch:
            new_items.append(raw)
            sources[raw["id"]] = source
        print(f"topic {topic}: kept {already}, added {len(batch)}, need was {need}")

    if not wanted or 13 in wanted:
        already = sum(1 for item in kept if item.get("topic") == "ЕГЭ 13" and qualifying_kept(item))
        need = max(0, TARGET - already)
        hosts = host_tasks(parsed_by_topic[13], answers["10"], existing_ids)
        hosts = hosts[:need]
        added[13] = [item["id"] for item, _source in hosts]
        for raw, source in hosts:
            new_items.append(raw)
            sources[raw["id"]] = source
            existing_ids.add(raw["id"])
        print(f"topic 13: kept {already}, added {len(hosts)} host-number tasks, need was {need}")

    print("removed", len(removed))
    if not args.write:
        print("dry-run, not writing")
        return

    # Place new tasks after the last task of the same topic, otherwise at the end of EGE topics.
    merged: list[dict] = []
    pending: dict[str, list[dict]] = {}
    for raw in new_items:
        pending.setdefault(raw["topic"], []).append(raw)
    seen_topic: set[str] = set()
    for item in kept:
        topic = str(item.get("topic", ""))
        merged.append(item)
        seen_topic.add(topic)
        # Insert after the last kept item of this topic: handled in a second pass.
    by_topic_new = pending
    final: list[dict] = []
    inserted: set[str] = set()
    for index, item in enumerate(merged):
        final.append(item)
        topic = str(item.get("topic", ""))
        last = index + 1 == len(merged) or str(merged[index + 1].get("topic", "")) != topic
        if last and topic in by_topic_new and topic not in inserted:
            final.extend(by_topic_new[topic])
            inserted.add(topic)
    for topic, rows in by_topic_new.items():
        if topic not in inserted:
            final.extend(rows)

    (DATA / "problems.json").write_text(json.dumps(final, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest_rows = [{"id": key, "source": sources[key]} for key in sources if any(item["id"] == key for item in final)]
    # Keep manifest aligned with catalog order.
    order = {item["id"]: index for index, item in enumerate(final)}
    manifest_rows.sort(key=lambda row: order.get(row["id"], 10**9))
    (DATA / "solution_manifest.json").write_text(
        json.dumps(manifest_rows, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    report = {
        "removed": removed,
        "added": {str(topic): ids for topic, ids in added.items()},
    }
    Path("/tmp/poly/report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote", len(final), "problems")


if __name__ == "__main__":
    main()
