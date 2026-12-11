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
    retry: str = ""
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
    # Statement, examples and formats. Tokens the student already sees there
    # are not secrets, even if a hidden test repeats them.
    public_corpus: str = ""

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
                    "retry",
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
            # Both the hidden answer and the hidden input are secrets, at any
            # length.  A short word such as Abba is the hidden input, not a
            # free teaching example.  Words that never occur in the hidden
            # test are not secrets and must stay intact.
            found.extend(self._secret_pieces(item.expected))
            found.extend(self._secret_pieces(item.stdin))
            found.extend(self._output_quotes(item.got))
            found.extend(self._error_quotes(item.error, item.expected, item.stdin))
        if self.public_corpus:
            public_tokens.update(self._public_tokens(self.public_corpus))
            for line in self.public_corpus.splitlines():
                raw = line.strip()
                if raw:
                    public_blobs.add(raw)
                    public_blobs.add(" ".join(raw.split()))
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
            # Any token the student already sees on an open test is not a
            # secret.  A hidden test that repeats 1000 or YES must not punch
            # that token out of the explanation of the open example.
            if bare in public_tokens:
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
        """Full hidden input or answer, plus tokens that can stand alone.

        One- and two-digit pieces are returned too, but ``_scrub`` only
        removes those when the field is exactly that number or the text
        quotes it as data.  A formula such as range(1, n) stays readable.
        """
        del from_error
        raw = (text or "").strip()
        if not raw:
            return []
        pieces = [f"`{raw}`", raw]
        compact = " ".join(raw.split())
        if compact != raw and len(compact) >= 2:
            pieces.append(compact)
        # A multi-line file is one secret.  Its separate lines are not, so a
        # teaching phrase «2 3» is not eaten by a hidden file that merely
        # starts with those two numbers.
        single_line = "\n" not in raw and "\r" not in raw
        if not single_line:
            return pieces
        for token in re.split(r"[\s,;]+", raw):
            bare = token.strip("`'\"()[]{}.,;:")
            if not bare or bare.casefold() in cls._SCRUB_SKIP:
                continue
            digits = bare.lstrip("-")
            if digits.isdigit():
                if len(digits) >= 1:
                    pieces.append(bare)
            elif "." in bare and any(ch.isdigit() for ch in bare) and len(bare) >= 3:
                pieces.append(bare)
            elif len(bare) >= 2:
                pieces.append(bare)
        return pieces

    @classmethod
    def _output_quotes(cls, text: str) -> list[str]:
        """What the program printed on a hidden test.

        The table already hides it.  A hint may still quote it in backticks.
        """
        raw = (text or "").strip()
        if not raw:
            return []
        return [f"`{raw}`", raw]

    @classmethod
    def _error_quotes(cls, error: str, expected: str, stdin: str) -> list[str]:
        """Quoted traceback text only when it is the hidden input or answer.

        Python quotes 'int' and 'str' in almost every message.  Those are not
        the hidden test.  A quote counts when it is the whole hidden input or
        the whole hidden answer.
        """
        raw = (error or "").strip()
        if not raw:
            return []
        whole = {(expected or "").strip(), (stdin or "").strip()}
        whole.discard("")
        pieces: list[str] = []
        for match in re.finditer(r"'([^']{1,120})'|\"([^\"]{1,120})\"", raw):
            value = match.group(1) or match.group(2) or ""
            if not value or value.casefold() in cls._SCRUB_SKIP:
                continue
            if value in whole:
                pieces.append(value)
                pieces.append(f"`{value}`")
        return pieces

    @staticmethod
    def _soft_secret(bare: str) -> bool:
        """One- and two-digit values are too common to delete from every sentence.

        They are still removed when the whole field is that number, when the
        hint quotes them, or when the sentence presents them as the expected
        or printed value.  Longer hidden data, including a 4-letter input, is
        not soft.
        """
        digits = bare.lstrip("-")
        if digits.isdigit() and len(digits) <= 2:
            return True
        # One letter sits inside range(n) and ordinary words.  Quote it when
        # the sentence presents it as the hidden input, do not delete every n.
        return len(bare) == 1

    @staticmethod
    def _scrub(text: str, secrets: list[str]) -> str:
        out = text or ""
        for secret in secrets:
            if not secret:
                continue
            quoted = secret.startswith("`") and secret.endswith("`") and len(secret) >= 3
            bare = secret[1:-1] if quoted else secret
            # Never replace a fragment inside a word: «набор» used to become
            # «нскрытый ответор».  Short ordinary values are replaced only as
            # a whole field or as an explicit backtick quote.
            if GradeResult._soft_secret(bare):
                if quoted:
                    out = out.replace(secret, "скрытый ответ")
                elif out.strip() == bare:
                    out = "скрытый ответ"
                else:
                    out = out.replace(f"«{bare}»", "«скрытый ответ»")
                    out = out.replace(f'"{bare}"', '"скрытый ответ"')
                    out = out.replace(f"'{bare}'", "'скрытый ответ'")
                    out = re.sub(
                        rf"((?:нужно|ожидалось|получилось|ждали)\s+)`?{re.escape(bare)}`?(?![\w])",
                        r"\1скрытый ответ",
                        out,
                        flags=re.IGNORECASE,
                    )
                continue
            if quoted:
                out = out.replace(secret, "скрытый ответ")
                continue
            out = re.sub(rf"(?<![\w]){re.escape(secret)}(?![\w])", "скрытый ответ", out)
        return out
