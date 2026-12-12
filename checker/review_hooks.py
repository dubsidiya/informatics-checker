"""Optional ans mentor review.

``checker/ans_review.py`` lives only on the server and is not part of this
repository. When that module is installed, its review function is called
after the automatic explanation and the in-repo mentor. If the module is
missing, or the review does not finish within the budget, the explanation
already on the result is what the student sees.

Do not delete this hook and do not replace ``checker/ans_review.py`` on the
server. The server file should keep its own review function; this module only
calls it and stops waiting.
"""

from __future__ import annotations

import importlib
import importlib.util
import sys
import threading

from checker.models import GradeResult, Problem
from checker.observability import bump

# Long enough for a mentor note to arrive, short enough that a silent ans
# does not hold the check for minutes. Grading time is separate.
REVIEW_BUDGET_SECONDS = 30.0

_ENTRY_NAMES = (
    "add_ans_review",
    "attach_ans_review",
    "apply_ans_review",
    "ans_review",
    "review_with_ans",
)


def ans_review_installed() -> bool:
    if "checker.ans_review" in sys.modules:
        return True
    try:
        return importlib.util.find_spec("checker.ans_review") is not None
    except (ImportError, ValueError):
        return False


def _looks_like_entry(name: str) -> bool:
    if name.startswith("_"):
        return False
    low = name.lower()
    if "ans" not in low:
        return False
    return any(part in low for part in ("review", "attach", "mentor"))


def load_ans_entry():
    """Return the server review callable, or None when it is not installed."""
    if not ans_review_installed():
        return None
    try:
        module = importlib.import_module("checker.ans_review")
    except Exception:
        bump("ans_fail")
        return None
    for name in _ENTRY_NAMES:
        fn = getattr(module, name, None)
        if callable(fn):
            return fn
    found = [getattr(module, name) for name in dir(module) if _looks_like_entry(name)]
    found = [fn for fn in found if callable(fn)]
    if len(found) == 1:
        return found[0]
    return None


def apply_ans_review(
    problem: Problem,
    result: GradeResult,
    source: str,
    *,
    timeout: float,
) -> bool:
    """Run the server ans review.

    True means the review finished and its text is on ``result``.
    False means there is no review, it failed, or it did not finish in time.
    A late review must not be required for the student to see the automatic
    explanation: the caller keeps the explanation from before this call.
    """
    if result.status == "ok" or result.explanation is None or timeout <= 0:
        return False
    if not ans_review_installed():
        return False
    done = threading.Event()
    box = {"ok": False}

    def work() -> None:
        try:
            fn = load_ans_entry()
            if fn is None:
                return
            fn(problem, result, source)
            box["ok"] = True
            bump("ans_ok")
        except Exception:
            bump("ans_fail")
        finally:
            done.set()

    thread = threading.Thread(target=work, name="ans-review", daemon=True)
    thread.start()
    if not done.wait(timeout):
        bump("ans_timeout")
        return False
    return box["ok"]
