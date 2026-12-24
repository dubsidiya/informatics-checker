"""Concrete, task-specific tutor guidance without leaking a reference solution."""
from __future__ import annotations

import ast
import re
from typing import Any

from checker.facts import extract_facts
from checker.lecture_method import lecture_gap
from checker.mentor_topics import topic_guide
from checker.models import Problem
from checker.solutions import solution_source
from checker.topics import topic_brief


def problem_guide(problem: Problem) -> dict[str, Any]:
    if g := problem.guide:
        steps = [g.start, problem.fast_path, g.plan, problem.self_check]
        return {
            "read": g.start,
            "state": g.plan,
            "work": problem.fast_path if problem.topic == "ЕГЭ 19–21" else g.plan,
            "print": problem.output_format,
            "example": problem.self_check,
            "traps": problem.pitfall,
            "idea_steps": [f"{i}. {step}" for i, step in enumerate(steps, 1)],
            "fast_path": problem.fast_path,
            "topic": g.method,
        }
    source = solution_source(problem.id) or ""
    facts = _solution_facts(source)
    read = _read_step(problem, facts)
    state = _state_step(problem, facts)
    work = _work_step(problem, facts)
    if not problem.archived and set(problem.tags) & {
        "ege1", "ege3", "ege4", "ege5", "ege11", "turing", "ege13", "ege15", "ege6", "ege9", "ege14", "ege17", "ege18",
        "ege19", "ege20", "ege21", "ege22", "ege24", "ege25", "ege26", "ege27",
    }:
        steps = topic_brief(problem.topic)["steps"]
        state, work = steps[0], " ".join(steps[1:])
    if not problem.archived and problem.topic == "ЕГЭ 19–21":
        work = problem.fast_path
    printed = _print_step(problem, facts)
    example = _example_walk(problem, facts)
    traps = _traps(problem)
    idea_steps = [
        f"1. {read}",
        f"2. {state}",
        f"3. {work}",
        f"4. {printed}",
    ]
    return {
        "read": read,
        "state": state,
        "work": work,
        "print": printed,
        "example": example,
        "traps": traps,
        "idea_steps": idea_steps,
        "fast_path": _clean_fast_path(problem.fast_path or ""),
        "topic": _topic_nudge(problem),
    }


def start_reply(problem: Problem) -> str:
    if problem.guide:
        return problem.guide.start
    guide = problem_guide(problem)
    return (
        "С чего начать прямо сейчас:\n"
        f"1. {guide['read']}\n"
        f"2. {guide['state']}\n"
        f"3. Пока не печатай ответ. Сначала добейся, чтобы программа правильно получила данные этой задачи."
    )


def read_reply(problem: Problem) -> str:
    if problem.guide:
        return "\n\n".join([problem.guide.start, problem.pitfall, problem.output_format])
    guide = problem_guide(problem)
    traps = guide["traps"] or "Не печатай лишних слов и не оставляй числа текстом, если дальше нужна арифметика."
    return (
        "Разбор условия по шагам, без готового кода.\n"
        f"Что приходит: {problem.input_format or guide['read']}\n"
        f"Что должно появиться: {problem.output_format or guide['print']}\n"
        f"На что смотреть: {traps}\n"
        f"{guide['example']}"
    )


def idea_reply(problem: Problem) -> str:
    guide = problem_guide(problem)
    if problem.guide:
        return "\n".join(guide["idea_steps"])
    lines = ["Алгоритм именно этой задачи, его нужно перевести в Python самому:"]
    lines.extend(guide["idea_steps"])
    if guide["fast_path"]:
        lines.append("Короткий путь: " + guide["fast_path"])
    lines.append(guide["example"])
    return "\n".join(lines)


