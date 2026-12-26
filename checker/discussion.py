"""Private, local prompts for a teacher to discuss a submission with its author.

Only inspect saved programs. Never run them, infer a probability of authorship,
or feed these observations into grading, student feedback or the mentor.
"""
from __future__ import annotations

import io
import re
import threading
import tokenize
from collections import OrderedDict, deque
from dataclasses import dataclass

from checker.control import review_rows
from checker.problems import canonical_id
from checker.solutions import solution_source


_MODEL = r"(?:chat\s?gpt|чат[ -]?gpt|чат[ -]?гпт|gpt-?\d*|claude|gemini|deepseek|copilot)"
_CREDIT = re.compile(
    rf"(?:(?:этот |это |эта )?(?:код|решение|программа)\s+)?(?:сгенерирован[оа]?|написан[оа]?|создан[оа]?|"
    rf"generated|written|created|решение от|код от|использовал[аи]?)\s+(?:(?:by|с помощью)\s+)?"
    rf"(?:{_MODEL}|нейросетью|нейросети|ИИ|AI)\b"
    rf"|(?:as an ai language model|как языковая модель|AI[- ]generated code)\b", re.I,
)
_SPEAKER = re.compile(rf"{_MODEL}\s*(?:[:：]|$)", re.I)
_REPLY = re.compile(
    r"(?:(?:конечно|хорошо|без проблем)[,!. ]+)?вот (?:тебе |вам )?(?:готов\w+ |исправленн\w+ |"
    r"пример |прост\w+ )?(?:решени\w+|код|программ\w+)\b"
    r"|(?:sure[,!. ]+)?here(?: is|['’]s) (?:a |the |your )?(?:python |corrected )?(?:code|solution)\b"
    r"|если хочешь,? (?:я )?могу\b", re.I,
)
_FENCE = re.compile(r"`{3}(?:py(?:thon)?3?)?\s*$", re.I)
_TYPED = re.compile(r"def \w+\s*\(.*(?:\)\s*->|\w\s*:\s*\w)")
_GUARD = re.compile(r"""if\s+__name__\s*==\s*['"]__main__['"]""")
_STEP = re.compile(r"(?:шаг |step )?\d+[.):]\s+", re.I)
_COST = re.compile(r"(?:временн\w+ )?сложность|(?:time |space )?complexity", re.I)
_TEXT_TOKENS = (tokenize.STRING, getattr(tokenize, "FSTRING_MIDDLE", -1))


@dataclass(frozen=True)
class Program:
    lines: frozenset[int]
    habits: frozenset[str]
    reason: str = ""
    line: int = 0


def _program(code: object) -> Program | None:
    if not isinstance(code, str) or len(code) > 80_000 or not code.strip():
        return None
    lines = code.split("\n")
    # Ignore examples in strings, including multi-line strings that look like
    # a conversation. Keep actual comments even on a syntax-error submission.
    comments = {}
    strings = set()
    try:
        for token in tokenize.generate_tokens(io.StringIO(code).readline):
            number = token.start[0]
            if token.type == tokenize.COMMENT:
                comments[number] = token.string.lstrip("# *").strip()
            elif token.type in _TEXT_TOKENS:
                strings.update(range(number + 1, token.end[0] + 1))
    except UnicodeError:
        return None
    except (tokenize.TokenError, SyntaxError):
        pass

    credit = reply = fence = steps = long_comments = 0
    cost = False
    habits = set()
    body = set()
    for number, line in enumerate(lines, 1):
        if number in strings:
            continue
        stripped = line.strip()
        comment = comments.get(number, "")
        text = comment or (stripped if not stripped.startswith("#") else "")
        if _CREDIT.match(text) or _SPEAKER.match(comment):
            credit = credit or number
        if _REPLY.match(text):
            reply = reply or number
        if _FENCE.fullmatch(text):
            fence = fence or number
            continue
        if comment:
            long_comments += len(comment) >= 24
            steps += bool(_STEP.match(comment))
            cost |= bool(_COST.match(comment) and re.search(r"[OО]\s*\(", comment))
        if not stripped or stripped.startswith("#"):
            continue
        if _TYPED.match(stripped):
            habits.add("аннотации типов")
        if _GUARD.match(stripped):
            habits.add("проверка __name__")
        if stripped.startswith(("def solve(", "def main(")):
            habits.add("функция solve или main")
        if len(body) <= 100:
            body.add(hash("".join(stripped.split())))
    if not body:
        return None
    if long_comments >= 3:
        habits.add("подробные комментарии")
    if cost:
        habits.add("оценка сложности")
    reason, at = "", 0
    if credit:
        reason, at = "В программе есть подпись модели или упоминание генерации ответа.", credit
    elif reply and (fence or re.match(r"(?:конечно|sure|если хочешь)\b", comments.get(reply) or lines[reply - 1].strip(), re.I)):
        reason, at = "Вместе с программой сохранилось обращение к собеседнику, похожее на ответ из чата.", reply
    elif steps >= 3 and cost and len(habits) >= 4 and len(body) >= 7:
        reason = "В коде совмещены пошаговый разбор, оценка сложности и шаблон оформления программы."
    return Program(frozenset(body), frozenset(habits), reason, at)


