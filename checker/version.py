# -*- coding: utf-8 -*-
"""App version and deploy time for the site footer and health endpoints.

Production copies files onto the server without a `.git` directory, so the
release step can write `deploy_info.json` or set `APP_VERSION` /
`APP_DEPLOYED_AT`. When those are missing, the short git SHA is used if
`.git` is present; otherwise a code-defined fallback version is shown and
the deploy time falls back to `app.py` modification time in Moscow time.
"""
from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
FALLBACK_VERSION = "dev"
MOSCOW = ZoneInfo("Europe/Moscow")
MSK_FORMAT = "%d.%m.%Y %H:%M МСК"
DEPLOY_INFO_NAME = "deploy_info.json"


def format_msk(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(MOSCOW).strftime(MSK_FORMAT)


def parse_deployed_at(raw: str) -> datetime | None:
    text = (raw or "").strip()
    if not text:
        return None
    iso = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        moment = datetime.fromisoformat(iso)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment
    except ValueError:
        pass
    for fmt, tz in (
        ("%d.%m.%Y %H:%M МСК", MOSCOW),
        ("%d.%m.%Y %H:%M", MOSCOW),
        ("%Y-%m-%d %H:%M:%S", timezone.utc),
        ("%Y-%m-%d %H:%M", timezone.utc),
    ):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=tz)
        except ValueError:
            continue
    return None


def _clean(value: object) -> str:
    return str(value or "").strip()


def load_deploy_info(root: Path) -> dict:
    path = root / DEPLOY_INFO_NAME
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


@lru_cache(maxsize=8)
def git_short_sha(root_str: str) -> str:
    root = Path(root_str)
    git_dir = root / ".git"
    if not git_dir.exists():
        return ""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    sha = (result.stdout or "").strip()
    if result.returncode != 0 or not sha:
        return ""
    return sha


def _app_mtime(root: Path) -> datetime:
    candidates = [root / "app.py"]
    checker = root / "checker"
    if checker.is_dir():
        candidates.extend(sorted(checker.glob("*.py")))
    latest = 0.0
    found = False
    for path in candidates:
        try:
            stamp = path.stat().st_mtime
        except OSError:
            continue
        found = True
        if stamp > latest:
            latest = stamp
    if not found:
        latest = datetime.now(tz=timezone.utc).timestamp()
    return datetime.fromtimestamp(latest, tz=timezone.utc)


def _iso(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(MOSCOW).isoformat(timespec="seconds")


def version_info(root: Path | None = None, environ: dict | None = None) -> dict:
    base = Path(root) if root is not None else ROOT
    env = os.environ if environ is None else environ
    info = load_deploy_info(base)
    git_sha = git_short_sha(str(base.resolve()))

    version = (
        _clean(env.get("APP_VERSION"))
        or _clean(info.get("version"))
        or git_sha
        or FALLBACK_VERSION
    )
    commit = _clean(env.get("APP_COMMIT")) or _clean(info.get("commit")) or git_sha

    deployed_raw = _clean(env.get("APP_DEPLOYED_AT")) or _clean(info.get("deployed_at"))
    parsed = parse_deployed_at(deployed_raw) if deployed_raw else None
    if parsed is None and not deployed_raw:
        parsed = _app_mtime(base)
        deployed_at = _iso(parsed)
        deployed_at_msk = format_msk(parsed)
    elif parsed is None:
        deployed_at = deployed_raw
        deployed_at_msk = deployed_raw
    else:
        deployed_at = _iso(parsed)
        deployed_at_msk = format_msk(parsed)

    return {
        "version": version,
        "commit": commit,
        "deployed_at": deployed_at,
        "deployed_at_msk": deployed_at_msk,
    }


def version_line(info: dict | None = None) -> str:
    payload = info if info is not None else version_info()
    return f"Версия {payload['version']} · выложена {payload['deployed_at_msk']}"


def write_deploy_info(
    root: Path,
    *,
    version: str,
    commit: str = "",
    deployed_at: str | None = None,
) -> Path:
    stamp = deployed_at or datetime.now(tz=timezone.utc).isoformat(timespec="seconds")
    payload = {
        "version": _clean(version) or FALLBACK_VERSION,
        "commit": _clean(commit),
        "deployed_at": stamp,
    }
    path = Path(root) / DEPLOY_INFO_NAME
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path