def hint_reply(problem: Problem, level: int) -> str:
    if problem.guide:
        steps = idea_steps(problem)
        return steps[max(0, min(level, len(steps)) - 1)]["text"]
    guide = problem_guide(problem)
    if level <= 1:
        return (
            "Главный приём этой задачи: "
            + (guide["fast_path"] or guide["work"])
            + "\n"
            + guide["example"]
        )
    if level == 2:
        return (
            "Что завести в программе:\n"
            f"- {guide['read']}\n"
            f"- {guide['state']}\n"
            f"- {guide['work']}"
        )
    if level == 3:
        return "Чеклист перед следующей проверкой:\n" + "\n".join(guide["idea_steps"])
    return (
        "Разбор на открытом примере, без готовой программы.\n"
        + guide["example"]
        + "\nПройди этот пример руками по шагам алгоритма и сравни свой черновик с тем, что должна напечатать программа."
    )


def idea_steps(problem: Problem) -> list[dict[str, str]]:
    if g := problem.guide:
        return [
            {"title": "Как прочитать данные", "text": g.start},
            {"title": "Главная идея", "text": problem.fast_path},
            {"title": "Как продолжить", "text": g.plan},
            {"title": "Проверь себя", "text": problem.self_check},
        ]
    guide = problem_guide(problem)
    trap = guide["traps"] or "Сверь формат печати с условием."
    return [
        {"title": "Как прочитать данные", "text": guide["read"]},
        {"title": "Главная идея", "text": guide["fast_path"] or guide["work"]},
        {"title": "План алгоритма", "text": " ".join(guide["idea_steps"])},
        {"title": "Ошибки и проверка", "text": trap + " " + guide["example"]},
    ]


def code_discrepancy(problem: Problem, code: str) -> str:
    guide = problem_guide(problem)
    source = code or ""
    if not source.strip():
        return "В редакторе пока нет кода. " + guide["read"]
    try:
        facts = extract_facts(source)
    except Exception:
        facts = None
    if problem.guide:
        if _data_files(problem) and facts and not facts.has_open:
            return guide["read"]
        if facts and not facts.has_print:
            return "Проверь, где программа выводит результат. " + problem.output_format
        if re.fullmatch(r"print\([+-]?\d+\)", re.sub(r"\s+", "", source)):
            return "Пока программа выводит только число. " + problem.fast_path
        return problem.self_check
    outline = _solution_facts(solution_source(problem.id) or "")
    if (outline.get("reads_file") or _data_files(problem)) and (facts is None or not facts.has_open):
        name = _file_name(problem)
        return (
            f"Данные этой задачи лежат в файле{(' ' + name) if name else ''}, а программа его не открывает. "
            "Сначала прочитай файл, и только потом считай ответ."
        )
    if outline.get("reads_input") and facts is not None and not facts.has_input and "print" in source:
        return (
            "Программа печатает ответ, но не читает вход этой задачи. "
            + guide["read"]
        )
    if outline.get("needs_int") and facts is not None and facts.has_input and not facts.has_int:
        return (
            "Ввод прочитан как текст, а дальше нужны числа. "
            "Преврати прочитанное в int до сложения, сравнения или цикла."
        )
    if outline.get("until_zero") and "while" not in source:
        return (
            "Числа идут до нуля, а в коде нет цикла while. "
            "Читай очередное число, пока оно не равно 0, и только потом печатай накопленный ответ."
        )
    if outline.get("uses_loop") and facts is not None and not facts.has_loop and outline.get("reads_input"):
        return (
            "Для этой задачи нужен цикл, а в текущем коде его нет. "
            + guide["work"]
        )
    gap = None
    try:
        gap = lecture_gap(problem, source)
    except Exception:
        gap = None
    if gap:
        title, why, _how = gap
        return f"{title}. {why} Исправь именно этот шаг и снова нажми «Проверить»."
    compact = re.sub(r"\s+", "", source)
    if not outline.get("reads_input") and re.fullmatch(r"print\([+-]?\d+\)", compact):
        return (
            "Сейчас программа печатает готовое число и не выполняет алгоритм задачи. "
            + guide["work"]
        )
    if "print" in source and outline.get("print_hint"):
        return (
            "Проверь последний шаг: " + guide["print"] + " "
            "Если печать уже такая, сравни условие цикла или if с тем, что просит задача."
        )
    return (
        "Сверь программу с планом задачи. Следующий шаг: "
        + guide["work"]
    )


