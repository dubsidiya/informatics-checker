"""Native lesson assistant: hint ladder, idea steps, and anti-spoiler replies.

The checker still owns the verdict. This module only explains the current
problem, the student's code and the latest check. A reference solution may
be shown to the language model under strict rules and is never returned to
the browser.
"""
from __future__ import annotations

import re
from typing import Any

from checker.ans_review import read_review
from checker.coach import add_coach_turn
from checker.ege_hints import diagnose_ege
from checker.facts import extract_facts
from checker.llm import complete as llm_complete
from checker.models import GradeResult, Hint, Problem, TestResult
from checker.solutions import solution_source
from checker.store import failed_attempt_count, latest_attempt
from checker.syntax import explain_syntax, russian_traceback
from checker.topics import topic_brief

HINT_TITLES = {
    1: "Направление",
    2: "Приём",
    3: "План",
    4: "Разбор на примере",
}
ANTI_SPOILER = "Подсказываю по шагам, готовый ответ не выдаю"
MAX_QUESTION = 1200
MAX_CODE = 80_000
MAX_SELECTION = 4000
MAX_REPLY = 2400
_FENCE = re.compile(r"```(?:python)?\n?(.*?)```", re.DOTALL | re.IGNORECASE)
_SOLUTION_ASK = re.compile(
    r"(готов(ый|ое)\s+(ответ|решени)|напиши\s+(код|решени|программ)|"
    r"полное\s+решени|скинь\s+код|дай\s+ответ|весь\s+код)",
    re.IGNORECASE,
)


def hint_level_for(failed_attempts: int) -> int:
    failed = max(0, int(failed_attempts or 0))
    if failed <= 0:
        return 1
    if failed <= 2:
        return 2
    if failed <= 4:
        return 3
    return 4


def hint_title(level: int) -> str:
    return HINT_TITLES.get(int(level or 1), HINT_TITLES[1])


def build_idea_steps(problem: Problem) -> list[dict[str, str]]:
    """High-level approach steps. Never includes reference code or a final answer."""
    brief = topic_brief(problem.topic or "")
    steps: list[dict[str, str]] = [
        {
            "title": "Что просят",
            "text": _clip(
                f"Сначала своими словами: {problem.statement.strip()} "
                f"Напечатать нужно так: {problem.output_format or 'как в условии'}.",
                420,
            ),
        },
        {
            "title": "Откуда данные",
            "text": _clip(
                problem.input_format
                or "Посмотри, данные приходят из input() или из файла задачи.",
                280,
            ),
        },
    ]
    for index, item in enumerate(brief.get("steps") or [], 1):
        steps.append({"title": f"Шаг темы {index}", "text": _clip(str(item), 280)})
    watch = str(brief.get("watch") or "").strip()
    if watch:
        steps.append({"title": "На что смотреть", "text": _clip(watch, 280)})
    if problem.examples:
        sample = problem.examples[0]
        steps.append({
            "title": "Сверься с примером",
            "text": _clip(
                "Прогони идею на открытом примере из условия и сравни только формат "
                f"вывода. Вход примера начинается так: {_clip(sample.stdin, 80)}",
                280,
            ),
        })
    mistake = (problem.mistake_hints or [None])[0]
    if isinstance(mistake, dict) and mistake.get("title"):
        steps.append({
            "title": "Частая ловушка",
            "text": _clip(
                f"{mistake.get('title')}: {mistake.get('detail') or 'сверь этот шаг с условием.'}",
                280,
            ),
        })
    # Keep the ladder short and free of reference code.
    cleaned = []
    source = solution_source(problem.id) or ""
    for step in steps[:6]:
        text = _strip_solution_leak(step["text"], source)
        cleaned.append({"title": step["title"], "text": text})
    return cleaned


def tutor_status(session: dict, problem: Problem) -> dict[str, Any]:
    failed = failed_attempt_count(
        session["student"], problem.id, student_id=session["student_id"]
    )
    level = hint_level_for(failed)
    latest = latest_attempt(session["student"], problem.id, student_id=session["student_id"])
    review = _done_review(latest, session["student_id"])
    return {
        "ok": True,
        "problem_id": problem.id,
        "failed_attempts": failed,
        "hint_level": level,
        "hint_title": hint_title(level),
        "anti_spoiler": ANTI_SPOILER,
        "sees": _sees(problem, latest, review, code="", selection=""),
        "has_attempt": bool(latest),
        "last_status": (latest or {}).get("status") or "",
        "review_ready": bool(review),
    }


