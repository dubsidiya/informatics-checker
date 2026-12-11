"""Build a mentor fine-tune set from real failing programs.

Each example is one edit of a reference solution that the checker rejects.
The label is the short look/instead pair that puts that line back, in the
same JSON shape the mentor already has to produce. Held-out problem ids
never enter the training file.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

os.environ["CHECKER_ENV"] = "test"
os.environ["CHECKER_RUNNER"] = "local"
os.environ.setdefault("CHECKER_RUNNER_PARALLEL", "2")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from checker.grade import grade_solution  # noqa: E402
from checker.mentor import (  # noqa: E402
    _accepted,
    _unknown_names,
    build_messages,
    parse_mentor,
)
from checker.problems import all_problems, get_problem  # noqa: E402
from checker.solutions import solution_source  # noqa: E402

OUT = Path("/Users/vladkharin/Desktop/lashin/mentor-finetune/data")

WHY = {
    "cmp": "Сравнение в этой строке отбирает не те значения. В ответ попадают не те числа, которые просит условие.",
    "bool": "Связка условий в этой строке другая. Вместе проверки означают не то, что написано в задаче, и ответ уезжает.",
    "extreme": "Здесь взято другое из двух: максимум вместо минимума или наоборот. В ответ попадает не та величина.",
    "quant": "Квантор в этой строке не тот. Проверка требует другое сочетание случаев, поэтому ответ другой.",
    "ret": "Функция возвращает из этой точки не тот признак. Дальше счёт идёт не в ту сторону и ответ не сходится.",
    "split": "Строка режется не тем разделителем. Поля съезжают, и числа читаются не так, как заданы.",
    "mul": "Множитель в этой строке не тот. Величина растёт не так, как сказано в условии, и ответ получается другой.",
    "add": "Слагаемое в этой строке не то. Шаг или граница уезжают от условия, поэтому программа считает другой случай.",
    "num": "В этой строке стоит не то число. Граница, порог или команда расходятся с условием, и ответ другой.",
    "range": "В этой строке пропала прибавка единицы к границе. Диапазон из-за этого короче, и часть значений пропадает.",
    "call": "В формуле не хватает вызова из условия. Считается только часть вариантов, поэтому ответ не сходится.",
    "stdin": "Здесь данные читаются через input(), хотя в задаче они лежат в файле. Программа смотрит не туда.",
    "fname": "Имя файла в этой строке не то. Открывается не тот набор данных, и ответ считается по другому файлу.",
    "dead": "Этот код не решает условие: в нём нет разбора задачи, только готовая печать. Такой путь одной правкой не довести.",
}

# (name, why key, pattern, replacement). One match per problem, chosen later.
PATTERNS: list[tuple[str, str, re.Pattern[str], str]] = [
    ("cmp-eq-le", "cmp", re.compile(r"(?<![<>!=])==(?!=)"), "<="),
    ("cmp-le-eq", "cmp", re.compile(r"<="), "=="),
    ("cmp-lt-le", "cmp", re.compile(r"(?<![<>!=])<(?!=)"), "<="),
    ("cmp-gt-ge", "cmp", re.compile(r"(?<![<>!=])>(?!=)"), ">="),
    ("cmp-ne-eq", "cmp", re.compile(r"!="), "=="),
    ("cmp-ge-gt", "cmp", re.compile(r">="), ">"),
    ("bool-and-or", "bool", re.compile(r"\band\b"), "or"),
    ("bool-or-and", "bool", re.compile(r"\bor\b"), "and"),
    ("max-min", "extreme", re.compile(r"\bmax\b"), "min"),
    ("min-max", "extreme", re.compile(r"\bmin\b"), "max"),
    ("any-all", "quant", re.compile(r"\bany\b"), "all"),
    ("all-any", "quant", re.compile(r"\ball\b"), "any"),
    ("ret-0-1", "ret", re.compile(r"\breturn 0\b"), "return 1"),
    ("ret-1-0", "ret", re.compile(r"\breturn 1\b"), "return 0"),
    ("split-semi-comma", "split", re.compile(r"split\(';'\)"), "split(',')"),
    ("split-comma-semi", "split", re.compile(r"split\(','\)"), "split(';')"),
    ("mul-2-3", "mul", re.compile(r"(?<![\w.])\*\s*2\b"), "* 3"),
    ("mul-3-2", "mul", re.compile(r"(?<![\w.])\*\s*3\b"), "* 2"),
    ("add-1-2", "add", re.compile(r"(?<![\w.])\+\s*1\b"), "+ 2"),
    ("add-2-1", "add", re.compile(r"(?<![\w.])\+\s*2\b"), "+ 1"),
    ("step-add-sub", "add", re.compile(r"(?<![\w.])\+\s*1\b"), "- 1"),
]

CALL_TERM = re.compile(
    r"\s*\+\s*[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*\((?:[^()\n]|\([^()\n]*\))*\)"
)
OPEN_CALL = re.compile(
    r"open\((?:'[^'\n]*'|\"[^\"\n]*\")\)(?:\.read\(\))?(?:\.strip\(\))?"
)
FILENAME = re.compile(r"(?<=open\()('([^'\n]+)'|\"([^\"\n]+)\")")
NUMBER = re.compile(r"(?<![A-Za-z0-9_])(\d{1,8})(?![A-Za-z0-9_])")
PLUS_ONE = re.compile(r"(?<![\w.])\+\s*1\b")


def holdout(problem_id: str) -> bool:
    digest = hashlib.sha1(problem_id.encode()).hexdigest()
    return int(digest[:2], 16) % 20 < 3


def string_spans(line: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    index = 0
    limit = len(line)
    while index < limit:
        if line.startswith('"""', index) or line.startswith("'''", index):
            quote = line[index : index + 3]
            close = line.find(quote, index + 3)
            if close < 0:
                spans.append((index, limit))
                break
            spans.append((index, close + 3))
            index = close + 3
            continue
        if line[index] in "'\"":
            quote = line[index]
            cursor = index + 1
            while cursor < limit:
                if line[cursor] == "\\":
                    cursor += 2
                    continue
                if line[cursor] == quote:
                    cursor += 1
                    break
                cursor += 1
            spans.append((index, cursor))
            index = cursor
            continue
        index += 1
    return spans