def _solution_facts(source: str) -> dict[str, Any]:
    facts: dict[str, Any] = {
        "reads_input": "input(" in source,
        "reads_file": "open(" in source,
        "needs_int": bool(re.search(r"\bint\s*\(", source)),
        "uses_split": ".split(" in source,
        "until_zero": bool(re.search(r"while .*(!=|<>)\s*0", source)),
        "uses_loop": bool(re.search(r"\b(for|while)\b", source)),
        "uses_mod": "%" in source,
        "starts_zero": bool(re.search(r"=\s*0\b", source)),
        "starts_one": bool(re.search(r"=\s*1\b", source)),
        "uses_max": "max(" in source,
        "uses_min": "min(" in source,
        "uses_product": "product(" in source,
        "uses_permutations": "permutations(" in source,
        "print_hint": "print(" in source,
    }
    if not source.strip():
        return facts
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return facts
    facts["input_calls"] = sum(
        1 for node in ast.walk(tree) if isinstance(node, ast.Call) and _call_name(node) == "input"
    )
    facts["has_range"] = any(
        isinstance(node, ast.Call) and _call_name(node) == "range" for node in ast.walk(tree)
    )
    return facts


def _read_step(problem: Problem, facts: dict[str, Any]) -> str:
    name = _file_name(problem)
    text = (problem.input_format or "").lower()
    statement = problem.statement or ""
    if facts.get("reads_file") or _data_files(problem):
        shown = name or "файл задачи"
        return (
            f"Открой приложенный файл {shown} и прочитай его целиком или построчно. "
            "Клавиатурный input() здесь не подходит: данные уже лежат в файле."
        )
    if "ввода нет" in text or (not facts.get("reads_input") and not facts.get("reads_file")):
        return (
            "С клавиатуры ничего читать не нужно. "
            "Перенеси данные из условия в программу: формулу, границы, алфавит, таблицу или список — то, что дано именно в этой задаче."
        )
    if facts.get("until_zero") or ("пока не" in statement.lower() and "0" in statement):
        return (
            "Прочитай первое число через int(input()). "
            "Дальше читай следующее число в цикле, пока не встретишь 0."
        )
    if "одной строке" in text and ("два" in text or "несколько" in text or "числ" in text):
        return (
            "Прочитай одну строку, раздели её по пробелам и преврати каждую часть в целое число. "
            "Для двух чисел удобно сразу получить две переменные."
        )
    if facts.get("input_calls", 0) >= 2 and not facts.get("uses_split"):
        return "Читай числа по одному: каждое значение — отдельный int(input()), в том порядке, как сказано во вводе."
    if facts.get("needs_int") or facts.get("reads_input"):
        return "Прочитай вход и сразу преврати его в целое число через int(input()). Текст для арифметики не подходит."
    return "Собери входные данные в переменные до любых вычислений."


def _state_step(problem: Problem, facts: dict[str, Any]) -> str:
    tags = set(problem.tags)
    statement = (problem.statement or "").lower()
    if facts.get("until_zero"):
        start = "1" if "произвед" in statement else "0"
        what = "произведение" if start == "1" else "сумму"
        noun = "произведения" if start == "1" else "суммы"
        return f"Заведи накопитель: переменную для {noun} со стартовым значением {start}. Ноль в накопитель не входит."
    if "ege24" in tags:
        return "Заведи две величины: длину текущей подходящей цепочки и лучший ответ. В начале обе равны нулю."
    if "ege2" in tags:
        return "Запиши логическую функцию из условия и отдельно храни порядок столбцов, который сейчас проверяешь."
    if "ege8" in tags:
        return "Заведи алфавит и длину слова из условия. Считай номер или количество, а не печатай само слово, если условие просит число."
    if "ege5" in tags:
        return "Сохрани прочитанное число и отдельно собери логическое условие из текста задачи."
    if "ege17" in tags or "closed_range" in tags:
        return "Заведи счётчик подходящих чисел и отдельно минимум или максимум среди них, если условие просит две величины."
    if _asks_divisors(statement):
        return "Заведи список, куда будешь складывать найденные делители. Единицу туда не клади."
    if "1 до" in statement and "сумм" in statement:
        return "Заведи сумму с нуля и число N. Либо копи сумму в цикле, либо сразу посчитай её формулой."
    if problem.id == "sum-two" or ("два" in statement and "сумм" in statement):
        return "Сохрани оба прочитанных числа в две переменные. Ответ — их сумма, отдельные счётчики не нужны."
    if facts.get("starts_zero") and facts.get("uses_loop"):
        return "Заведи накопитель с нуля: счётчик или сумму. Обновляй его только когда очередной элемент подходит."
    if facts.get("uses_max") or facts.get("uses_min"):
        return "Заведи переменную для лучшего найденного значения и обновляй её только когда новый кандидат лучше."
    return "Заведи переменные ровно под те величины, которые нужно посчитать: исходные данные и будущий ответ."