def ask_tutor(session: dict, problem: Problem, payload: dict) -> dict[str, Any]:
    question = _clip(str(payload.get("question") or "").strip(), MAX_QUESTION)
    code = str(payload.get("code") or "")
    if len(code) > MAX_CODE:
        raise ValueError("bad code")
    selection = _clip(str(payload.get("selection") or ""), MAX_SELECTION)
    action = str(payload.get("action") or "").strip()
    if not question and action:
        question = _action_question(action)
    if not question:
        question = "Помоги сделать следующий шаг по этой задаче."

    latest_preview = latest_attempt(session["student"], problem.id, student_id=session["student_id"])
    if not code.strip() and latest_preview:
        code = str(latest_preview.get("code") or "")

    failed = failed_attempt_count(
        session["student"], problem.id, student_id=session["student_id"]
    )
    level = hint_level_for(failed)
    latest = latest_attempt(session["student"], problem.id, student_id=session["student_id"])
    review = _done_review(latest, session["student_id"])
    context = _gather_context(problem, code, selection, latest, review, question, action)
    fallback = local_reply(problem, context, level)
    reply = fallback
    source = "local"
    if not _SOLUTION_ASK.search(question):
        llm_text = _ask_llm(problem, context, level)
        cleaned = sanitize_reply(llm_text or "", problem, context)
        if cleaned:
            reply = cleaned
            source = "llm"
    else:
        reply = (
            "Готовый ответ и полный код я не выдаю. "
            + fallback
        )
    reply = sanitize_reply(reply, problem, context) or fallback
    return {
        "ok": True,
        "reply": reply,
        "source": source,
        "hint_level": level,
        "hint_title": hint_title(level),
        "anti_spoiler": ANTI_SPOILER,
        "failed_attempts": failed,
        "sees": context["sees"],
        "sees_line": "Вижу: " + " · ".join(context["sees"]),
    }


def local_reply(problem: Problem, context: dict[str, Any], level: int) -> str:
    parts: list[str] = []
    question = context.get("question") or ""
    action = context.get("action") or ""
    selection = context.get("selection") or ""
    latest = context.get("latest") or {}
    review = context.get("review") or ""
    explanation = (latest.get("explanation") or {}) if latest else {}
    status = str(latest.get("status") or "")
    syntax = explain_syntax(context.get("code") or "")
    asked = question.lower()

    parts.append(_lead_for_question(problem, context, level))

    if action in {"explain_review", "ask_review", "review"} or "разбор" in asked:
        if review:
            parts.append(_simplify_review(review, level))
        else:
            parts.append("Разбор наставника ещё не готов. Пока опирайся на последнюю проверку.")

    if selection or action == "selection":
        parts.append(_comment_selection(selection or context.get("code") or "", context.get("code") or "", level))

    wants_error = action in {"explain_error", "ask_error", "why_fail", "hint", "next_step"} or any(
        token in asked for token in ("ошиб", "почему", "не проход", "не сумм", "не печат")
    )
    if syntax and (wants_error or not latest):
        line = f" в строке {syntax.line}" if syntax.line else ""
        parts.append(f"Python сейчас не читает программу{line}: {syntax.explanation}")
        if syntax.snippet:
            parts.append("Фрагмент с ошибкой:\n" + _limit_snippet(syntax.snippet))

    if latest and status == "syntax" and not syntax and wants_error:
        how = explanation.get("how") or latest.get("message") or ""
        parts.append(_clip(str(how or "Сначала исправь синтаксис, потом проверяй логику."), 400))

    if latest and status not in {"", "ok", "syntax"} and (wants_error or level >= 2):
        headline = explanation.get("headline") or latest.get("message") or "Проверка не прошла"
        parts.append(f"Последняя проверка: {headline}.")
        counter = _public_counterexample(context.get("result_view") or {})
        already = " ".join(parts)
        if counter and counter not in already:
            parts.append(counter)
        runtime = _runtime_note(context.get("result_view") or {}, latest)
        if runtime:
            parts.append(runtime)
        ege = _ege_note(problem, context.get("code") or "", context.get("result_view") or {})
        if ege:
            parts.append(ege)

    if action in {"start", "read"} or level == 1:
        parts.append(_direction(problem, level))
    if action in {"idea", "hint", "next_step"} or level >= 2:
        parts.append(_technique(problem, level))
    if (action in {"next_step", "why_fail", "ask_error"} or level >= 3) and latest:
        parts.append(_plan(problem, context, explanation))
    if level >= 4:
        parts.append(_tiny_example(problem, context))

    coach = _coach_note(problem, context, latest)
    if coach and level >= 2 and action not in {"start", "read"}:
        parts.append(coach)

    text = "\n\n".join(_unique(parts))
    text = text.strip() or _direction(problem, 1)
    if _SOLUTION_ASK.search(question):
        text = "Готовый ответ я не выдаю.\n\n" + text
    return _clip(text, MAX_REPLY)


