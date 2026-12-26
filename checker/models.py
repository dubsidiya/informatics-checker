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


@dataclass(frozen=True)
class StudyGuide:
    """Reviewed steps. The rationale and cost belong to the unlocked solution only."""
    method: str
    start: str
    plan: str
    why: str
    cost: str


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
    archived: bool = False
    guide: StudyGuide | None = None

    @property
    def data_files(self) -> list[str]:
        images = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")
        return [path for path in self.files if not path.lower().endswith(images)]

    @property
    def pitfall(self) -> str:
        return self.mistake_hints[0]["detail"]

    @property
    def self_check(self) -> str:
        return self.mistake_hints[1]["detail"]

    def example_file(self, index: int) -> str | None:
        """A displayed sequence can be a small file instead of input()."""
        if type(index) is not int or not 0 <= index < len(self.examples):
            raise ValueError("Invalid example")
        # Never use a client-supplied index into tests. Open and hidden cases
        # may be interleaved, and some tasks have no examples at all.
        public = [case for case in self.tests if not case.hidden]
        if index < len(public) and public[index].stdout == self.examples[index].stdout:
            return public[index].file
        return None

    def public_dict(self, *, practice_assist: bool = True) -> dict[str, Any]:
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
            "practice_assist": practice_assist,
            "mistake_hints": self.mistake_hints if practice_assist else [],
            "fast_path": self.fast_path if practice_assist else "",
            "method": self.guide.method if self.guide and practice_assist else "",
            "archive_ref": self.archive_ref,
            "archived": self.archived,
            "examples": [
                {**asdict(item), **({"file_input": True} if self.example_file(i) else {})}
                for i, item in enumerate(self.examples)
            ],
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
    retry: str = ""
    mentor: str = ""
    mentor_reason: str = ""
    mentor_path: str = ""
    line: int | None = None
    kind: str = "logic"
    action: Literal["", "choose_file", "ip_help"] = ""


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
    public_file_labels: frozenset[str] = field(default_factory=frozenset, repr=False)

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
        if explain and not explain["action"]:
            del explain["action"]
        message = self.message
        if not reveal_hidden:
            secrets = self._hidden_secrets()
            message = self._scrub(message, secrets)
            for hint in hints:
                for key in ("title", "detail", "advice"):
                    hint[key] = self._scrub(hint.get(key, ""), secrets)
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
                    "retry",
                    "mentor",
                    "mentor_reason",
                ):
                    explain[key] = self._scrub(explain.get(key, "") or "", secrets)
        return {
            "status": self.status,
            "message": message,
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
            found.extend(self._secret_pieces(item.expected))
            found.extend(self._secret_pieces(item.got))
            if item.stdin not in self.public_file_labels:
                found.extend(self._secret_pieces(item.stdin))
            # Tracebacks are English boilerplate. Taking "with"/"base"/"range"
            # from them used to punch holes in Russian advice. Keep only the
            # quoted payload, which can echo the hidden input.
            error = item.error
            if self.explanation and self.explanation.action == "ip_help":
                # CPython quotes public API spellings as suggestions, e.g.
                # "Did you mean 'strict'?". Keep actual inputs and results secret.
                error = re.sub(r" Did you mean:? '(?:strict|netmask|prefixlen)'\?$", "", error or "")
            found.extend(self._secret_pieces(error, from_error=True))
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

    # Tokens that must never become secrets: they sit inside Python errors,
    # keywords, and Russian explanation words such as «набор» / «работаешь».
    _SCRUB_SKIP = frozenset({
        "range", "print", "input", "int", "str", "list", "dict", "set", "tuple",
        "len", "sum", "max", "min", "map", "open", "read", "split", "strip",
        "append", "with", "base", "from", "for", "while", "true", "false",
        "none", "and", "or", "not", "in", "is", "if", "else", "elif", "def",
        "return", "import", "class", "try", "except", "name", "object",
        "attribute", "invalid", "literal", "division", "zero", "index",
        "error", "value", "type", "key", "module", "hidden", "line", "file",
        "traceback", "most", "recent", "call", "last", "cannot", "convert",
        "sequence", "empty", "argument", "integer", "float", "string",
        "bytes", "utf", "ascii", "nameerror", "typeerror", "valueerror",
        "indexerror", "keyerror", "attributeerror", "syntaxerror",
        "набор", "ответ", "ошибка", "тест", "ввод", "вывод", "строка",
        "число", "список", "условие", "пример", "скрытый",
    })

    @classmethod
    def _secret_pieces(cls, text: str, *, from_error: bool = False) -> list[str]:
        raw = (text or "").strip()
        if not raw:
            return []
        pieces: list[str] = []
        if from_error:
            for match in re.finditer(r"'([^']{1,120})'|\"([^\"]{1,120})\"", raw):
                value = match.group(1) or match.group(2) or ""
                if value and value.casefold() not in cls._SCRUB_SKIP:
                    pieces.append(value)
                    pieces.append(f"`{value}`")
            return pieces
        pieces.append(f"`{raw}`")
        pieces.append(raw)
        compact = " ".join(raw.split())
        if compact != raw and len(compact) >= 2:
            pieces.append(compact)
        for token in re.split(r"[\s,;]+", raw):
            bare = token.strip("`'\"()[]{}.,;:")
            if not bare or bare.casefold() in cls._SCRUB_SKIP:
                continue
            if len(token) >= 4 or "." in token:
                pieces.append(token)
                if bare != token and len(bare) >= 4:
                    pieces.append(bare)
            # Do not scrub one- to three-digit fragments globally.  Those
            # values routinely occur in public examples and replacing every
            # matching digit destroys useful feedback without protecting a
            # meaningful secret.  The complete hidden answer/string above is
            # still always redacted.
            elif bare.lstrip("-").isdigit() and len(bare.lstrip("-")) >= 4:
                pieces.append(token)
        return pieces

    @staticmethod
    def _scrub(text: str, secrets: list[str]) -> str:
        out = text or ""
        for secret in secrets:
            if not secret:
                continue
            # Long answers can be replaced as whole tokens.  Very short
            # values (especially 0/1/2/3) are common in public examples, so
            # replace them only as a complete field or as an explicitly
            # quoted/backticked value.  Never replace a fragment inside a
            # word: «набор» used to become «нскрытый ответор».
            bare = secret[1:-1] if secret.startswith("`") and secret.endswith("`") else secret
            if len(bare) < 4 and bare.lstrip("-").isdigit():
                if secret.startswith("`") and secret.endswith("`"):
                    out = out.replace(secret, "скрытый ответ")
                elif out.strip() == bare:
                    out = "скрытый ответ"
                continue
            if secret.startswith("`") and secret.endswith("`"):
                out = out.replace(secret, "скрытый ответ")
                continue
            out = re.sub(rf"(?<![\w]){re.escape(secret)}(?![\w])", "скрытый ответ", out)
        return out
