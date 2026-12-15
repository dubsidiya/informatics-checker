"""Build short public file fragments that are not the hidden answer.

Run from the repository root. Writes data/open_examples.json. Each fragment is
the input the reference solution actually ran on, and the output is dropped
when it matches a hidden test.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from checker.problems import all_problems
from checker.sandbox import run_student

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = DATA / "open_examples.json"
NOTE = "Короткий фрагмент того же файла, не полный набор. Ответ полного файла скрыт."


def _norm(text: str) -> str:
    return " ".join((text or "").split())


def _fragment(path: Path) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = [line[:160] for line in text.splitlines() if line.strip()]
    if not lines:
        return ""
    head = lines[0].strip()
    if re.fullmatch(r"\d+", head) and len(lines) > 3:
        take = min(8, len(lines) - 1)
        return str(take) + "\n" + "\n".join(lines[1 : 1 + take]) + "\n"
    return "\n".join(lines[:8]) + "\n"


def _good(output: str, hidden: set[str]) -> bool:
    folded = _norm(output)
    if not folded or len(folded) > 180 or folded in hidden:
        return False
    if re.search(r"-?\d{8,}", folded):
        return False
    numbers = re.findall(r"-?\d+", folded)
    if numbers and all(number in {"0", "-0"} for number in numbers):
        return False
    return True


def main() -> None:
    solutions = {
        item["id"]: item["source"]
        for item in json.loads((DATA / "solution_manifest.json").read_text(encoding="utf-8"))
        if isinstance(item, dict) and item.get("id") and isinstance(item.get("source"), str)
    }
    pilot = DATA / "_open_fragments"
    shutil.rmtree(pilot, ignore_errors=True)
    built: dict[str, dict[str, str]] = {}
    try:
        for problem in all_problems():
            if not problem.files or not str(problem.topic).startswith("ЕГЭ"):
                continue
            source = solutions.get(problem.id)
            if not source:
                continue
            hidden = {_norm(case.stdout) for case in problem.tests if case.hidden and _norm(case.stdout)}
            rels: list[str] = []
            chunks: list[str] = []
            for rel in problem.files:
                src = DATA / rel
                if not src.is_file():
                    continue
                dest_rel = Path("_open_fragments") / rel
                dest = DATA / dest_rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                body = _fragment(src)
                if not body.strip():
                    continue
                dest.write_text(body, encoding="utf-8")
                rels.append(str(dest_rel))
                chunks.append(f"# {Path(rel).name}\n{body.rstrip()}")
            if not rels:
                continue
            result = run_student(source, "", timeout=1.5, files=rels)
            if result.returncode != 0 or result.timed_out or not _good(result.stdout, hidden):
                continue
            built[problem.id] = {
                "stdin": "\n".join(chunks).strip() + "\n",
                "stdout": result.stdout.strip(),
                "note": NOTE,
            }
    finally:
        shutil.rmtree(pilot, ignore_errors=True)
    OUT.write_text(json.dumps(built, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"open examples {len(built)}")


if __name__ == "__main__":
    main()
