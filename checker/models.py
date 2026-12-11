from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Literal


Verdict = Literal["OK", "WA", "RE", "TLE", "SE"]
Status = Literal["ok", "syntax", "fail"]


@dataclass
class Example:
    stdin: str
    stdout: str


@dataclass
class TestCase:
    stdin: str
    stdout: str
    hidden: bool = False
    file: str | None = None


@dataclass
class Problem:
    id: str
    title: str
    level: str
    statement: str
    input_format: str
    output_format: str
    examples: list[Example]
    tests: list[TestCase]
    topic: str = "общее"
    tags: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    provenance: str = ""
    author_created: bool = False
    mistake_hints: list[dict[str, str]] = field(default_factory=list)
    fast_path: str = ""
    archive_ref: str = ""

    def public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "level": self.level,
            "topic": self.topic,
            "statement": self.statement,
            "input_format": self.input_format,
            "output_format": self.output_format,
            "tags": self.tags,
            "provenance": self.provenance,
            "author_created": self.author_created,
            "mistake_hints": self.mistake_hints,
            "fast_path": self.fast_path,
            "archive_ref": self.archive_ref,
            "examples": [asdict(item) for item in self.examples],
            "files": [{"name": item.rsplit("/", 1)[-1]} for item in self.files],
        }

    def files_for(self, case: TestCase) -> list[str]:
        if case.file:
            return [case.file]
        return list(self.files)


@dataclass
class SyntaxIssue:
    line: int | None
    column: int | None
    message: str
    explanation: str
    snippet: str


@dataclass
class Hint:
    kind: Literal["syntax", "format", "logic", "runtime", "style"]
    title: str
    detail: str
    line: int | None = None
    advice: str = ""  # a concrete next step, when the checker knows one


@dataclass
class Explanation:
    headline: str
    what: str
    why: str
    how: str
    intent: str = ""
    thought: str = ""
    question: str = ""
    self_check: str = ""
    next_step: str = ""
    mentor: str = ""
    mentor_reason: str = ""
    mentor_path: str = ""
    line: int | None = None
    kind: str = "logic"


@dataclass
class TraceStep:
    line: int
    locals: dict[str, str]


@dataclass
class TestResult:
    index: int
    hidden: bool
    verdict: Verdict
    stdin: str
    expected: str
    got: str
    error: str = ""
    error_type: str = ""
    error_line: int | None = None


