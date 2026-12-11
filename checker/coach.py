from __future__ import annotations

"""Turn a technical verdict into one small teacher-like intervention.

This is deliberately rule based: it only makes claims supported by the code,
the verdict and the task tags.  A helpful coach must not pretend to read a
student's mind or disclose a hidden test answer.
"""

from checker.facts import extract_facts, extract_outcome, range_error_supported
from checker.models import GradeResult, Problem
import re


def add_coach_turn(problem: Problem, result: GradeResult, source: str) -> GradeResult:
    exp = result.explanation
    if not exp:
        return result

    if result.status == "ok":
        exp.thought = "Ты выбрал рабочий путь и довёл его до корректного результата."
        exp.question = "Какой шаг в этом решении делает больше работы, чем нужно по условию?"
        exp.self_check = "Перед следующей задачей назови сложность своего главного цикла и один крайний случай, который ты проверил."
        return result

    facts = extract_facts(source)
    outcome = extract_outcome(result.tests) if result.tests else None
    hint = result.hints[0] if result.hints else None
    title = (hint.title if hint else "").lower()
    error_type = outcome.first.error_type if outcome else ""
    tags = set(problem.tags)

    if result.status == "syntax":
        thought, question, check = _syntax_turn(result, source)
    else:
        thought, question, check = _turn(title, error_type, facts, tags, outcome, problem)
    exp.thought = thought
    exp.question = question
    exp.self_check = check
    return result


def _syntax_turn(result: GradeResult, source: str) -> tuple[str, str, str]:
    line = result.syntax.line if result.syntax else None
    where = f" в строке {line}" if line else " в начале программы"
    message = (result.syntax.explanation if result.syntax else "").lower()
    if "двоеточ" in message:
        return (
            f"Похоже, ты хотел начать блок команд{where}: Python уже понял условие, но не увидел границу блока.",
            "Какие команды должны выполняться внутри этого if, for, while или def?",
            "Поставь `:` в конце строки и сделай отступ у команд блока, затем снова запусти проверку.",
        )
    if "отступ" in message:
        return (
            f"Похоже, ты хотел объединить соседние команды в один блок, но их отступы{where} говорят Python обратное.",
            "Какие строки должны выполняться внутри одного блока?",
            "Выровняй команды одного блока четырьмя пробелами и проверь, что вложенный блок отступает ещё на четыре.",
        )
    if "скоб" in message or "кавыч" in message:
        return (
            f"Похоже, ты начал выражение или текст, но не закрыл его{where}.",
            "Для каждой открытой скобки или кавычки есть закрывающая пара?",
            "Проверь строку слева направо: закрой скобку или кавычку, не меняя остальную идею решения.",
        )
    return (
        f"Похоже, общая идея уже намечена, но Python не смог прочитать запись{where}.",
        "Какую команду ты хотел получить в этой строке и где заканчивается её выражение?",
        "Исправь первую подсвеченную синтаксическую ошибку и только потом проверяй логику программы.",
    )


