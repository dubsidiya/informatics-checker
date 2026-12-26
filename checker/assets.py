"""Public, session-independent assets. Never store a user's response here."""
from __future__ import annotations

import gzip
import hashlib
import json
from functools import lru_cache
from pathlib import Path

from checker.problems import distinct_problems, list_summaries
from checker.topics import list_topic_cards


def accepts_gzip(header: str) -> bool:
    for item in header.lower().split(","):
        name, _, params = item.partition(";")
        if name.strip() != "gzip":
            continue
        if not params:
            return True
        key, _, quality = params.partition("=")
        try:
            return key.strip() == "q" and 0 < float(quality) <= 1
        except ValueError:
            return False
    return False


@lru_cache(maxsize=6)
def catalog_bytes(name: str, compressed: bool) -> bytes:
    # The catalog itself is immutable for the lifetime of the Python process.
    if name == "search":
        payload = {
            p.id: " ".join([p.statement, *(Path(f).name for f in p.files)])
            for p in distinct_problems()
        }
    elif name == "topics":
        payload = list_topic_cards()
    else:
        payload = list_summaries()
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    return gzip.compress(body, compresslevel=5, mtime=0) if compressed else body


@lru_cache(maxsize=128)
def static_bytes(path: Path, mtime_ns: int, size: int, compressed: bool) -> tuple[bytes, str]:
    # Metadata in the key also invalidates assets while editing a local checkout.
    body = path.read_bytes()
    if compressed:
        body = gzip.compress(body, compresslevel=5, mtime=0)
    return body, '"' + hashlib.sha256(body).hexdigest() + '"'
