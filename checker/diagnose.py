from __future__ import annotations

import ast
import re

from checker.facts import (
    CodeFacts,
    Outcome,
    closed_range_bounds,
    example_outputs,
    extract_facts,
    extract_outcome,
    has_task_context,
    parse_div_filters,
)
from checker.ege_hints import diagnose_ege
from checker.ege8_model import analyze as ege8_analyze
from checker.ege8_model import compare as ege8_compare
from checker.ege8_model import parse_spec
from checker.flips import extra_findings
from checker.models import Hint, Problem, TestResult


_EGE8_GENERIC = frozenset({"Считался не тот набор объектов"})


def diagnose(source: str, problem: Problem, tests: list[TestResult]) -> list[Hint]:
    facts = extract_facts(source)
    outcome = extract_outcome(tests)
    if outcome is None:
        return []

    if problem.guide:
        # A failed run has no result to compare. The runtime diagnosis belongs
        # to build_hints, without guesses about the intended algorithm or output.
        if outcome.first.verdict != "WA":
            return []
        return _guided_hints(facts, problem, outcome, _common(facts, problem, outcome))
    findings = _common(facts, problem, outcome)
    if not has_task_context(problem):
        findings.append(
            hint(
                "Не хватает условия задачи",
                "Формулировки и темы нет, поэтому школьный шаблон ошибки не выбираю. "
                "Видно только, что вывод не совпал с ожидаемым — без утверждения, какая именно логика виновата.",
                weight=70,
            )
        )
        return _dedupe(_sorted(findings))[:3]

    handler = HANDLERS.get(problem.id)
    if handler:
        findings.extend(handler(facts, problem, outcome))
    elif "closed_range" in problem.tags:
        findings.extend(_ege_range(facts, problem, outcome))
    elif "ege17" in problem.tags:
        findings.extend(_ege_file(facts, problem, outcome))

    findings.extend(diagnose_ege(facts, problem, outcome))
    findings.extend(extra_findings(facts, problem, outcome))
    # ЕГЭ 8 tasks share one wide topic, and their generated mistake maps all
    # start with the same "считался не тот набор объектов" row. A program
    # that the statement model cannot fault should drop that generic line
    # instead of showing it as if it were the diagnosis.
    if "ege8" in problem.tags and not _ege8_findings(problem, facts, outcome, findings):
        findings = [(weight, item) for weight, item in findings if item.title not in _EGE8_GENERIC]
    findings.extend(_task_specific_findings(facts, problem, outcome, findings))

    if (
        outcome.first.hidden
        and outcome.first.verdict == "WA"
        and "two_int_out" in problem.tags
        and len((outcome.first.got or "").split()) == 1
    ):
        findings.append(
            hint(
                "В условии два числа",
                "В ответе должно быть два числа через пробел. Что печатать первым — количество или экстремум?",
                weight=99,
            )
        )

    if outcome.first.verdict == "WA" and not any(weight >= 80 for weight, _ in findings):
        if outcome.first.hidden:
            findings.append(
                hint(
                    "Скрытый тест не пройден",
                    "Примеры из условия могли пройти, а полный набор — нет. Сверь границы, знаки, что считается парой, и что именно просят вывести.",
                    weight=60,
                )
            )
        else:
            findings.append(
                hint(
                    "Вывод не совпал с эталоном",
                    f"Ожидалось `{_preview(outcome.expected)}`, получилось `{_preview(outcome.got)}`. "
                    "Пройди условие на этом вводе вручную — автоматический разбор не нашёл точечной причины.",
                    weight=60,
                )
            )
    return _dedupe(_sorted(findings))[:3]


def _guided_hints(
    facts: CodeFacts, problem: Problem, outcome: Outcome, findings: list[tuple[int, Hint]]
) -> list[Hint]:
    """Keep observable mistakes ahead of a suggestion specific to this question."""
    guide = problem.guide
    assert guide is not None
    tags = set(problem.tags)
    if not outcome.empty:
        layout = _print_layout(facts, problem)
        if layout:
            return [layout]
    # Hidden output is masked twice. The first mask keeps the field count,
    # while outcome.got intentionally reduces every nonempty answer to "x".
    fields = len((outcome.first.got or "").split())
    if "ege1" in tags and problem.output_format.startswith("Два номера") and fields > 1:
        findings.append(hint("Проверь разделитель между номерами",
                             "В выводе несколько отдельных значений. Проверь, не добавляет ли print пробел между номерами. "
                             "Запиши их подряд по возрастанию.", kind="format", weight=99))
    if "two_int_out" in tags and fields == 1:
        findings.append(hint("В условии два числа", problem.output_format, kind="format", weight=99))
    if "ege25" in tags and fields % 2:
        findings.append(hint("Проверь столбцы ответа", problem.output_format, kind="format", weight=99))
    if problem.data_files and not facts.has_open:
        findings.append(hint("Проверь чтение файла", guide.start, weight=93))
    elif not re.fullmatch(r"\s*print\(\s*[-+]?\d+\s*\)\s*", facts.source):
        # Only use topic detectors with evidence in the student's code.
        if "ege17" in tags:
            findings.extend(_ege_file(facts, problem, outcome))
        if "ege8" in tags:
            findings.extend(_ege8_findings(problem, facts, outcome, findings))
        if tags & {"ege2", "ege9", "ege10", "ege14", "ege16", "ege25"} or {"ege26", "sets"} <= tags:
            findings.extend(
                (weight, item) for weight, item in diagnose_ege(facts, problem, outcome)
                if weight >= 90 or item.kind == "format"
            )
    findings.append(hint(guide.method, problem.pitfall, weight=75))
    return _dedupe(_sorted(findings))[:3]


def _task_specific_findings(
    facts: CodeFacts,
    problem: Problem,
    outcome: Outcome,
    prior: list[tuple[int, Hint]] | None = None,
) -> list[tuple[int, Hint]]:
    """Attach one task-level misconception, not just a topic-level recipe.

    Generated practice tasks carry a small, human-readable mistake map.  The
    selector uses observable facts only; it never infers a student's intent
    from hidden answers and never exposes a hidden expected value.
    """
    if not problem.mistake_hints or outcome.empty:
        return []
    calibrated = _ege8_findings(problem, facts, outcome, prior)
    if calibrated:
        return calibrated
    precise = any(weight >= 90 for weight, _item in (prior or []))
    for raw in problem.mistake_hints:
        title = raw.get("title", "Типичная ошибка именно в этой задаче").strip()
        detail = raw.get("detail", "Сверь шаги решения с формулировкой этой задачи.").strip()
        if title == "Ввод прочитан не тем типом" and (
            facts.has_int
            or facts.has_map
            or problem.topic == "строки"
            or not _problem_reads_input(problem)
        ):
            continue
        if not _mistake_claim_visible(title, facts, problem):
            continue
        signal = raw.get("signal", "always")
        if _mistake_signal_matches(signal, facts, outcome, problem):
            weight = 91
            if precise and signal in {"always", "algorithm", "logic"}:
                weight = 74
            return [hint(title, detail, weight=weight)]
    # Do not invent a leftover recipe such as «Граница проверена не отдельно»
    # when none of the task signals actually matched the code.
    return []