def _work_step(problem: Problem, facts: dict[str, Any]) -> str:
    tags = set(problem.tags)
    statement = problem.statement or ""
    if facts.get("until_zero"):
        return (
            "Пока число не ноль, обновляй накопитель этим числом и сразу читай следующее. "
            "Когда пришёл 0, цикл заканчивается."
        )
    if "сумм" in statement.lower() and "1 до" in statement.lower():
        return (
            "Нужно сложить все целые от 1 до N включительно. "
            "Либо пройди эти числа циклом и прибавляй каждое, либо используй формулу суммы подряд идущих чисел. Правая граница N должна войти."
        )
    if "ege17" in tags or "closed_range" in tags:
        return (
            "Пройди все числа нужного отрезка или файла. "
            "Для каждого проверь условие задачи целиком: нужные делители и запрещённые делители. Подходящее число учти в счётчике и в минимуме или максимуме."
        )
    if "ege24" in tags:
        return (
            "Иди по символам слева направо. Если символ продолжает нужную цепочку, увеличь текущую длину, иначе начни цепочку заново. "
            "После каждого символа обнови лучшую длину."
        )
    if "ege8" in tags:
        tool = "product, если буквы можно повторять" if facts.get("uses_product") or "повтор" in statement.lower() else "перебор всех слов нужной длины"
        return (
            f"Собери все слова по правилам условия через {tool}. "
            "Дальше либо посчитай подходящие слова, либо найди номер нужного слова в получившемся порядке."
        )
    if "ege2" in tags:
        return (
            "Перебери варианты пустых клеток и порядок столбцов. "
            "Оставь только тот порядок, при котором строки фрагмента дают нужные значения функции и не повторяются."
        )
    if _asks_divisors(statement.lower()):
        return (
            "Перебери кандидаты начиная с 2. "
            "Если исходное число делится на кандидата без остатка, кандидат подходит. Единицу не бери, само число возьми."
        )
    if "ege5" in tags or ("делится" in statement.lower() and "выведи 1" in statement.lower()):
        return "Проверь условие задачи для прочитанного числа. Если оно выполняется, ответ 1, иначе 0. True и False печатать нельзя."
    if facts.get("has_range"):
        return "Запусти цикл по нужному диапазону из условия и на каждом шаге обновляй ответ. Проверь, входит ли правая граница."
    if facts.get("uses_mod"):
        return "Проверяй делимость через остаток от деления. Несколько условий соединяй так, как сказано в задаче: все сразу или хотя бы одно."
    if "сумм" in statement.lower():
        return "Посчитай нужную сумму из уже прочитанных данных и больше ничего с этими числами не делай."
    brief = topic_brief(problem.topic or "")
    steps = brief.get("steps") or []
    if steps:
        return str(steps[min(1, len(steps) - 1)])
    return "Посчитай величину из условия одним понятным проходом и не смешивай отбор чисел с печатью ответа."