def _turn(title, error_type, facts, tags, outcome, problem) -> tuple[str, str, str]:
    evidence = _evidence(facts.source)
    err = ""
    if outcome and outcome.first:
        err = (outcome.first.error or "").lower()
    if error_type == "NameError":
        line = _line_hint(outcome, facts.source, (r"\bprint\s*\(", r"\b[a-zA-Z_]\w*\s*[+*/=-]"))
        return (
            f"Похоже, ты считаешь, что эта переменная уже была создана{line}.",
            "Где выше по коду ей впервые присваивается значение?",
            "Прочитай код сверху вниз: каждое имя должно появиться слева от `=` до первого использования.",
        )
    if error_type == "IndexError":
        return (
            f"Похоже, ты берёшь следующий элемент, не оставив для него места в конце списка{_line_hint(outcome, facts.source, (r"\[.*[+\-]\s*1", r"\[.*\]"))}.",
            "На последнем i чему равен i + 1 и существует ли такой индекс?",
            "Для соседних пар проверь на списке из двух чисел: цикл должен выполниться ровно один раз.",
        )
    if error_type == "ValueError" and "empty" in err and ("max" in err or "min" in err or "sequence" in err):
        return (
            "Похоже, отбор на этом тесте не оставил ни одного элемента, а max/min так вызывать нельзя.",
            "Какое условие должно выполниться хотя бы для одного значения из примера?",
            "Сначала собери список, проверь что он не пустой, и только потом вызывай max или min.",
        )
    if error_type in {"TypeError", "ValueError"}:
        return (
            f"Похоже, ты работаешь с текстом как с числом или читаешь строку не в том формате{_line_hint(outcome, facts.source, (r"\binput\s*\(", r"\bmap\s*\(", r"\.split\s*\("))}.",
            "Что возвращает именно этот `input()` — одно число или строку из нескольких чисел?",
            "Поставь мысленно `print(type(переменная))`: до арифметики там должен быть `int`, а не `str`.",
        )
    if error_type == "EOFError":
        return (
            f"Похоже, программа ждёт больше строк, чем дано во вводе{_line_hint(outcome, facts.source, (r"\binput\s*\(",))}.",
            "Сколько раз вызывается input() и сколько строк показано в примере?",
            "Сверь каждый input() с отдельной строкой формата ввода; несколько чисел одной строки читают через split().",
        )
    if error_type == "ZeroDivisionError":
        return (
            f"Похоже, ты предположил, что знаменатель всегда ненулевой{_line_hint(outcome, facts.source, (r"/", r"//"))}.",
            "На каком значении знаменатель становится 0?",
            "Проверь крайний случай с нулём до деления и реши, что должна делать программа.",
        )
    if error_type == "PermissionError":
        return (
            f"Похоже, ты пытаешься создать или изменить файл, хотя данные уже готовы{_line_hint(outcome, facts.source, (r"\bopen\s*\(",))}.",
            "Нужно ли задаче записывать файл или достаточно прочитать данные?",
            "Открой файл без второго аргумента: `open('имя_файла')`.",
        )
    if error_type == "RecursionError":
        return (
            "Похоже, рекурсивный шаг не приближает вычисление к остановке или одинаковые значения считаются повторно.",
            "Для какого самого маленького n функция обязана закончиться сразу?",
            "Выпиши базовые случаи и проверь, что каждый рекурсивный вызов идёт к одному из них.",
        )
    if (
        facts.raw_input_add
        or "склеи" in title
        or "складываются строки" in title
        or "input() вернул строку" in title
        or "осталась строкой" in title
    ):
        return (
            "Похоже, введённые цифры воспринимаются как текст, а не как числа.",
            "Какой результат в Python у выражения `'2' + '3'`? А какой нужен задаче?",
            "Перед сложением, сравнением или вычитанием преобразуй ввод через int или map(int, ...).",
        )
    if "ровно одно" in title or "and требует" in title or "or пропускает" in title:
        return (
            "Похоже, «хотя бы одно» и «ровно одно» смешались.",
            "Подходит ли случай, когда истинны оба признака?",
            "Для «ровно одно» два признака должны быть разными. В конце нужен 1 или 0.",
        )
    if "стоит and" in title or "стоит or" in title or "and вместо" in title or "or вместо" in title:
        return (
            f"Похоже, слова условия «оба» и «хотя бы одно» были переведены в логическое выражение не так{_line_hint(outcome, facts.source, (r"\band\b", r"\bor\b"))}.",
            "Должен ли пройти случай, где верно только первое условие?",
            "Составь две строки истины: для and нужны оба True, для or достаточно одного True.",
        )
    if "range" in title or range_error_supported(facts, problem, outcome):
        return (
            f"Похоже, правую границу или последний индекс ты мысленно включил в range, хотя Python его исключает{_line_hint(outcome, facts.source, (r"\brange\s*\(",))}.",
            "Какое последнее число даёт твой range при маленьком примере?",
            "Подставь границу вручную: если она должна участвовать, остановка range должна быть на единицу больше.",
        )
    if "констант" in title or (
        facts.constant_prints and not facts.has_loop and not facts.has_open and not facts.has_range and not facts.has_if
    ):
        return (
            f"Похоже, ответ из примера принят за правило для всех входных данных{evidence}.",
            "Что изменится в программе, если заменить числа во вводе на другие?",
            "Убери готовый ответ из print и проследи, от каких переменных должен зависеть результат.",
        )
    if "регистр" in title:
        return (
            "Похоже, заглавные и строчные буквы сейчас считаются разными.",
            "Анна — палиндром или нет, если не трогать регистр?",
            "Приведи строку к одному регистру до сравнения.",
        )
    if "формат" in title or (outcome and outcome.format_only):
        return (
            f"Похоже, вычисление уже верное, но проверяльщик видит другой вид ответа{_line_hint(outcome, facts.source, (r"\bprint\s*\(",))}.",
            "В условии просят одно число, два числа через пробел или слово в точном регистре?",
            "Сравни свой print с образцом посимвольно: без подписей, скобок и лишних строк.",
        )
    if "ege24" in tags and facts.has_open:
        return (
            "Похоже, ты уже начал разбирать строку, но потерял правило обновления текущей цепочки.",
            "Что должно стать с текущей длиной, когда встречается неподходящий символ?",
            "Прогони код по строке из 4–5 букв и после каждой буквы запиши текущую длину и максимум.",
        )
    if "ege17" in tags and facts.has_open:
        return (
            "Похоже, общий проход по файлу есть, но одно условие отбора или величина для ответа отличается от условия.",
            "Какие два условия должна выполнять именно одна пара или число?",
            "Раздели условие на чек-лист и отметь, где каждое из них стоит в if; отдельно сверь, что считаешь и что берёшь как max/min.",
        )
    if "латинск" in title and "гласн" in title:
        return (
            "Похоже, ты ищешь гласные английского алфавита, а в условии русские буквы.",
            "Сколько гласных в слове «привет», если набор — только aeiou?",
            "Сравни букву с аеёиоуыэюя и с теми же заглавными, включая ё.",
        )
    if "последн" in title and ("цифр" in title or "//" in title):
        return (
            "Похоже, ты взял не ту часть числа: отбросил цифры или оставил только одну.",
            "Для числа 123 какая операция оставляет 3, а какая оставляет 12?",
            "Последняя цифра — остаток % 10. // 10 эту цифру как раз выкидывает.",
        )
    if "нод" in title or "евклид" in title:
        return (
            "Похоже, вместо наибольшего общего делителя взято меньшее из двух чисел.",
            "min(12, 18) и НОД(12, 18) — это одно и то же число?",
            "Пока второе число не ноль, заменяй пару остатком от деления.",
        )
    if "0b" in title or "двоичн" in title:
        return (
            "Похоже, в ответ попала служебная приставка, а не сами двоичные цифры.",
            "Что печатает bin(5) целиком и что от неё остаётся после [2:]?",
            "Отрежь 0b или собирай остатки от деления на 2 сам.",
        )
    if "перевёрнут" in title or "перевернут" in title:
        return (
            "Похоже, цифры переставлены как текст, и ведущий ноль остался в ответе.",
            "Чем строка «021» отличается от числа 21?",
            "После переворота преврати строку обратно в int.",
        )
    if "префикс" in title and "сумм" in title:
        return (
            "Похоже, напечатана одна итоговая сумма, а не сумма на каждом шаге.",
            "Для 1 2 3 4 какая последовательность получается, если запоминать сумму после каждого числа?",
            "Печатай текущую сумму на каждом шаге, через пробел.",
        )
    if "складывается" in title or ("повторяется" in title and "строк" in title):
        return (
            "Похоже, строка склеилась с числом, а не повторилась.",
            "Чем «hi» + «3» отличается от «hi» * 3?",
            "Между строкой и числом повторений поставь умножение.",
        )
    if "максимум, не минимум" in title or "минимум, не максимум" in title:
        return (
            "Похоже, перепутаны наибольшее и наименьшее.",
            "Какая функция из max и min нужна по условию?",
            "Замени вызов на ту функцию, которую просит формулировка.",
        )
    if "нечётн" in title:
        return (
            "Похоже, в счётчик попадают нечётные числа, а нужны чётные.",
            "Чему равен x % 2, если x чётное?",
            "Оставляй числа, у которых остаток от деления на 2 равен нулю.",
        )
    if "модул" in title:
        return (
            "Похоже, в ответ ушла разность со знаком, а нужен модуль.",
            "Чему равно 2 − 5 и чему равен модуль этой разности?",
            "Оберни разность в abs.",
        )
    if "уникальн" in title:
        return (
            "Похоже, посчитаны все элементы, вместе с повторами.",
            "Сколько чисел в списке 1 2 2 3 1 и сколько среди них разных?",
            "Множество set убирает повторы, len считает то, что осталось.",
        )
    if "границ" in title and "оцен" in title:
        return (
            "Похоже, один из порогов оценки сдвинут или пропущен.",
            "Какая оценка у 50 баллов: 2 или уже 3?",
            "Пройди границы 50, 70 и 90 по очереди и сравни со своим if.",
        )
    return (
        f"Похоже, общий замысел есть, но код проверяет не совсем то свойство, которое сформулировано в задаче{evidence}.",
        "Какой один маленький пример отличит твоё правило от правила из условия?",
        "Придумай крайний случай: граница, ноль, повтор или минимальный размер данных — и пройди его на бумаге до print.",
    )


def _line_hint(outcome, source: str, patterns: tuple[str, ...]) -> str:
    """Add evidence without pretending that a guessed intention is certain."""
    line = outcome.first.error_line if outcome and outcome.first.error_line else None
    if not line:
        for number, text in enumerate(source.splitlines(), 1):
            if any(re.search(pattern, text) for pattern in patterns):
                line = number
                break
    return f" — это видно в строке {line}" if line else ""


def _evidence(source: str) -> str:
    for patterns, label in (
        ((r"\bprint\s*\(\s*[-+]?\d+\s*\)" ,), "ты сразу печатаешь постоянное число"),
        ((r"\binput\s*\(",), "в коде есть чтение ввода"),
        ((r"\bfor\b", r"\bwhile\b"), "в коде есть цикл"),
        ((r"\bopen\s*\(",), "ты читаешь файл"),
    ):
        for number, text in enumerate(source.splitlines(), 1):
            if any(re.search(pattern, text) for pattern in patterns):
                return f" — по строке {number} видно, что {label}"
    return ""
