from __future__ import annotations

import json
from dataclasses import astuple
from functools import lru_cache
from pathlib import Path

from checker.models import Example, Problem, TestCase

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "problems.json"


def _load_problem(raw: dict) -> Problem:
    return Problem(
        id=raw["id"],
        title=raw["title"],
        level=raw["level"],
        topic=raw.get("topic", "общее"),
        statement=raw["statement"],
        input_format=raw["input_format"],
        output_format=raw["output_format"],
        tags=list(raw.get("tags", [])),
        examples=[Example(**item) for item in raw.get("examples", [])],
        tests=[TestCase(**item) for item in raw.get("tests", [])],
        files=list(raw.get("files", [])),
        provenance=str(raw.get("provenance", "")),
        author_created=bool(raw.get("author_created", False)),
        mistake_hints=[
            {str(key): str(value) for key, value in item.items()}
            for item in raw.get("mistake_hints", [])
            if isinstance(item, dict)
        ],
        fast_path=str(raw.get("fast_path", "")),
        archive_ref=str(raw.get("archive_ref", "")),
    )


@lru_cache(maxsize=1)
def all_problems() -> list[Problem]:
    payload = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    return [_load_problem(item) for item in payload]


@lru_cache(maxsize=1)
def _catalog_index() -> tuple[dict[str, Problem], dict[str, tuple[str, ...]]]:
    """Group identical assignments, retaining every original ID for old journals and links."""
    by_id = {}
    groups = {}
    for problem in all_problems():
        by_id[problem.id] = problem
        key = (
            problem.topic, problem.statement, problem.input_format, problem.output_format,
            tuple(problem.files), tuple(map(astuple, problem.tests)),
        )
        groups.setdefault(key, []).append(problem.id)
    families = {}
    for ids in groups.values():
        members = tuple(ids)
        for problem_id in ids:
            families[problem_id] = members
    return by_id, families


def equivalent_ids(problem_id: str) -> tuple[str, ...]:
    return _catalog_index()[1].get(problem_id, (problem_id,))


def canonical_id(problem_id: str) -> str:
    return equivalent_ids(problem_id)[0]


@lru_cache(maxsize=1)
def distinct_problems() -> tuple[Problem, ...]:
    return tuple(p for p in all_problems() if p.id == canonical_id(p.id))


def list_summaries() -> list[dict]:
    return [
        {
            "id": problem.id,
            "title": problem.title,
            "level": problem.level,
            "topic": problem.topic,
            "author_created": problem.author_created,
            "aliases": list(equivalent_ids(problem.id)[1:]),
        }
        for problem in distinct_problems()
    ]


def list_topics() -> list[str]:
    seen: list[str] = []
    for problem in all_problems():
        if problem.topic not in seen:
            seen.append(problem.topic)
    return seen


def get_problem(problem_id: str) -> Problem:
    if not isinstance(problem_id, str):
        raise KeyError(problem_id)
    return _catalog_index()[0][problem_id]