def _lead_for_question(problem: Problem, context: dict[str, Any], level: int) -> str:
    question = (context.get("question") or "").strip()
    action = context.get("action") or ""
    latest = context.get("latest") or {}
    explanation = latest.get("explanation") or {}
    asked = question.lower()
    code = context.get("code") or ""

    if action == "read" or "услов" in asked:
        return (
            f"По условию задачи «{problem.title}»: {_clip(problem.statement, 220)} "
            f"Дано: {problem.input_format or 'смотри условие'}. "
            f"Нужно получить: {problem.output_format or 'смотри условие'}."
        )
    if action == "idea" or "иде" in asked:
        return "Идея без готового кода: сначала пойми, какую величину считает программа, и только потом выбирай команды."
    if action == "start" or "начать" in asked:
        return "Начни с требования задачи, а не с готовой строки кода."
    if action in {"explain_review", "ask_review"} or "разбор" in asked:
        return "Разберём наставника простыми словами, без новой готовой программы."
    if action == "selection" or "выдел" in asked:
        return "Смотрим только выделенный фрагмент и сверяем его с условием."
    if (
        action in {"why_fail", "ask_error", "explain_error"}
        or "почему" in asked
        or "не сумм" in asked
        or "не проход" in asked
    ):
        headline = explanation.get("headline") or latest.get("message") or ""
        what = explanation.get("what") or ""
        printed = ""
        if "print" in code and "input" not in code:
            printed = " Сейчас программа печатает готовое значение и не читает вход из условия."
        detail = f" {what}" if what else (f" {headline}." if headline else "")
        quoted = f"«{_clip(question, 140)}» " if question else ""
        return (
            f"По вопросу {quoted}результат не совпал с условием.{printed}{detail} "
            "Сверь, что именно программа печатает, с тем, что просит условие."
        ).strip()
    if action == "next_step" or "следующ" in asked:
        return "Следующий шаг — одна правка, после которой снова нажми «Проверить»."
    if question:
        return (
            f"По вопросу «{_clip(question, 140)}»: отвечу в пределах текущей глубины подсказки, "
            "без готового решения."
        )
    return _direction(problem, level)


def sanitize_reply(text: str, problem: Problem, context: dict[str, Any] | None = None) -> str:
    raw = (text or "").strip()
    if not raw:
        return ""
    source = solution_source(problem.id) or ""
    if source and (_compact(source) in _compact(raw) or source.strip() in raw):
        return ""
    cleaned = _strip_solution_leak(raw, source)
    cleaned = _limit_fenced_code(cleaned)
    hidden = _hidden_answers(context or {})
    for secret in hidden:
        if secret and secret in cleaned:
            cleaned = cleaned.replace(secret, "скрытый ответ")
    if source and _too_close_to_solution(cleaned, source):
        return ""
    if source and _too_close_to_solution(raw, source):
        return ""
    return _clip(cleaned, MAX_REPLY)


def _gather_context(
    problem: Problem,
    code: str,
    selection: str,
    latest: dict | None,
    review: str,
    question: str,
    action: str,
) -> dict[str, Any]:
    result_view = _result_view(latest)
    sees = _sees(problem, latest, review, code=code, selection=selection)
    return {
        "problem": problem,
        "code": code,
        "selection": selection,
        "latest": latest or {},
        "review": review,
        "question": question,
        "action": action,
        "result_view": result_view,
        "sees": sees,
        "statement": problem.statement,
        "input_format": problem.input_format,
        "output_format": problem.output_format,
    }