def hidden(line: str, start: int, end: int) -> bool:
    spans = string_spans(line)
    if any(start < stop and end > begin for begin, stop in spans):
        return True
    comment = None
    for index, char in enumerate(line):
        if char == "#" and not any(begin <= index < stop for begin, stop in spans):
            comment = index
            break
    return comment is not None and start >= comment


def fragments(prefix: str, old: str, new: str, suffix: str) -> tuple[str, str] | None:
    """Shortest unique window whose replacement puts the old text back."""
    mutated = prefix + new + suffix
    left = len(prefix)
    right = len(prefix) + len(new)
    while True:
        context_left = prefix[left:]
        context_right = suffix[: right - len(prefix) - len(new)]
        look = context_left + new + context_right
        instead = context_left + old + context_right
        if (
            look
            and instead
            and look == " ".join(look.split())
            and instead == " ".join(instead.split())
            and "\n" not in look
            and mutated.count(look) == 1
            and len(look) <= 120
            and len(instead) <= 120
            and re.sub(r"\s+", "", look) != re.sub(r"\s+", "", instead)
        ):
            return look, instead
        if left == 0 and right == len(mutated):
            return None
        if left > 0:
            left -= 1
            continue
        if right < len(mutated):
            right += 1
            continue
        return None


def grows_banned(look: str, instead: str) -> bool:
    for word in ("for ", "while ", "def ", "lambda ", "import "):
        if word in instead.lower() and word not in look.lower():
            return True
    return False


def set_line(source: str, index: int, new_line: str) -> str:
    trailing = source.endswith("\n")
    lines = source.splitlines()
    lines[index] = new_line
    text = "\n".join(lines)
    return text + "\n" if trailing else text


def candidate(name: str, why_key: str, source: str, line_index: int, line: str, start: int, end: int, new: str) -> dict | None:
    old = line[start:end]
    if old == new:
        return None
    found = fragments(line[:start], old, new, line[end:])
    if found is None:
        return None
    look, instead = found
    if grows_banned(look, instead):
        return None
    mutated_line = line[:start] + new + line[end:]
    if mutated_line.replace(look, instead, 1) != line:
        return None
    mutated = set_line(source, line_index, mutated_line)
    if _unknown_names(instead, mutated):
        return None
    try:
        compile(mutated, "<m>", "exec")
    except SyntaxError:
        return None
    if not accepted(mutated, line_index + 1, look, instead, WHY[why_key]):
        return None
    return {
        "name": name,
        "why_key": why_key,
        "source": mutated,
        "line": line_index + 1,
        "look": look,
        "instead": instead,
        "original_line": line,
    }


