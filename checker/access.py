"""Practice pages can be closed while a control is running.

The closed state is a file next to the database, so it survives a restart
and is not part of the application code. Missing file means practice is open.
"""
from __future__ import annotations

from checker.config import get_config


def practice_flag_path():
    return get_config().db_path.parent / "practice_closed"


def practice_open() -> bool:
    return not practice_flag_path().exists()


def set_practice_open(open_: bool) -> None:
    path = practice_flag_path()
    if open_:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("closed\n", encoding="utf-8")