def _sees(
    problem: Problem,
    latest: dict | None,
    review: str,
    *,
    code: str,
    selection: str,
) -> list[str]:
    sees = ["задача"]
    if (code or "").strip() or (latest or {}).get("code"):
        sees.append("код")
    if selection.strip():
        sees.append("выделенные строки")
    if latest:
        sees.append("последняя проверка")
        status = str(latest.get("status") or "")
        if status == "syntax":
            sees.append("ошибка")
        elif status and status != "ok":
            sees.append("ошибка")
    if review:
        sees.append("разбор наставника")
    return sees


def _done_review(latest: dict | None, student_id: str) -> str:
    if not latest or not latest.get("id"):
        return ""
    info = read_review(int(latest["id"]), student_id)
    if info.get("state") == "done":
        return str(info.get("review") or "")
    return ""


def _result_view(latest: dict | None) -> dict[str, Any]:
    if not latest:
        return {}
    explanation = latest.get("explanation") or {}
    return {
        "status": latest.get("status"),
        "message": latest.get("message"),
        "passed": latest.get("passed"),
        "total": latest.get("total"),
        "explanation": explanation,
        # Stored attempts keep the explanation, not the live test table.
        "tests": [],
    }


def _action_question(action: str) -> str:
    return {
        "start": "С чего начать эту задачу?",
        "read": "Разбери условие: что дано и что нужно получить?",
        "idea": "Дай идею решения, без готового кода.",
        "explain_error": "Объясни ошибку в моей программе.",
        "selection": "Разбери выделенные строки.",
        "hint": "Дай следующую подсказку.",
        "why_fail": "Почему решение не проходит проверку?",
        "next_step": "Какой следующий шаг мне сделать?",
        "explain_review": "Поясни разбор наставника проще.",
        "ask_error": "Уточни эту ошибку.",
        "ask_review": "Поясни разбор наставника проще.",
    }.get(action, "")


def _direction(problem: Problem, level: int) -> str:
    brief = topic_brief(problem.topic or "")
    question = "Что именно должно появиться на экране после запуска программы?"
    return (
        f"Сначала зафиксируй требование задачи «{problem.title}». "
        f"{_clip(problem.statement, 280)} "
        f"Ввод: {problem.input_format or 'смотри условие'}. "
        f"Вывод: {problem.output_format or 'смотри условие'}. "
        f"{brief.get('what') or ''} {question}"
    ).strip()


def _technique(problem: Problem, level: int) -> str:
    brief = topic_brief(problem.topic or "")
    steps = brief.get("steps") or []
    pick = steps[0] if steps else "Собери данные, посчитай величину из условия и напечатай только ответ."
    extra = steps[1] if len(steps) > 1 and level >= 2 else ""
    text = f"Приём этой темы: {pick}"
    if extra:
        text += f" Затем: {extra}"
    return text


def _plan(problem: Problem, context: dict[str, Any], explanation: dict) -> str:
    line = explanation.get("line")
    where = f"Сейчас расхождение видно около строки {line}. " if line else ""
    how = explanation.get("how") or explanation.get("mentor") or ""
    how = _soften_how(str(how))
    return (
        f"{where}Короткий план: найди место, где программа делает не то, что просит условие, "
        f"исправь только этот шаг и снова нажми «Проверить». {how}"
    ).strip()


def _tiny_example(problem: Problem, context: dict[str, Any]) -> str:
    if problem.examples:
        sample = problem.examples[0]
        stdin = _clip(sample.stdin.replace("\n", " | "), 80)
        return (
            "Разбор на крошечном примере из условия: возьми открытый вход "
            f"`{stdin}` и вручную пройди один шаг алгоритма. "
            "Не подставляй скрытые тесты и не переписывай всю программу — "
            "проверь только этот один шаг, затем запусти проверку."
        )
    code = context.get("code") or ""
    snippet = _first_lines(code, 3)
    if snippet:
        return (
            "Возьми короткий фрагмент своей программы и проговори, что он делает "
            f"на одном простом входе:\n{_limit_snippet(snippet)}"
        )
    return "Возьми самый маленький допустимый вход из условия и пройди алгоритм вручную на один шаг."