def accepted(source: str, line: int, look: str, instead: str, why: str) -> bool:
    text = why + "\n" + json.dumps(
        {"path": "fixable", "line": line, "look": look, "instead": instead, "why": why},
        ensure_ascii=False,
    )
    got = _accepted(parse_mentor(text), source)
    return got == ("fixable", line, look, instead)


def iter_edits(source: str, rng: random.Random) -> list[dict]:
    lines = source.splitlines()
    edits: list[dict] = []
    seen: set[str] = set()

    def add(edit: dict | None) -> None:
        if edit is None or edit["source"] in seen:
            return
        seen.add(edit["source"])
        edits.append(edit)

    for name, why_key, pattern, replacement in PATTERNS:
        hits = []
        for line_index, line in enumerate(lines):
            for match in pattern.finditer(line):
                if hidden(line, match.start(), match.end()):
                    continue
                hits.append((line_index, line, match.start(), match.end()))
        if not hits:
            continue
        line_index, line, start, end = hits[rng.randrange(len(hits))]
        add(candidate(name, why_key, source, line_index, line, start, end, replacement))

    number_hits = []
    for line_index, line in enumerate(lines):
        for match in NUMBER.finditer(line):
            if hidden(line, match.start(), match.end()):
                continue
            number_hits.append((line_index, line, match.start(), match.end(), match.group(1)))
    if number_hits:
        line_index, line, start, end, raw = number_hits[rng.randrange(len(number_hits))]
        add(candidate("num", "num", source, line_index, line, start, end, str(int(raw) + 1)))

    range_hits = []
    for line_index, line in enumerate(lines):
        if "range" not in line:
            continue
        for match in PLUS_ONE.finditer(line):
            if hidden(line, match.start(), match.end()):
                continue
            range_hits.append((line_index, line, match.start(), match.end()))
    if range_hits:
        line_index, line, start, end = range_hits[rng.randrange(len(range_hits))]
        add(candidate("range-end", "range", source, line_index, line, start, end, ""))

    for line_index, line in enumerate(lines):
        match = CALL_TERM.search(line)
        if match is None or hidden(line, match.start(), match.end()):
            continue
        add(candidate("drop-call", "call", source, line_index, line, match.start(), match.end(), ""))
        break

    for line_index, line in enumerate(lines):
        match = OPEN_CALL.search(line)
        if match is None or hidden(line, match.start(), match.end()):
            continue
        add(candidate("read-stdin", "stdin", source, line_index, line, match.start(), match.end(), "input()"))
        break

    for line_index, line in enumerate(lines):
        match = FILENAME.search(line)
        if match is None or hidden(line, match.start(), match.end()):
            continue
        quote = match.group(1)
        if quote.strip("'\"") == "x.txt":
            continue
        replacement = "'x.txt'" if quote.startswith("'") else '"x.txt"'
        add(candidate("file-name", "fname", source, line_index, line, match.start(1), match.end(1), replacement))
        break

    rng.shuffle(edits)
    return edits


def render(why: str, line: int, look: str, instead: str, path: str = "fixable") -> str:
    payload = {"path": path, "line": line, "look": look, "instead": instead, "why": why}
    return why + "\n" + json.dumps(payload, ensure_ascii=False)


def record_from(problem, edit: dict) -> dict | None:
    result = grade_solution(problem, edit["source"], deadline=time.monotonic() + 12)
    if result.status != "fail":
        return None
    why = WHY[edit["why_key"]]
    messages = build_messages(problem, result, edit["source"])
    messages.append(
        {
            "role": "assistant",
            "content": render(why, edit["line"], edit["look"], edit["instead"]),
        }
    )
    return {
        "messages": messages,
        "problem_id": problem.id,
        "mutation": edit["name"],
        "path": "fixable",
        "line": edit["line"],
        "look": edit["look"],
        "instead": edit["instead"],
        "original_line": edit["original_line"],
        "source": edit["source"],
        "split": "holdout" if holdout(problem.id) else "train",
        "chars": sum(len(item["content"]) for item in messages),
    }


def dead_record(problem) -> dict | None:
    source = "print(42)\n"
    result = grade_solution(problem, source, deadline=time.monotonic() + 8)
    if result.status != "fail":
        source = "print('нет')\n"
        result = grade_solution(problem, source, deadline=time.monotonic() + 8)
        if result.status != "fail":
            return None
        look, line = "print('нет')", 1
    else:
        look, line = "print(42)", 1
    why = WHY["dead"]
    text = render(why, line, look, "", path="dead_end")
    got = _accepted(parse_mentor(text), source)
    if got != ("dead_end", line, look, ""):
        return None
    messages = build_messages(problem, result, source)
    messages.append({"role": "assistant", "content": text})
    return {
        "messages": messages,
        "problem_id": problem.id,
        "mutation": "dead-end",
        "path": "dead_end",
        "line": line,
        "look": look,
        "instead": "",
        "original_line": "",
        "source": source,
        "split": "holdout" if holdout(problem.id) else "train",
        "chars": sum(len(item["content"]) for item in messages),
    }


