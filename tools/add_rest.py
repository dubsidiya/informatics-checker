#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Add the remaining distinct EGE 18, 19–21 and 27 tasks."""

from __future__ import annotations

import json
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import tools.add_distinct_collection as add
import tools.add_ege18 as ege18
import tools.import_ege_bank as imp

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
KP = ROOT / "ege2027kp"


def salvage_27(catalog, manifest, ids) -> int:
    tasks = imp.docx_tasks("ege27.doc")
    answers = imp.load_answers()["27"]
    library = imp.index_files(["27data.zip"])
    archive = zipfile.ZipFile(KP / "27data.zip")
    names = set(archive.namelist())
    bank = [add.filesub(item["statement"]).lower() for item in catalog if item["id"].startswith("ege27-")]
    seen = set()
    added = 0
    try:
        for number, statement in sorted(tasks.items()):
            if added >= 22:
                break
            if "см. условие" in statement.lower() or len(statement) < 160:
                continue
            problem_id = f"ege27-{number}"
            if problem_id in ids:
                continue
            key = add.filesub(statement).lower()
            if key in seen or key in bank:
                continue
            answer = add.answer_cell(answers, number)
            if not answer:
                continue
            pieces = sorted(name for name in names if name.startswith(f"{number}/") and name.endswith(".py"))
            sources = []
            for src_name in pieces:
                source = archive.read(src_name).decode("utf-8", "replace").lstrip("\ufeff")
                sources.append(re.sub(r"print\(\s*['\"][^'\"]*['\"]\s*,", "print(", source))
            attempts = sources + (["\n".join(sources)] if len(sources) > 1 else [])
            chosen = None
            for cleaned in attempts:
                if chosen:
                    break
                opened = list(dict.fromkeys(imp.opened_names(cleaned)))
                if not opened or not add.small_enough(library, opened):
                    continue
                if any(name not in library for name in opened):
                    continue
                got = imp.accept_candidate(27, number, statement, answer, cleaned, library, "ege27.doc")
                if got:
                    chosen = got
            if not chosen:
                continue
            raw, program = chosen
            raw["id"] = problem_id
            raw["level"] = "сложно"
            raw["topic"] = "ЕГЭ 27"
            raw["statement"] = statement
            add.remember(raw, program, catalog, manifest, ids)
            seen.add(key)
            bank.append(key)
            added += 1
            print("salvaged", problem_id, flush=True)
    finally:
        archive.close()
    return added


def main() -> None:
    catalog = json.loads((DATA / "problems.json").read_text(encoding="utf-8"))
    manifest = json.loads((DATA / "solution_manifest.json").read_text(encoding="utf-8"))
    ids = {item["id"] for item in catalog}
    real_run = imp.run_python

    def longer(source, files, timeout):
        return real_run(source, files, max(timeout, 12))

    imp.run_python = longer
    print("salvage", salvage_27(catalog, manifest, ids), flush=True)
    imp.run_python = real_run
    (DATA / "problems.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (DATA / "solution_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    ege18.main()


if __name__ == "__main__":
    main()