def _ege8_findings(
    problem: Problem,
    facts: CodeFacts,
    outcome: Outcome,
    prior: list[tuple[int, Hint]] | None,
) -> list[tuple[int, Hint]]:
    """Compare the program with the statement model instead of a recipe.

    ЕГЭ 8 tasks share one wide topic, so a generic "считался не тот набор
    объектов" is useless: the hint must name the property the code misses
    (alphabet, length, forbidden pair, leading zero). The old fallback is
    dropped here because the calibrated model now has a finding for each
    property the statement states.
    """
    if "ege8" not in problem.tags:
        return []
    spec = parse_spec(problem.statement)
    spec.length = spec.length or _ege8_statement_length(outcome)
    program = ege8_analyze(facts.source)
    counts = _ege8_counts(problem)
    found = ege8_compare(spec, program, counts_size=counts)
    if problem.guide:
        # The model recognises direct word filters, but not counting by cases,
        # recoding parity as letters, or computing the complement.
        if not re.search(r"\bproduct\s*\(", facts.source) or re.search(r"\.replace\s*\(|\bzip\s*\(", facts.source):
            return []
        found = [item for item in found if item.tag in {"neighbours", "double"}]
    if not found:
        return []
    precise = any(weight >= 90 for weight, _item in (prior or []))
    ranked = [item for item in found if not (precise and item.weight < 92)]
    result: list[tuple[int, Hint]] = []
    for item in (ranked or found)[:2]:
        weight = item.weight if not precise else max(80, item.weight - 6)
        if problem.guide:
            advice = problem.guide.plan if item.tag == "double" else problem.fast_path
            result.append((weight, Hint(kind="logic", title=item.title, detail=problem.pitfall, advice=advice)))
        else:
            result.append((weight, Hint(kind="logic", title=item.title, detail=item.detail, advice=item.how)))
    return result


def _ege8_statement_length(outcome: Outcome) -> int | None:
    """Fall back to the length the reference answer implies, never to its value."""
    for text in (outcome.expected, outcome.got):
        token = (text or "").strip()
        if token.isalpha() and 2 <= len(token) <= 15:
            return len(token)
    return None


def _ege8_counts(problem: Problem) -> bool:
    """Does the statement ask "сколько" rather than a word?"""
    text = (problem.statement + " " + problem.title).lower()
    return re.search(r"сколько|количество|насчитывает", text) is not None


def _mistake_claim_visible(title: str, facts: CodeFacts, problem: Problem) -> bool:
    low = title.lower()
    if "импликац" in low:
        arrows = problem.statement.count("→")
        return bool(arrows) and facts.source.count("<=") < arrows
    if "концам отрезка" in low or "длину считают" in low:
        return "длин" in problem.statement.lower() and not re.search(
            r"[A-Za-z_]\w*\s*-\s*[A-Za-z_]\w*", facts.source
        )
    if "килобайт" in low and "1024" in facts.source and "1000" not in facts.source:
        return False
    if "одну сторону" in low:
        compact = facts.source.replace(" ", "")
        if "g[a].append(b)" in compact and "g[b].append(a)" in compact:
            return False
    if "кэш" in low and ("lru_cache" in facts.source or "@cache" in facts.source):
        return False
    if "цвет" in low and "бит" in low and "log2" in facts.source:
        return False
    return True


def _problem_reads_input(problem: Problem) -> bool:
    """stdin in the tests means the task really reads input. «Ввода нет» does not."""
    if any((case.stdin or "").strip() for case in problem.tests):
        return True
    if any((item.stdin or "").strip() for item in problem.examples):
        return True
    return "ввода нет" not in (problem.input_format or "").lower()


def _mistake_signal_matches(
    signal: str, facts: CodeFacts, outcome: Outcome, problem: Problem
) -> bool:
    signal = (signal or "always").lower()
    if signal in {"always", "algorithm", "logic"}:
        return True
    if signal in {"input", "read"}:
        if not _problem_reads_input(problem):
            return False
        return not facts.has_input and not facts.has_open
    if signal in {"output", "format"}:
        return outcome.empty or outcome.format_only or not facts.has_print
    if signal in {"constant", "hardcode"}:
        return bool(facts.constant_prints)
    if signal in {"boundary", "range"}:
        return facts.has_range or outcome.off_by_one
    if signal in {"loop", "complexity"}:
        return not facts.has_loop or facts.nested_fors
    if signal in {"set", "duplicates"}:
        return not facts.uses_set
    if signal in {"file"}:
        return facts.has_open is False
    if signal in {"boolean", "condition"}:
        return facts.has_if or "and" in facts.source or "or" in facts.source
    if signal == "when-missing-mod":
        return "дел" in problem.statement.lower() and "%" not in facts.source
    if signal == "when-missing-log2":
        compact = facts.source.replace(" ", "")
        return "log2" not in facts.source and "**" not in compact
    if signal == "when-missing-ends":
        return "длин" in problem.statement.lower() and not re.search(
            r"[A-Za-z_]\w*\s*-\s*[A-Za-z_]\w*", facts.source
        )
    return False


def hint(
    title: str,
    detail: str,
    kind: str = "logic",
    line: int | None = None,
    weight: int = 80,
    advice: str = "",
) -> tuple[int, Hint]:
    return weight, Hint(kind=kind, title=title, detail=detail, line=line, advice=advice)


def _sorted(items: list[tuple[int, Hint]]) -> list[Hint]:
    return [item[1] for item in sorted(items, key=lambda pair: pair[0], reverse=True)]


def _dedupe(hints: list[Hint]) -> list[Hint]:
    seen: set[str] = set()
    result: list[Hint] = []
    for item in hints:
        if item.title in seen:
            continue
        seen.add(item.title)
        result.append(item)
    return result


def _preview(text: str, limit: int = 80) -> str:
    clean = " ".join((text or "").split())
    if len(clean) > limit:
        return clean[: limit - 1] + "..."
    return clean