def _question(code: str) -> str:
    if re.search(r"(?m)^[ \t]*(?:if|elif)[ \t]+(?![ \t]|__name__)", code):
        return "Какой пример попадёт в эту ветку условия? Что изменится на границе?"
    if re.search(r"(?m)^[ \t]*(?:for|while)\s+", code):
        return "Покажи на маленьком примере, как меняются переменные за первые два прохода цикла."
    if re.search(r"(?m)^[ \t]*def ", code):
        return "Покажи на своём примере, что делает функция и как программа получает результат."
    return "Покажи на своём примере, как из входных данных получается ответ."


class DiscussionIndex:
    """Incrementally scan the append-only journal outside its write lock.

    Store only observations and short-lived fingerprints, never raw programs.
    A new index is used after a restore/import, which can backfill old rows.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._through = 0
        self._notes = {}
        self._previous = OrderedDict()
        self._history = {}

    def notes(self, through, read_batch):
        with self._lock:
            while self._through < through:
                rows = read_batch(self._through, through)
                if not rows:
                    break
                for row in rows:
                    self._observe(row)
                    self._through = row["id"]
            return self._notes.copy()

    def _observe(self, row):
        sid = row["student_id"]
        pid = canonical_id(row["problem_id"])
        code = row["code"]
        stamp = row["ts"]
        if pid == "control":
            notes = []
            for index, task in enumerate(review_rows(code)):
                source = task.get("code")
                program = _program(source)
                if program:
                    note = self._note(program, source, sid, pid, stamp)
                    if note:
                        notes.append(dict(note, row=index))
            if notes:
                self._notes[row["id"]] = notes
            return
        program = _program(code)
        reference = solution_source(pid)
        if not program or (reference and code.strip() == reference.strip()):
            self._previous.pop((sid, pid), None)
            return
        note = self._note(program, code, sid, pid, stamp)
        if note:
            self._notes[row["id"]] = [note]
        if not sid:
            return
        if row["status"] == "ok":
            self._previous.pop((sid, pid), None)
            if len(program.lines) >= 5 and not note:
                history = self._history.setdefault(sid, deque(maxlen=6))
                history.append((pid, stamp, program.habits))
        else:
            self._previous[sid, pid] = (stamp, row["id"], program)
            self._previous.move_to_end((sid, pid))
            if len(self._previous) > 512:
                self._previous.popitem(last=False)

    def _note(self, program, code, sid, pid, stamp):
        if program.reason:
            return dict(label="Фрагмент ответа" if program.line else "Оформление разбора",
                        reason=program.reason, line=program.line, question=_question(code))
        # No flag from speed, a correct answer or a single stylistic choice.
        if not sid or len(program.lines) < 7 or len(code) < 160 or len(program.habits) < 2:
            return None
        previous = self._previous.get((sid, pid))
        if previous:
            before, attempt_id, old = previous
            new = program.habits - old.habits
            common = len(old.lines & program.lines)
            if (0 < stamp - before <= 90 and 3 <= len(old.lines) <= 100 and len(program.lines) <= 100
                    and len(new) >= 2 and new.intersection({"аннотации типов", "подробные комментарии", "оценка сложности"})
                    and common * 4 <= min(len(old.lines), len(program.lines))):
                return dict(
                    label="Быстрая замена кода",
                    reason=f"Между отправками прошло {max(1, round(stamp - before))} с. "
                           f"Совпало строк без учёта пробелов и повторов — {common} из {len(old.lines)}. "
                           f"Одновременно появились {', '.join(sorted(new))}.",
                    previous_id=attempt_id, question=_question(code),
                )
        # Compare with this account only, on several other distinct tasks.
        history = {task: habits for task, ts, habits in self._history.get(sid, ()) if task != pid and ts < stamp}
        if len(history) >= 4:
            new = program.habits.difference(*history.values())
            if len(new) >= 3 and new.intersection({"подробные комментарии", "оценка сложности"}):
                return dict(
                    label="Смена стиля",
                    reason=f"В этой программе вместе появились {', '.join(sorted(new))}. "
                           f"В недавних решениях других задач ({len(history)}) эти приёмы не встречались.",
                    question=_question(code),
                )
        return None