def _comment_selection(selection: str, code: str, level: int) -> str:
    lines = [line for line in selection.splitlines() if line.strip()]
    shown = _limit_snippet("\n".join(lines[:3]))
    note = "В выделенном фрагменте проверь, совпадает ли каждая команда с условием."
    joined = " ".join(lines).lower()
    if "input" in joined and "int" not in joined:
        note = "Во фрагменте есть чтение ввода. Если дальше нужны числа, проверь, что строка превращается в int."
    elif "print" in joined:
        note = "Во фрагменте есть вывод. Печатай ровно то, что просит условие, без лишних слов."
    elif "for " in joined or "while " in joined:
        note = "Во фрагменте цикл. Проверь границы: какое первое и какое последнее значение он берёт."
    elif "if " in joined:
        note = "Во фрагменте условие. Подставь числа из примера и проговори проверку вслух."
    elif "open" in joined:
        note = "Во фрагменте работа с файлом. Имя должно совпадать с файлом задачи."
    if level <= 1:
        return f"{note}\n{shown}"
    return f"{note} Смотри именно эти строки:\n{shown}"


def _simplify_review(review: str, level: int) -> str:
    text = re.sub(r"\s+", " ", review).strip()
    sentences = re.split(r"(?<=[.!?])\s+", text)
    keep = sentences[: 2 if level <= 2 else 3]
    simple = " ".join(keep).strip() or text
    return "Проще говоря: " + _clip(simple, 500)


def _public_counterexample(result_view: dict) -> str:
    explanation = result_view.get("explanation") or {}
    what = str(explanation.get("what") or "")
    if "ожидал" in what.lower() or "ввод" in what.lower():
        return _clip(what, 360)
    return ""


def _runtime_note(result_view: dict, latest: dict) -> str:
    message = str(latest.get("message") or "")
    explanation = result_view.get("explanation") or {}
    blob = " ".join(
        str(explanation.get(key) or "") for key in ("headline", "what", "why", "how")
    )
    text = russian_traceback(message) or russian_traceback(blob)
    if text:
        return text
    if latest.get("status") == "fail" and "Error" in message:
        return russian_traceback(message) or "Программа остановилась с ошибкой выполнения. Сначала найди строку, на которой она упала."
    return ""


def _ege_note(problem: Problem, code: str, result_view: dict) -> str:
    if not code.strip():
        return ""
    try:
        facts = extract_facts(code)
        dummy = TestResult(
            index=0,
            verdict="WA",
            stdin="",
            expected="",
            got="",
            error="",
            hidden=False,
        )
        from checker.facts import extract_outcome

        outcome = extract_outcome([dummy])
        found = diagnose_ege(facts, problem, outcome) if outcome else []
    except Exception:
        return ""
    if not found:
        return ""
    found.sort(key=lambda item: item[0], reverse=True)
    hint = found[0][1]
    return _clip(f"{hint.title}. {hint.detail}", 360)


def _coach_note(problem: Problem, context: dict[str, Any], latest: dict) -> str:
    if not latest or latest.get("status") == "ok":
        return ""
    explanation = latest.get("explanation") or {}
    question = str(explanation.get("question") or "").strip()
    if question:
        return "Вопрос себе: " + question
    try:
        result = GradeResult(
            status=str(latest.get("status") or "fail"),
            passed=int(latest.get("passed") or 0),
            total=int(latest.get("total") or 0),
            message=str(latest.get("message") or ""),
            hints=[Hint(kind="logic", title=str(explanation.get("headline") or ""), detail="")],
            tests=[],
            syntax=None,
        )
        if latest.get("status") == "syntax":
            issue = explain_syntax(context.get("code") or latest.get("code") or "")
            if issue:
                result.syntax = issue
        from checker.explain import attach_explanation

        attach_explanation(problem, result, context.get("code") or "")
        add_coach_turn(problem, result, context.get("code") or "")
        if result.explanation and result.explanation.question:
            return "Вопрос себе: " + result.explanation.question
    except Exception:
        return ""
    return ""