def _common(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    found: list[tuple[int, Hint]] = []
    tags = set(problem.tags)

    if not facts.has_print:
        found.append(hint("Нет вывода", "В программе нет print. Проверяющая система читает только напечатанное.", weight=95))

    found.extend(_print_edits(facts))
    found.extend(_input_edits(facts))
    found.extend(_bad_input_split(facts, problem))
    found.extend(_inclusive_range_edit(facts, problem))
    found.extend(_same_neighbour(facts, problem))

    if outcome.empty and facts.has_print:
        if facts.has_if:
            detail = "print есть, но на этом тесте он ничего не напечатал. Проверь, не стоит ли он внутри if, который не выполняется."
        else:
            detail = "print() без значения даёт пустой ответ. Напечатай само число или слово: print(ответ)."
        found.append(hint("Программа ничего не вывела", detail, weight=90))

    if outcome.format_only:
        found.append(hint("Ответ верный, формат нет", "Лишние пробелы, пустая строка или другой регистр. Печатай ровно то, что просят в условии.", kind="format", weight=92))

    if ("[" in outcome.got or "]" in outcome.got) and "[" not in outcome.expected:
        found.append(hint(
            "Напечатан список, а не числа",
            "print(массив) выводит скобки и запятые. Нужно print(*массив) — числа через пробел, как в условии.",
            kind="format",
            weight=90,
        ))

    if "integers_from_input" in tags and not facts.has_input and not facts.has_open:
        found.append(hint("Ввод не читается", "Числа нужно брать из input(), а не записывать константой.", weight=88))

    if (
        "integers_from_input" in tags
        and facts.has_input
        and not facts.has_int
        and not facts.has_map
        and not facts.reverse_slice
        and problem.id not in {"reverse-digits", "to-binary", "repeat-string"}
    ):
        found.append(hint("input() вернул строку", "Без int(...) или map(int, ...) «2» + «3» склеивается в 23.", weight=90))

    if facts.raw_input_add:
        found.append(hint("Складываются строки", "input() + input() склеивает текст. Сначала преврати оба значения в int.", weight=90))

    if not problem.guide and "file_input" in tags and not facts.has_open:
        found.append(hint("Файл не открывается", "Числа этой задачи лежат в файле: data = [int(x) for x in open('17.txt')].", weight=90))

    examples = example_outputs(problem)
    if not problem.guide and facts.hardcoded_loop and facts.constant_prints:
        copied_sample = any(
            item in examples or item == outcome.expected.strip() for item in facts.constant_prints
        )
        no_data = not facts.has_input and not facts.has_open
        if copied_sample or no_data:
            found.append(
                hint(
                    "Ответ записан константой",
                    "Программа печатает готовое число, а не считает его по вводу или файлу. На другом наборе так не сработает.",
                    weight=86,
                )
            )

    if "two_int_out" in tags and len(outcome.got_tokens) == 1 and len(outcome.exp_tokens) == 2:
        if "closed_range" in tags:
            detail = "Нужны два числа через пробел: сколько чисел подошло и затем максимум из них."
        elif "pairs" in tags or "triples" in tags:
            detail = "Нужны два числа: сколько пар или троек подошло и затем min/max из условия."
        else:
            detail = "В ответе должно быть два числа через пробел, как в условии."
        found.append(hint("В ответе должно быть два числа", detail, kind="format", weight=88))

    if ("single_int_out" in tags and any(count > 1 for count in facts.print_value_counts)
            and not _joined_octets(problem)):
        found.append(hint("print печатает несколько значений", "В ответе нужно одно число. print(a, b) система не примет.", kind="format", weight=84))

    if "print_once" in tags and facts.print_inside_loop:
        found.append(hint("print стоит внутри цикла", "Счётчик или сумму выведи один раз после цикла, не на каждом шаге.", kind="format", weight=85))

    return found


def _print_nodes(facts: CodeFacts) -> list[ast.Call]:
    if facts.tree is None:
        return []
    return [
        node
        for node in ast.walk(facts.tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print"
    ]


def _joined_octets(problem: Problem) -> bool:
    return "ege13" in problem.tags and problem.output_format.startswith(("Четыре октета IP", "IP-адрес без"))


def _print_layout(facts: CodeFacts, problem: Problem) -> Hint | None:
    """Diagnose the print statement using only source and the public output rule."""
    pairs = "two_int_out" in problem.tags or "multi_line_out" in problem.tags
    address = _joined_octets(problem)
    if not (pairs or address) or not facts.has_print or not isinstance(facts.tree, ast.Module):
        return None
    calls = _print_nodes(facts)
    if not 1 <= len(calls) <= 2:
        return None
    for node in ast.walk(facts.tree):
        if ((isinstance(node, ast.Name) and node.id == "print" and isinstance(node.ctx, ast.Store))
                or (isinstance(node, ast.arg) and node.arg == "print")
                or (isinstance(node, ast.alias) and (node.asname or node.name) == "print")
                or (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == "print")):
            return None
    if len(calls) == 2:
        # Two unconditional prints at the end. Separate branches and explicit
        # end= arguments can be perfectly valid ways to print a pair.
        tail = facts.tree.body[-2:]
        if ("two_int_out" in problem.tags and len(tail) == 2 and all(
                isinstance(stmt, ast.Expr) and stmt.value is call and len(call.args) == 1
                and not call.keywords and not isinstance(call.args[0], ast.Starred)
                for stmt, call in zip(tail, calls))):
            return Hint("format", "Выведи пару в одной строке",
                        "Каждый из двух вызовов print заканчивает строку.",
                        line=calls[0].lineno, advice="Передай оба значения в один print в порядке из условия.")
        return None
    call = calls[0]
    if not call.args or any(kw.arg not in {"sep", "end", "flush"} for kw in call.keywords):
        return None
    sep = next((kw.value for kw in call.keywords if kw.arg == "sep"), None)
    if sep is not None and not isinstance(sep, ast.Constant):
        return None
    separator = " " if sep is None or sep.value is None else sep.value
    first = call.args[0]
    if address:
        dotted = (len(call.args) == 1 and isinstance(first, ast.Constant) and isinstance(first.value, str)
                  and re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,3}){3}", first.value))
        if dotted or (len(call.args) == 4 and separator):
            return Hint("format", "Выведи октеты подряд без точек и пробелов",
                        problem.output_format, line=call.lineno,
                        advice="Соедини четыре части адреса в исходном порядке без разделителя.")
        return None
    if any(isinstance(arg, ast.Starred) for arg in call.args):
        return None
    if len(call.args) == 1 and isinstance(first, (ast.List, ast.Tuple, ast.ListComp)):
        return Hint("format", "Убери скобки и запятые из вывода",
                    "В print передана целая коллекция. Python печатает вместе с ней скобки и запятые.",
                    line=call.lineno, advice="Выведи два значения одной пары через пробел.")
    if len(call.args) == 2 and separator != " ":
        # A string argument can already supply the space between the numbers.
        if separator == "" and any(isinstance(arg, ast.JoinedStr) or
                                   (isinstance(arg, ast.Constant) and isinstance(arg.value, str))
                                   for arg in call.args):
            return None
        return Hint("format", "Раздели числа одним пробелом",
                    "Параметр sep меняет разделитель между значениями.",
                    line=call.lineno, advice="Убери параметр sep, чтобы print поставил один пробел.")
    if len(call.args) > 2 and separator == " ":
        return Hint("format", "Оставь в строке два числа",
                    "В print передано больше двух значений. Каждое попадёт в вывод.",
                    line=call.lineno, advice="Проверь порядок столбцов в условии и убери промежуточный вывод.")
    return None


def _print_edits(facts: CodeFacts) -> list[tuple[int, Hint]]:
    found: list[tuple[int, Hint]] = []
    for node in _print_nodes(facts):
        if not node.args and not node.keywords:
            found.append(hint(
                "Пустой print()",
                "Замени `print()` на `print` с выражением ответа.",
                weight=97,
            ))
            break
        words = [
            arg.value
            for arg in node.args
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and arg.value.strip()
        ]
        if words and len(node.args) > len(words):
            word = words[0]
            found.append(hint(
                "В print есть лишнее слово",
                f"Замени `print('{word}', ...)` на `print(...)` без '{word}'.",
                weight=97,
            ))
            break
    return found


def _bad_input_split(facts: CodeFacts, problem: Problem) -> list[tuple[int, Hint]]:
    compact = facts.source.replace(" ", "")
    if "input().split(';')" not in compact and 'input().split(",")' not in facts.source and "input().split(',')" not in compact:
        return []
    files = " ".join(problem.files)
    if ".csv" in files or "csv" in problem.statement.lower():
        return []
    return [hint(
        "Не тот split у input",
        "Замени `input().split(';')` на `input().split()`.",
        weight=97,
    )]


def _input_edits(facts: CodeFacts) -> list[tuple[int, Hint]]:
    if "map(int" in facts.source and re.search(r"=\s*input\(\)\s*(?:#.*)?$", facts.source, re.M):
        return [hint(
            "input() без int",
            "Замени `input()` на `int(input())`.",
            weight=97,
        )]
    bare = any(
        re.search(r"=\s*input\(\)\.split\(\)", line) and "int" not in line
        for line in facts.source.splitlines()
    )
    if re.search(r"list\(\s*input\(\)\.split\(\)\s*\)", facts.source):
        return [hint(
            "Часть ввода осталась строкой",
            "Замени `list(input().split())` на `list(map(int, input().split()))`.",
            weight=97,
        )]
    if not bare:
        return []
    # A line of text is a number-bug when this file never converts input,
    # or when another read is already map(int and this one was left as text.
    has_int = re.search(r"(?<![\w.])int\s*\(", facts.source) is not None
    has_map_int = "map(int" in facts.source
    if has_int and not has_map_int:
        return []
    return [hint(
        "Часть ввода осталась строкой",
        "Замени `input().split()` на `map(int, input().split())`.",
        weight=97,
    )]


def _inclusive_range_edit(facts: CodeFacts, problem: Problem) -> list[tuple[int, Hint]]:
    blob = problem.statement.lower()
    if "включительно" not in blob and "closed_range" not in problem.tags:
        return []
    compact = re.sub(r"\s+", "", facts.source)
    match = re.search(r"range\(([A-Za-z_]\w*),([A-Za-z_]\w*(?:-\d+)?)\)", compact)
    if not match:
        return []
    start, end = match.group(1), match.group(2)
    base = re.sub(r"-\d+$", "", end)
    return [hint(
        "range не включает конец отрезка",
        f"Замени `range({start}, {end})` на `range({start}, {base} + 1)`.",
        weight=97,
    )]


def _same_neighbour(facts: CodeFacts, problem: Problem) -> list[tuple[int, Hint]]:
    compact = re.sub(r"\s+", "", facts.source)
    if "a[i]+a[i]" not in compact and "a[i]+a[i]" not in facts.source:
        return []
    if "сосед" not in problem.statement.lower() and "пар" not in problem.statement.lower():
        return []
    return [hint(
        "В сумму попал тот же сосед",
        "Замени `a[i] + a[i]` на `a[i] + a[i + 1]`.",
        weight=97,
    )]


def _yes_no_words(outcome: Outcome) -> list[tuple[int, Hint]]:
    got = outcome.got.strip()
    exp = outcome.expected.strip().upper()
    if got in {"0", "1", "True", "False", "true", "false"} and exp in {"YES", "NO", "EVEN", "ODD"}:
        return [hint("Напечатано 1/0 вместо слова", f"Ожидалось `{outcome.expected.strip()}`, программа напечатала `{got}`. Нужны слова из условия.", kind="format", weight=94)]
    if got.upper() in {"YES", "NO"} and exp in {"YES", "NO"} and got.upper() != exp:
        return [hint("Условие сработало наоборот", "Программа отвечает YES, когда нужно NO, или наоборот. Проверь if: == и !=, not, in.", weight=88)]
    return []


def _ege5_logic(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    source = facts.source.replace(" ", "")
    found: list[tuple[int, Hint]] = []
    if problem.id == "ege5-logic-table":
        if "and" not in facts.source:
            found.append(hint("Нужны оба условия", "Здесь одновременно нужны две проверки: x делится на 3 и x не делится на 5. Соедини их через and.", weight=94))
        elif "or" in facts.source:
            found.append(hint("Получилось «хотя бы одно», а нужно «оба»", "or пропускает число, которое подходит только по одному признаку. Для этой задачи нужен and.", weight=95))
        if "%3" not in source:
            found.append(hint("Не проверяется делимость на 3", "Число делится на 3, если x % 3 == 0.", weight=90))
        if "%5" not in source:
            found.append(hint("Не проверяется исключение по 5", "Нужно отдельно проверить x % 5 != 0: числа, кратные 5, не подходят.", weight=90))
    elif problem.id == "ege5-boolean-condition":
        if "!=" not in facts.source and "!=" not in source:
            found.append(hint("Нужно ровно одно положительное", "Проверь признаки (a > 0) и (b > 0). Результат должен быть 1, когда они различаются.", weight=94))
        if "and" in facts.source:
            found.append(hint("and требует два положительных", "and даёт 1, когда оба числа положительные. Для «ровно одно» признаки должны быть разными.", weight=94))
        if "or" in facts.source:
            found.append(hint("or пропускает два положительных", "or означает «хотя бы одно». Здесь случай, когда положительны оба числа, должен дать 0.", weight=94))
    elif problem.id == "ege5-interval":
        if "<=" not in source:
            found.append(hint("Границы отрезка не включены", "Отрезок [10; 20] включает 10 и 20. Проверь условия 10 <= x и x <= 20.", weight=94))
        if "15" not in source:
            found.append(hint("Забыто исключение 15", "Даже внутри отрезка число 15 не подходит: добавь проверку x != 15.", weight=92))
        if "or" in facts.source:
            found.append(hint("Условия отрезка соединены неверно", "Для принадлежности отрезку нужны обе границы одновременно — используй and, не or.", weight=94))
    elif problem.id == "ege5-three-condition":
        missing = []
        if ">0" not in source and ">0" not in facts.source.replace(" ", ""):
            missing.append("положительность x > 0")
        if "%2" not in source:
            missing.append("нечётность x % 2 != 0")
        if "%3" not in source:
            missing.append("делимость x % 3 == 0")
        if missing:
            found.append(hint("Не проверены все признаки", "В условии одновременно нужны: " + ", ".join(missing) + ".", weight=94))
        if "or" in facts.source:
            found.append(hint("Нужно выполнить все три условия", "or пропускает число, подходящее только по одному признаку. Соедини проверки через and.", weight=95))
    return found


def _sum_two(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    found = []
    if facts.has_split and not facts.has_int and not facts.has_map:
        found.append(hint("Склеились две строки", "После split() элементы всё ещё текст. Нужно map(int, input().split()), иначе 2 и 3 дадут 23, а не 5.", weight=93))
    if outcome.sign_only:
        found.append(hint("Не тот знак", "Модуль числа верный. Проверь, не вычитаешь ли вместо сложения.", weight=80))
    return found


def _sum_1_n(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    found = []
    if facts.has_range and "n + 1" not in facts.source and "n+1" not in facts.source:
        found.append(hint("range не включает N", "Замени `range(n)` на `range(1, n + 1)`.", weight=93))
    return found


def _max_three(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    if "input().split()" in facts.source and not facts.has_int and not facts.has_map:
        return [hint(
            "max сравнивает строки",
            "Замени `max(input().split())` на `max(map(int, input().split()))`.",
            weight=97,
        )]
    if facts.uses_min and not facts.uses_max:
        return [hint("Ищется минимум, не максимум", "В условии нужно наибольшее из трёх. Сейчас вызывается min.", weight=94)]
    return []


def _even_odd(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    found = []
    got = outcome.got.strip()
    if got in {"0", "1", "True", "False"}:
        found.append(hint("Нужны слова EVEN/ODD", f"Программа напечатала `{got}`. В условии просят EVEN или ODD, не 1/0.", kind="format", weight=94))
    if 2 not in facts.moduli and "%" not in facts.source:
        found.append(hint("Чётность не проверяется", "Число чётное, если n % 2 == 0.", weight=88))
    if got.upper() in {"EVEN", "ODD"} and got.upper() != outcome.expected.strip().upper():
        found.append(hint("EVEN и ODD перепутаны", "Условие сработало наоборот. Проверь, не стоит ли % 2 == 1 там, где нужен == 0.", weight=90))
    return found


def _last_digit(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    if facts.floor_div and 10 not in facts.moduli:
        return [hint("Взято // 10 вместо % 10", "// 10 отбрасывает последнюю цифру. Последняя цифра — это n % 10.", weight=94)]
    if 10 not in facts.moduli and "[-1]" not in facts.source:
        return [hint("Последняя цифра не выделена", "Нужно n % 10 или int(str(n)[-1]).", weight=88)]
    return []


def _abs_diff(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    if not facts.uses_abs:
        return [hint("Нет модуля разности", "a - b бывает отрицательным. Нужен abs(a - b).", weight=94)]
    return []


def _school_grade(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    missing = [item for item in (50, 70, 90) if str(item) not in facts.source]
    if missing:
        return [hint("Не все границы оценки", "По условию: меньше 50 -> 2, от 50 до 69 -> 3, от 70 до 89 -> 4, от 90 -> 5. В коде нет границы " + ", ".join(str(item) for item in missing) + ".", weight=93)]
    if "51" in facts.source or "<= 50" in facts.source or "<=50" in facts.source:
        return [hint("Граница 50 сдвинута", "50 баллов — это уже 3, не 2. Пиши if n < 50.", weight=90)]
    if outcome.first.hidden:
        return [hint("Оценка не совпала на скрытом тесте", "Сверь пороги 50, 70, 90: меньше 50 — это 2, 50 уже 3.", weight=70)]
    return [hint("Оценка не совпала на этом балле", f"На вводе `{_preview(outcome.first.stdin)}` ждали {outcome.expected.strip()}, получилось {outcome.got.strip()}. Сверь пороги 50, 70, 90.", weight=70)]


def _repeat_string(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    found = []
    if facts.input_count < 2:
        found.append(hint("Прочитана только одна строка", "Сначала input() для S, затем второй input() для K.", weight=88))
    if not facts.string_repeat and "+" in facts.source:
        found.append(hint("Строка складывается, а не повторяется", "Нужно S * K. Плюс склеивает S и текст числа K.", weight=92))
    return found


def _min_of_n(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    if facts.uses_max and not facts.uses_min:
        return [hint("Ищется максимум, не минимум", "В условии наименьшее число. Сейчас вызывается max.", weight=94)]
    if facts.input_count == 1:
        return [hint("Прочитана только одна строка", "Первая строка — N, числа во второй. Один input() прочитает только N.", weight=88)]
    return []


def _power_of_two(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    if facts.divides_out_twos or facts.bit_and:
        return _yes_no_words(outcome)
    if 2 in facts.moduli and "n - 1" not in facts.source and "n-1" not in facts.source:
        return [hint("Проверяется чётность, не степень двойки", "6 чётное, но не степень двойки. Нужно n > 0 и n & (n - 1) == 0, либо делить на 2, пока не останется 1.", weight=94)]
    return _yes_no_words(outcome)


def _count_even(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    src = facts.source
    if ("% 2" in src or "%2" in src) and "== 0" not in src and "==0" not in src:
        return [hint("Считаются нечётные", "x % 2 даёт 1 для нечётных. Для чётных нужно x % 2 == 0 и уже это суммировать.", weight=94)]
    return []


def _digit_sum(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    if 10 in facts.moduli and "while" not in facts.source and "for " not in facts.source and "str(" not in facts.source:
        return [hint("Взята только последняя цифра", "n % 10 — одна цифра. Сумму считают циклом % 10 и // 10 либо sum(map(int, str(n))).", weight=94)]
    if 10 not in facts.moduli and "str(" not in facts.source:
        return [hint("Цифры числа не разбираются", "Нужен цикл по цифрам: % 10 и // 10, либо пройтись по str(n).", weight=86)]
    return []


def _linear_search(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    found = _yes_no_words(outcome)
    if " in " not in facts.source and "==" in facts.source:
        found.append(hint("Сравнивается не со всем списком", "Нужно `if x in a`. Сравнение с одним элементом пропускает остальные.", weight=88))
    return found


def _factorial(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    src = facts.source
    compact = src.replace(" ", "")
    if re.search(r"\b[fp]\s*=\s*0\b", src) or "p=0" in compact or "f=0" in compact:
        return [hint(
            "Произведение начато с нуля",
            "Факториал — это произведение. Если накопитель с самого начала 0, любое умножение останется 0. Какое стартовое значение не затирает произведение? 0! при этом равен 1.",
            weight=96,
        )]
    if "range(n)" in src or ("range(" in src and "n + 1" not in src and "n+1" not in src):
        return [hint("range не доходит до n", "Для n! цикл должен умножить на n. range(n) останавливается на n-1, а старт с 0 обнуляет произведение. До какого числа должен дойти цикл, если n само входит в произведение?", weight=94)]
    return []


def _reverse_digits(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    if facts.reverse_slice and not facts.has_int:
        return [hint("Перевёрнута строка, не число", "120 превращается в «021». Ведущие нули отбрасывает int(строка[::-1]).", weight=94)]
    if not facts.reverse_slice and 10 not in facts.moduli:
        return [hint("Цифры не переставляются", "Либо int(str(n)[::-1]), либо result = result * 10 + n % 10.", weight=86)]
    return []


def _count_vowels(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    if facts.vowels_latin_only:
        return [hint("Считаются латинские гласные", "В условии русские: аеёиоуыэюя и заглавные. Набор aeiou на «привет» даст 0.", weight=94)]
    if not facts.vowels_cyrillic:
        return [hint("Нет списка русских гласных", "Заведи набор аеёиоуыэюя вместе с заглавными и считай вхождения.", weight=88)]
    if "ё" not in facts.source.lower() and "Ё" not in facts.source:
        return [hint("Забыли букву ё", "Ё — гласная. Без неё «Ёлка» даст 1 вместо 2.", weight=82)]
    return []


def _palindrome(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    found = []
    if not facts.reverse_slice and not facts.two_pointer_compare:
        found.append(hint("Строка не сравнивается с переворотом", "Палиндром не меняется, если прочитать слово задом наперёд. Чем сравнение строки с собой отличается от сравнения с переворотом?", weight=93))
    if not facts.has_lower:
        found.append(hint("Регистр не приведён", "Abba — палиндром. Сначала приведи строку к одному регистру, иначе A и a разные.", weight=80))
    return found


def _fizz_count(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    found = []
    if " and " in facts.source and " or " not in facts.source:
        found.append(hint("Стоит and вместо or", "Замени `and` на `or`: нужны числа, кратные 3 или 5, а не только 15.", weight=95))
    missing = [item for item in (3, 5) if item not in facts.moduli]
    if missing:
        found.append(hint(f"Нет проверки на {missing[0]}", f"Считай числа, кратные 3 или 5. В коде нет % {missing[0]}.", weight=90))
    if facts.has_range and "n + 1" not in facts.source and "n+1" not in facts.source:
        found.append(hint("range не включает N", "Если N само кратно 3 или 5, оно должно войти. Пиши range(1, n + 1).", weight=82))
    return found


def _gcd_two(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    if facts.uses_min and "gcd" not in facts.source and "%" not in facts.source:
        return [hint("Взяли min вместо НОД", "min(12, 18) = 12, а НОД = 6. Нужен Евклид: while b: a, b = b, a % b.", weight=94)]
    if "%" not in facts.source and "gcd" not in facts.source:
        return [hint("Нет алгоритма Евклида", "НОД: while b: a, b = b, a % b. Либо math.gcd(a, b).", weight=88)]
    return []


def _to_binary(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    if facts.uses_bin and "[2:]" not in facts.source and "replace" not in facts.source:
        return [hint("Печатается префикс 0b", "bin(5) даёт 0b101. Нужно bin(n)[2:], для нуля — 0.", weight=94)]
    if not facts.uses_bin and 2 not in facts.moduli:
        return [hint("Нет перевода в двоичную запись", "Либо bin(n)[2:], либо собирай остатки n % 2 и переверни строку.", weight=86)]
    return []


def _unique_count(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    if facts.uses_set or facts.uses_fromkeys:
        return []
    if "len(" in facts.source:
        return [hint("Считается длина списка, не уникальные", "len(a) — сколько чисел всего. Для 1 2 2 3 1 ответ 3, не 5. Чем число элементов отличается от числа уникальных — какая роль у set?", weight=94)]
    return []


def _prefix_sum(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    if len(outcome.got_tokens) == 1 and len(outcome.exp_tokens) > 1:
        return [hint("Напечатана одна сумма, не префиксы", "Нужна нарастающая сумма: 1 2 3 4 -> 1 3 6 10, а не одно число 10.", weight=94)]
    return []


def _second_max(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    if facts.input_count < 2 and "two_line_input" in problem.tags:
        return [hint(
            "Не прочитана первая строка N",
            "Во вводе две строки: сначала N, потом сами числа. Один input() читает только N, и список получается коротким или пустым.",
            weight=96,
        )]
    if facts.max_calls >= 2 or facts.uses_set or "[-2]" in facts.source:
        if ("sorted" in facts.source or "[-2]" in facts.source) and not facts.uses_set:
            return [hint("Дубликаты максимума не убраны", "Если 5 встречается дважды, a[-2] или sorted(a)[-2] снова 5. Чем множество отличается от списка с повторами?", weight=92)]
        return []
    if facts.uses_max and "sorted" not in facts.source:
        return [hint("Напечатан обычный максимум", "Нужен второй среди различных. На 1 5 3 5 2 max даёт 5, ждать 3.", weight=94)]
    if "sorted" in facts.source and not facts.uses_set:
        return [hint("Дубликаты максимума не убраны", "Если 5 встречается дважды, sorted(a)[-2] снова 5. Чем множество отличается от списка с повторами?", weight=92)]
    return []


def _sum_until_zero(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    if "while" not in facts.source:
        return [hint(
            "Чтение не до нуля",
            "Числа идут до отдельного нуля, а не по одному N. Нужен while x != 0 и новый int(input()) внутри.",
            weight=96,
        )]
    return []


def _product_until_zero(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    compact = facts.source.replace(" ", "")
    if "p=0" in compact or "p*=0" in compact:
        return [hint(
            "Произведение начато с нуля",
            "Ноль в начале обнуляет всё произведение. Накопитель до цикла равен 1.",
            weight=96,
        )]
    if "while" not in facts.source:
        return [hint(
            "Чтение не до нуля",
            "Числа идут до отдельного нуля. Нужен while x != 0, а произведение копится умножением.",
            weight=96,
        )]
    return []


def _keep_evens(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    compact = facts.source.replace(" ", "")
    if "%2==1" in compact or "%2!=0" in compact:
        return [hint(
            "Оставлены нечётные",
            "Остаток 1 бывает у нечётных. Чётные отбирают условием x % 2 == 0.",
            weight=96,
        )]
    if "%2" not in compact and "filter" not in facts.source:
        return [hint(
            "Чётные не отобраны",
            "В списке должны остаться только чётные. Нужен filter или if x % 2 == 0.",
            weight=96,
        )]
    return []


def _prime_factors(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    compact = facts.source.replace(" ", "")
    divides = "//=" in compact or "//i" in compact
    if not divides:
        return [hint(
            "Кратность простого не снята",
            "Найденный множитель нужно убрать из числа: x //= i. Иначе двойка попадёт один раз.",
            weight=96,
        )]
    return []


def _checks_up_to_root(source: str) -> bool:
    compact = source.replace(" ", "")
    return "**0.5" in compact or "sqrt(" in source


def _all_divisors(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    """A full pass to x is correct here; only the shorter method is missing."""
    if _checks_up_to_root(facts.source):
        return []
    return [hint(
        '\u0414\u0435\u043b\u0438\u0442\u0435\u043b\u0438 \u0438\u0449\u0443\u0442 \u043e\u0442 2 \u0434\u043e \u043a\u043e\u0440\u043d\u044f',
        '\u041f\u043e\u043b\u043d\u044b\u0439 \u0446\u0438\u043a\u043b \u0434\u043e \u0441\u0430\u043c\u043e\u0433\u043e \u0447\u0438\u0441\u043b\u0430 \u0434\u0430\u0451\u0442 \u0432\u0435\u0440\u043d\u044b\u0439 \u043e\u0442\u0432\u0435\u0442, \u043d\u043e \u0441\u043b\u0438\u0448\u043a\u043e\u043c \u043c\u0435\u0434\u043b\u0435\u043d\u043d\u044b\u0439 \u0434\u043b\u044f \u0431\u043e\u043b\u044c\u0448\u0438\u0445 x.',
        advice='\u041d\u0430\u0447\u043d\u0438 \u0441\u043f\u0438\u0441\u043e\u043a s \u0441 1 \u0438 x, \u043f\u043e\u0442\u043e\u043c \u0446\u0438\u043a\u043b `for i in range(2, int(x ** 0.5) + 1)` \u0438 \u043f\u0440\u0438 `x % i == 0` \u0434\u043e\u0431\u0430\u0432\u044c `i` \u0438 `x // i`.',
        weight=70,
    )]


def _divisors_from_two(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    if facts.tree is not None and any(isinstance(node, ast.Break) for node in ast.walk(facts.tree)):
        return [hint(
            "Напечатан только первый делитель",
            "break останавливает цикл на первом подходящем i. Здесь нужны все делители.",
            weight=96,
        )]
    if not _checks_up_to_root(facts.source):
        return [hint(
            "Делители ищут от 2 до корня",
            "Цикл до самого x на лекции был черновиком. Проверяй i от 2 до корня и добавляй пару x // i. Единицу не клади.",
            weight=96,
        )]
    return []


def _pair_sum(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    found = [] if facts.consecutive_pair else _yes_no_words(outcome)
    if facts.consecutive_pair and not facts.nested_fors and "seen" not in facts.source:
        found.append(hint("Проверяются только соседние", "Пара может стоять на любых позициях, не только i и i+1.", weight=94))
    return found


def _leap_year(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    src = facts.source
    compact = src.replace(" ", "")
    has_400 = "400" in src
    has_100 = "100" in src
    has_4 = "%4" in compact or "% 4" in src
    if "and" in src and "or" not in src and has_400 and has_4:
        return [hint(
            "В високосном годе and вместо or",
            "Год високосный, если делится на 4 и не на 100, либо делится на 400. «Либо 400» — это or, не третье and. Подставь 2000 и 1900: что должно получиться?",
            weight=96,
        )]
    if has_4 and not has_400:
        return [hint(
            "Не учтён год, кратный 400",
            "Правило не только «делится на 4». 1900 не високосный, 2000 — високосный. Где в условии появляется 400?",
            weight=92,
        )]
    if has_4 and not has_100:
        return [hint(
            "Не учтены годы, кратные 100",
            "Кратность 4 недостаточна: 1900 делится на 4, но не високосный. Какое ещё исключение есть в условии?",
            weight=92,
        )]
    return _yes_no_words(outcome)


def _ege_range(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    if not facts.has_range and not facts.has_loop:
        # print(число) is not a weak filter — don't invent a missing divisor.
        return []
    found = []
    must, must_not = parse_div_filters(problem.statement)
    bounds = closed_range_bounds(problem.statement)
    used = set(facts.moduli)
    for group in facts.divisor_lists:
        used.update(group)

    missing_not = [item for item in must_not if item not in used]
    missing_must = [item for item in must if item not in used and not any(u % item == 0 for u in used)]

    if missing_not:
        shown = ", ".join(str(item) for item in missing_not)
        more = " Чисел получилось больше эталона — фильтр слабее условия." if outcome.count_more else ""
        found.append(hint(
            f"Нет проверки «не делится на {missing_not[0]}»",
            f"В условии числа не должны делиться на {shown}. В if этого нет.{more} Максимум может остаться тем же, если лишние числа меньше него.",
            weight=96,
        ))
    if missing_must:
        found.append(hint(
            f"Нет проверки «делится на {missing_must[0]}»",
            f"По условию число должно делиться на {', '.join(str(item) for item in missing_must)}. Без этого отбирается другой набор.",
            weight=94,
        ))

    if " or " in facts.source and " and " not in facts.source and (
        "дел" in problem.statement.lower() or "кратн" in problem.statement.lower()
    ):
        found.append(hint(
            "В отборе or вместо and",
            "Замени `or` на `and`: число должно и делиться, и не делиться — как написано в отборе.",
            weight=97,
        ))

    if bounds:
        start, end = bounds
        for left, right, line in facts.range_literals:
            if left == start and right == end:
                found.append(hint(
                    "range не включает конец отрезка",
                    f"Отрезок [{start}; {end}] включительный. range({start}, {end}) остановится на {end - 1}. Пиши range({start}, {end} + 1).",
                    line=line,
                    weight=93,
                ))
            elif left != start and right in {end, end + 1}:
                found.append(hint(
                    "Левая граница отрезка другая",
                    f"В условии отрезок начинается с {start}, а range стартует с {left}.",
                    line=line,
                    weight=88,
                ))

    if outcome.value_ok and outcome.count_more and not missing_not and not outcome.first.hidden:
        found.append(hint("Максимум верный, чисел больше", f"Получилось {outcome.got_tokens[0]} вместо {outcome.exp_tokens[0]}. Фильтр слабее: в if не хватает «не делится на ...».", weight=84))
    if outcome.value_ok and outcome.count_less and not outcome.first.hidden:
        found.append(hint("Максимум верный, чисел меньше", f"Получилось {outcome.got_tokens[0]} вместо {outcome.exp_tokens[0]}. Фильтр строже условия или range не включает конец отрезка.", weight=84))
    if outcome.count_ok and outcome.value_ok is False:
        verb = "минимум" if facts.uses_min and not facts.uses_max else "максимум"
        found.append(hint("Количество верное, второе число нет", f"Набор чисел похож, а {verb} считается иначе. Экстремум обновляй внутри if и не путай min с max.", weight=86))
    if outcome.count_ok is False and outcome.value_ok is False and not missing_not and not missing_must:
        found.append(hint("И количество, и максимум другие", "Сверь range(A, B + 1) и полный список делителей из этого условия.", weight=72))
    return found


def _ege_file(facts: CodeFacts, problem: Problem, outcome: Outcome) -> list[tuple[int, Hint]]:
    found = []
    tags = set(problem.tags)
    statement = problem.statement
    must, _must_not = parse_div_filters(statement)

    if "pairs" in tags and (facts.uses_combinations or facts.uses_permutations):
        found.append(hint("Пары должны быть соседними", "В №17 пара — data[i] и data[i+1], а не combinations всех элементов. Сочетания дают слишком много пар.", weight=95))
    elif "pairs" in tags and facts.nested_fors and not facts.consecutive_pair:
        found.append(hint("Перебираются все пары, не соседние", "Два вложенных цикла дают все сочетания. Нужен один проход: for i in range(len(data) - 1).", weight=94))

    if "triples" in tags and facts.consecutive_pair and not facts.window3:
        found.append(hint("Нужны тройки, не пары", "В условии три подряд идущих элемента. Сейчас окно длины 2.", weight=93))

    if "at_least_one" in tags and facts.pair_bool == "and":
        found.append(hint("Стоит and, а нужно «хотя бы одно»", "«Хотя бы один элемент» — это or. and оставляет только пары, где условие у обоих, и счётчик становится меньше.", weight=95))
    if "both" in tags and facts.pair_bool == "or":
        found.append(hint("Стоит or, а нужны оба", "«Оба меньше среднего» проверяют через and. or наберёт лишние пары.", weight=95))
    if "exactly_one" in tags and facts.pair_bool == "and" and not re.search(r"\bnot\b", facts.source):
        found.append(hint("Отмечены оба, а нужно ровно одно", "«Только второе» значит: среднее подходит, крайние — нет.", weight=93))

    if "even_and_mod" in tags and 37 in facts.moduli and 74 not in facts.moduli:
        found.append(hint("Чётно и кратно 37 — это кратно 74", "Разность одновременно чётная и кратная 37 делится на 74. Проверка только % 37 пропускает нечётные кратные 37.", weight=94))

    if "last_digit_abs" in tags and facts.last_digit_without_abs:
        found.append(hint("Последняя цифра без abs", "В файле есть отрицательные. Для «оканчивается на» пиши abs(x) % 10.", weight=82))

    missing_ref = [item for item in must if item not in facts.moduli]
    if missing_ref and "делящ" in statement:
        found.append(hint(f"Нет эталона по делимости на {missing_ref[0]}", f"Сначала найди наибольшее число файла, которое делится на {missing_ref[0]}, и уже с ним сравнивай элементы пары.", weight=92))

    if problem.id == "ege17-272" and not facts.avg_of_positives and ("sum(" in facts.source or "/" in facts.source):
        found.append(hint("Среднее считается по всем, не по положительным", "В условии среднее только положительных элементов. Отрицательные в среднее не входят.", weight=90))

    if problem.id == "ege17-274" and not facts.abs_sum and facts.uses_abs:
        found.append(hint("Модули стоят не у той суммы", "В отбор идёт abs(a) + abs(b) > 17043 и кратность 3. В ответ — обычная сумма a + b.", weight=88))
    if problem.id == "ege17-274" and not facts.uses_abs:
        found.append(hint("Нет суммы модулей", "Условие про |a| + |b|, не про a + b. Без abs в отбор попадают не те пары.", weight=92))

    if problem.id == "ege17-257":
        if 7 in facts.moduli and 13 not in facts.moduli:
            found.append(hint("Нет ветки с кратными 13", "Сравни минимум кратных 7 и минимум кратных 13. Если минимум по 7 не больше — бери группу кратных 13.", weight=93))
        elif 13 in facts.moduli and 7 not in facts.moduli:
            found.append(hint("Нет ветки с кратными 7", "Нужны оба минимума: по 7 и по 13, и уже по сравнению выбрать группу.", weight=93))

    if problem.id == "ege17-271" and _count_uses_average(facts):
        found.append(hint("Среднее отсекает пары из счётчика", "Количество — все пары с суммой последних цифр 7. Сравнение со средним нужно только для второго числа, не для счётчика.", weight=95))

    if outcome.value_ok and outcome.count_more and "pairs" in tags and not outcome.first.hidden:
        extra = " Часто вместо «хотя бы одно» стоит and." if "at_least_one" in tags else ""
        found.append(hint("Пар больше, чем нужно", f"Второе число совпало, счётчик {outcome.got_tokens[0]} вместо {outcome.exp_tokens[0]}. В отбор попадают лишние пары.{extra}", weight=78))
    if outcome.value_ok and outcome.count_less and "pairs" in tags and not outcome.first.hidden:
        extra = " «Хотя бы одно» — это or." if "at_least_one" in tags else ""
        found.append(hint("Пар меньше, чем нужно", f"Второе число совпало, счётчик {outcome.got_tokens[0]} вместо {outcome.exp_tokens[0]}. Условие отбора слишком узкое.{extra}", weight=78))
    if outcome.count_ok and outcome.value_ok is False:
        found.append(hint("Количество верное, второе число нет", "Пары отобраны правильно, а min/max считается по-другому: путают сумму и сумму модулей либо min и max.", weight=80))
    return found


def _count_uses_average(facts: CodeFacts) -> bool:
    if facts.tree is None:
        return False
    for node in ast.walk(facts.tree):
        if not isinstance(node, ast.If):
            continue
        names = {n.id for n in ast.walk(node.test) if isinstance(n, ast.Name)}
        if names & {"avg", "av", "sred", "mean"} and any(
            isinstance(stmt, ast.AugAssign) and isinstance(stmt.target, ast.Name)
            and stmt.target.id in {"count", "kol", "k"} for stmt in node.body
        ):
            return True
    return False


HANDLERS = {
    "ege5-logic-table": _ege5_logic,
    "ege5-boolean-condition": _ege5_logic,
    "ege5-interval": _ege5_logic,
    "ege5-three-condition": _ege5_logic,
    "sum-two": _sum_two,
    "sum-1-n": _sum_1_n,
    "leap-year": _leap_year,
    "max-three": _max_three,
    "even-odd": _even_odd,
    "last-digit": _last_digit,
    "abs-diff": _abs_diff,
    "school-grade": _school_grade,
    "repeat-string": _repeat_string,
    "min-of-n": _min_of_n,
    "power-of-two": _power_of_two,
    "count-even": _count_even,
    "digit-sum": _digit_sum,
    "linear-search": _linear_search,
    "factorial": _factorial,
    "reverse-digits": _reverse_digits,
    "count-vowels": _count_vowels,
    "palindrome": _palindrome,
    "fizz-count": _fizz_count,
    "gcd-two": _gcd_two,
    "to-binary": _to_binary,
    "unique-count": _unique_count,
    "prefix-sum": _prefix_sum,
    "second-max": _second_max,
    "pair-sum": _pair_sum,
    "sum-until-zero": _sum_until_zero,
    "product-until-zero": _product_until_zero,
    "divisors-from-two": _divisors_from_two,
    "keep-evens": _keep_evens,
    "prime-factors": _prime_factors,
    "all-divisors": _all_divisors,
    "ege17-1": _ege_range,
    "ege17-2": _ege_range,
    "ege17-243": _ege_file,
    "ege17-271": _ege_file,
    "ege17-272": _ege_file,
    "ege17-274": _ege_file,
    "ege17-204": _ege_file,
    "ege17-205": _ege_file,
    "ege17-257": _ege_file,
}