def process_problem(problem_id: str, per: int, with_dead: bool) -> list[dict]:
    problem = get_problem(problem_id)
    source = solution_source(problem_id)
    if not source or not source.strip():
        return []
    source = source.replace("\r\n", "\n")
    try:
        reference = grade_solution(problem, source, deadline=time.monotonic() + 20)
    except Exception:
        return []
    if reference.status != "ok":
        return []
    rng = random.Random(problem_id)
    kept: list[dict] = []
    used: set[str] = set()
    graded = 0
    for edit in iter_edits(source, rng):
        if len(kept) >= per or graded >= 8:
            break
        if edit["name"] in used:
            continue
        used.add(edit["name"])
        graded += 1
        try:
            item = record_from(problem, edit)
        except Exception:
            continue
        if item is not None:
            kept.append(item)
    if with_dead and kept and int(hashlib.sha1(problem_id.encode()).hexdigest()[:2], 16) % 8 == 0:
        try:
            dead = dead_record(problem)
        except Exception:
            dead = None
        if dead is not None:
            kept.append(dead)
    return kept


def self_check() -> None:
    source = "def f(x, y):\n    return f(x + 1, y) + f(x * 2, y)\nprint(f(1, 16))\n"
    line = source.splitlines()[1]
    match = CALL_TERM.search(line)
    assert match is not None
    edit = candidate("drop-call", "call", source, 1, line, match.start(), match.end(), "")
    assert edit is not None, "drop-call did not yield a reversible hint"
    assert edit["source"].splitlines()[1].replace(edit["look"], edit["instead"], 1) == line
    compare = source.splitlines()[2]
    sample = "flag = x == 1 and y == 2"
    found = None
    for match in re.finditer(r"(?<![<>!=])==(?!=)", sample):
        found = match
    assert found is not None
    edit = candidate("cmp-eq-le", "cmp", sample + "\n", 0, sample, found.start(), found.end(), "<=")
    assert edit is not None
    assert edit["look"] == "<=" and edit["instead"] == "=="
    print("self-check ok")


def write_splits(records: list[dict], out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    train = [item for item in records if item["split"] == "train"]
    hold = [item for item in records if item["split"] == "holdout"]
    valid = hold[:80] or train[:40]

    def dump(path: Path, rows: list[dict], messages_only: bool) -> None:
        with path.open("w", encoding="utf-8") as handle:
            for row in rows:
                payload = {"messages": row["messages"]} if messages_only else row
                handle.write(json.dumps(payload, ensure_ascii=False) + "\n")

    dump(out / "train.jsonl", train, messages_only=True)
    dump(out / "valid.jsonl", valid, messages_only=True)
    dump(out / "eval.jsonl", hold, messages_only=False)
    dump(out / "train_meta.jsonl", train, messages_only=False)
    counts: dict[str, int] = {}
    for row in records:
        counts[row["mutation"]] = counts.get(row["mutation"], 0) + 1
    chars = sorted(row["chars"] for row in records) or [0]
    summary = {
        "total": len(records),
        "train": len(train),
        "holdout": len(hold),
        "mutations": dict(sorted(counts.items())),
        "chars_p50": chars[len(chars) // 2],
        "chars_p90": chars[min(len(chars) - 1, int(len(chars) * 0.9))],
        "chars_max": chars[-1],
    }
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--per", type=int, default=2)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args()
    if args.self_check:
        self_check()
        return

    problems = all_problems()
    if args.limit:
        problems = problems[: args.limit]
    ids = [problem.id for problem in problems]
    started = time.monotonic()
    records: list[dict] = []
    done = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(process_problem, problem_id, args.per, True) for problem_id in ids]
        for future in as_completed(futures):
            done += 1
            try:
                records.extend(future.result())
            except Exception as exc:
                print(f"skip {exc}", flush=True)
            if done % 25 == 0 or done == len(ids):
                elapsed = time.monotonic() - started
                print(
                    f"{done}/{len(ids)} задач, примеров {len(records)}, {elapsed:.0f} с",
                    flush=True,
                )
    write_splits(records, args.out)


if __name__ == "__main__":
    main()