def _ask_llm(problem: Problem, context: dict[str, Any], level: int) -> str | None:
    source = solution_source(problem.id) or ""
    latest = context.get("latest") or {}
    explanation = latest.get("explanation") or {}
    system = (
        "Ты помощник школьника на уроке информатики. Пиши по-русски, коротко, на «ты».\n"
        f"Текущий уровень подсказки: {level} ({hint_title(level)}).\n"
        "Правила глубины:\n"
        "1 — уточни требование задачи и задай направляющий вопрос.\n"
        "2 — назови ключевой приём темы, без готового кода.\n"
        "3 — укажи место расхождения и короткий план правки.\n"
        "4 — разбери крошечный открытый пример или фрагмент не длиннее 3 строк.\n"
        "Запрещено: полный код решения, скрытый ответ, эталон целиком, больше трёх строк кода.\n"
        "Эталон ниже дан только тебе. Ученику его не показывай и не пересказывай построчно.\n"
        f"{ANTI_SPOILER}."
    )
    user = {
        "question": context.get("question"),
        "statement": problem.statement,
        "input_format": problem.input_format,
        "output_format": problem.output_format,
        "examples": [
            {"input": ex.stdin, "output": ex.stdout} for ex in (problem.examples or [])[:3]
        ],
        "student_code": (context.get("code") or "")[:8000],
        "selection": context.get("selection") or "",
        "last_status": latest.get("status"),
        "last_message": latest.get("message"),
        "explanation": {
            key: explanation.get(key)
            for key in ("headline", "what", "why", "how", "question", "mentor")
            if explanation.get(key)
        },
        "mentor_review": context.get("review") or "",
        "reference_solution_for_teacher_only": source[:4000],
        "hint_level": level,
    }
    try:
        import json

        return llm_complete(
            [
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(user, ensure_ascii=False)},
            ]
        )
    except Exception:
        return None


def _strip_solution_leak(text: str, source: str) -> str:
    cleaned = text or ""
    if not source:
        return cleaned
    compact_source = _compact(source)
    if compact_source and compact_source in _compact(cleaned):
        cleaned = cleaned.replace(source, "[эталон скрыт]")
        cleaned = cleaned.replace(source.strip(), "[эталон скрыт]")
    for line in source.splitlines():
        piece = line.strip()
        if len(piece) >= 8 and piece in cleaned:
            cleaned = cleaned.replace(piece, "…")
    return cleaned


def _too_close_to_solution(text: str, source: str) -> bool:
    src_lines = [line.strip() for line in source.splitlines() if line.strip() and not line.strip().startswith("#")]
    if not src_lines:
        return False
    hits = sum(1 for line in src_lines if len(line) >= 8 and line in text)
    if len(src_lines) <= 3:
        return hits >= len(src_lines)
    return hits >= max(3, len(src_lines) // 2)


def _limit_fenced_code(text: str) -> str:
    def repl(match: re.Match[str]) -> str:
        body = match.group(1).strip("\n")
        return "```\n" + _limit_snippet(body) + "\n```"

    return _FENCE.sub(repl, text)


def _limit_snippet(text: str) -> str:
    lines = (text or "").splitlines()
    clipped = lines[:3]
    out = "\n".join(clipped)
    if len(lines) > 3:
        out += "\n…"
    return out


def _hidden_answers(context: dict[str, Any]) -> list[str]:
    secrets: list[str] = []
    latest = context.get("latest") or {}
    explanation = latest.get("explanation") or {}
    # Public examples are already on the page; do not treat them as secrets.
    for key in ("expected_hidden",):
        value = explanation.get(key)
        if isinstance(value, str) and value.strip():
            secrets.append(value.strip())
    return secrets


def _soften_how(text: str) -> str:
    cleaned = re.sub(r"Замени `[^`]+` на `[^`]+`", "Найди в этой строке неверный кусок и поправь только его", text)
    cleaned = re.sub(r"Напиши так:.*", "Собери этот шаг сам, без готовой строки.", cleaned)
    return _clip(cleaned, 280)


def _first_lines(code: str, count: int) -> str:
    lines = [line for line in (code or "").splitlines() if line.strip()]
    return "\n".join(lines[:count])


def _unique(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        text = (item or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        out.append(text)
    return out


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _clip(text: str, limit: int) -> str:
    value = (text or "").strip()
    if len(value) <= limit:
        return value
    return value[: max(0, limit - 1)].rstrip() + "…"