@dataclass
class GradeResult:
    status: Status
    message: str
    passed: int
    total: int
    syntax: SyntaxIssue | None = None
    tests: list[TestResult] = field(default_factory=list)
    hints: list[Hint] = field(default_factory=list)
    trace: list[TraceStep] = field(default_factory=list)
    first_fail_index: int | None = None
    explanation: Explanation | None = None
    tries: int = 1

    def to_dict(self, *, reveal_hidden: bool = False) -> dict[str, Any]:
        tests = []
        for item in self.tests:
            payload = asdict(item)
            if item.hidden and not reveal_hidden:
                payload["stdin"] = ""
                payload["expected"] = ""
                payload["got"] = ""
                payload["error"] = "" if item.verdict == "OK" else "скрытый тест не пройден"
                payload["error_type"] = ""
                payload["error_line"] = None
            tests.append(payload)
        hints = [asdict(item) for item in self.hints]
        explain = asdict(self.explanation) if self.explanation else None
        if not reveal_hidden:
            secrets = self._hidden_secrets()
            for hint in hints:
                hint["title"] = self._scrub(hint.get("title", ""), secrets)
                hint["detail"] = self._scrub(hint.get("detail", ""), secrets)
            if explain:
                for key in (
                    "headline",
                    "what",
                    "why",
                    "how",
                    "intent",
                    "thought",
                    "question",
                    "self_check",
                    "next_step",
                    "mentor",
                    "mentor_reason",
                ):
                    explain[key] = self._scrub(explain.get(key, "") or "", secrets)
        return {
            "status": self.status,
            "message": self.message,
            "passed": self.passed,
            "total": self.total,
            "syntax": asdict(self.syntax) if self.syntax else None,
            "tests": tests,
            "hints": hints,
            "explanation": explain,
            "trace": [asdict(item) for item in self.trace] if not self._first_fail_is_hidden() or reveal_hidden else [],
            "first_fail_index": self.first_fail_index,
            "tries": self.tries,
        }

    def _first_fail_is_hidden(self) -> bool:
        if self.first_fail_index is None:
            return False
        for item in self.tests:
            if item.index == self.first_fail_index:
                return item.hidden
        return False

    def _hidden_secrets(self) -> list[str]:
        found: list[str] = []
        public_tokens: set[str] = set()
        public_blobs: set[str] = set()
        for item in self.tests:
            if not item.hidden:
                for field in (item.expected, item.got, item.stdin, item.error):
                    public_tokens.update(self._public_tokens(field))
                    raw = (field or "").strip()
                    if raw:
                        public_blobs.add(raw)
                        public_blobs.add(" ".join(raw.split()))
                continue
            for field in (item.expected, item.got, item.stdin, item.error):
                found.extend(self._secret_pieces(field))
        uniq: list[str] = []
        seen: set[str] = set()
        for secret in sorted(found, key=len, reverse=True):
            if secret not in seen:
                seen.add(secret)
                uniq.append(secret)
        safe: list[str] = []
        for secret in uniq:
            bare = secret[1:-1] if secret.startswith("`") and secret.endswith("`") else secret
            collapsed = " ".join(bare.split())
            # The same sample can also sit in a hidden test. Its text is not a
            # secret: the student already sees it on the open test.
            if bare in public_blobs or collapsed in public_blobs:
                continue
            # A short value such as 0, 3, YES or ODD is not useful as a secret
            # when the same token is already present in a visible test.  Do
            # not let it corrupt the public counterexample or its explanation.
            if len(bare) <= 3 and bare in public_tokens:
                continue
            safe.append(secret)
        return safe

    @staticmethod
    def _public_tokens(text: str) -> set[str]:
        raw = (text or "").strip()
        if not raw:
            return set()
        return {
            token.strip("`'\"()[]{}.,;:")
            for token in re.split(r"\s+", raw)
            if token.strip("`'\"()[]{}.,;:")
        }

    @staticmethod
    def _secret_pieces(text: str) -> list[str]:
        raw = (text or "").strip()
        if not raw:
            return []
        pieces: list[str] = []
        if raw:
            pieces.append(f"`{raw}`")
            pieces.append(raw)
        compact = " ".join(raw.split())
        if compact != raw and len(compact) >= 2:
            pieces.append(compact)
        for token in re.split(r"[\s,;]+", raw):
            bare = token.lstrip("-")
            if len(token) >= 4 or "." in token:
                pieces.append(token)
            # Do not scrub one- to three-digit fragments globally.  Those
            # values routinely occur in public examples and replacing every
            # matching digit destroys useful feedback without protecting a
            # meaningful secret.  The complete hidden answer/string above is
            # still always redacted.
            elif bare.isdigit() and len(bare) >= 4:
                pieces.append(token)
        return pieces

    @staticmethod
    def _scrub(text: str, secrets: list[str]) -> str:
        out = text or ""
        for secret in secrets:
            if not secret:
                continue
            # Long answers can be replaced wherever they occur.  Very short
            # values (especially 0/1/2/3) are common in public examples, so
            # replace them only as a complete field or as an explicitly
            # quoted/backticked value.  Otherwise a public counterexample
            # such as `1 3 6 7 12` would be mangled merely because a hidden
            # test also contains the number 3.
            bare = secret[1:-1] if secret.startswith("`") and secret.endswith("`") else secret
            if len(bare) < 4 and bare.lstrip("-").isdigit():
                if secret.startswith("`") and secret.endswith("`"):
                    out = out.replace(secret, "скрытый ответ")
                elif out.strip() == bare:
                    out = "скрытый ответ"
                continue
            out = out.replace(secret, "скрытый ответ")
        return out