def _print_step(problem: Problem, facts: dict[str, Any]) -> str:
    text = problem.output_format or "Напечатай только ответ, без поясняющих слов."
    extra = ""
    if "два" in text.lower() or "two_int_out" in problem.tags:
        extra = " Если нужны две величины, печатай их в том порядке, который указан в условии."
    if re.search(r"\b1 (или|либо) 0\b", text):
        extra = " Печатай именно 1 или 0."
    return f"В конце напечатай результат так: {text}{extra}"


def _example_walk(problem: Problem, facts: dict[str, Any]) -> str:
    if not problem.examples:
        return "Открытого примера ввода-вывода нет. Проверь алгоритм на самых маленьких данных из условия и сверь формат печати."
    sample = problem.examples[0]
    stdin = (sample.stdin or "").strip() or "без отдельного ввода"
    stdout = (sample.stdout or "").strip()
    walk = _manual_trace(problem, facts, stdin, stdout)
    return (
        f"Открытый пример: вход «{_one_line(stdin)}». {walk} "
        f"Программа должна напечатать «{_one_line(stdout)}»."
    )


def _manual_trace(problem: Problem, facts: dict[str, Any], stdin: str, stdout: str) -> str:
    parts = [line.strip() for line in stdin.splitlines() if line.strip()]
    if problem.id == "sum-two" and parts:
        nums = parts[0].split()
        if len(nums) >= 2:
            return f"Бери числа {nums[0]} и {nums[1]}, складывай их и больше ничего не печатай."
    if problem.id == "sum-1-n" and parts:
        return f"Для N = {parts[0]} сложи все числа от 1 до {parts[0]} включительно."
    if facts.get("until_zero") and parts:
        shown = ", ".join(parts[:6])
        return f"Иди по числам {shown}: каждое ненулевое меняет накопитель, на нуле остановись."
    if _asks_divisors((problem.statement or "").lower()) and parts:
        return f"Для x = {parts[0]} выпиши делители от 2 до самого числа и печатай их по одному в строке."
    if "ege5" in problem.tags and parts:
        return f"Подставь X = {parts[0]} в условие делимости из задачи и реши, получится 1 или 0."
    if parts:
        return "Подставь эти входные данные в свой план и проговори, какая величина меняется на каждом шаге."
    if "ege17" in problem.tags:
        return "Возьми левую границу отрезка из условия и проверь на ней все требования делимости. Так видно, что попадает в счётчик."
    if "ege8" in problem.tags:
        return "Выпиши первые несколько слов в том порядке, который задан условием, и проверь, как считается номер."
    if "ege2" in problem.tags:
        return "Возьми одну строку фрагмента таблицы и проверь, какие порядки столбцов дают указанное значение функции."
    return "Прогони план на данных из условия и следи только за величиной, которую просят найти."


def _traps(problem: Problem) -> str:
    items = []
    for item in (problem.mistake_hints or [])[:2]:
        title = str(item.get("title") or "").strip()
        detail = str(item.get("detail") or "").strip()
        if title or detail:
            items.append(f"{title}: {detail}".strip(": "))
    brief = topic_brief(problem.topic or "")
    watch = str(brief.get("watch") or "").strip()
    if watch:
        items.append(watch)
    return " ".join(items)


def _topic_nudge(problem: Problem) -> str:
    text = topic_guide(problem)
    if not text:
        return ""
    lines = []
    for line in text.splitlines():
        if "look" in line or "instead" in line or "Не пиши решение" in line:
            continue
        if line.startswith("Правила этого номера") or line.startswith("Короткие правила"):
            continue
        lines.append(line.strip())
    return " ".join(line for line in lines if line)[:400]


def _clean_fast_path(text: str) -> str:
    cleaned = re.sub(r"`[^`]+`", "", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if "вложенный перебор одним проходом" in cleaned:
        return ""
    return cleaned


def _data_files(problem: Problem) -> list[str]:
    return problem.data_files


def _file_name(problem: Problem) -> str:
    files = _data_files(problem)
    if not files:
        return ""
    return files[0].rsplit("/", 1)[-1]


def _asks_divisors(statement: str) -> bool:
    text = statement.lower()
    return bool(re.search(r"\bделител", text))


def _call_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _one_line(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())[:80]
