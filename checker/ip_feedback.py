"""Short, fixed explanations of common ipaddress mistakes in task 13."""
from __future__ import annotations

import ast
import re

from checker.models import Explanation, GradeResult, Problem, TestResult

_NETWORK = {"ip_network", "IPv4Network"}
_ADDRESS = {"ip_address", "IPv4Address"}
_PROPERTIES = {"netmask", "hostmask", "network_address", "broadcast_address", "prefixlen", "num_addresses"}


def _constructors(tree: ast.Module):
    """Recognize wildcard imports, renamed constructors and module aliases conservatively."""
    modules, names, shadowed = set(), {}, set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(a.asname or a.name for a in node.names if a.name == "ipaddress")
        elif isinstance(node, ast.ImportFrom) and node.module == "ipaddress":
            for item in node.names:
                if item.name == "*":
                    names.update({k: k for k in _NETWORK | _ADDRESS})
                elif item.name in _NETWORK | _ADDRESS:
                    names[item.asname or item.name] = item.name
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            shadowed.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            shadowed.add(node.id)
        elif isinstance(node, ast.arg):
            shadowed.add(node.arg)
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call):
            continue
        fn = call.func
        if isinstance(fn, ast.Name) and fn.id in names and fn.id not in shadowed:
            yield call, names[fn.id]
        elif (isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name)
              and fn.value.id in modules and fn.value.id not in shadowed and fn.attr in _NETWORK | _ADDRESS):
            yield call, fn.attr


def _mask_argument(call: ast.Call) -> bool:
    # A bool (including False) is a valid second argument. Don't infer the
    # value of a variable or evaluate expressions from a submission.
    if len(call.args) != 2 or not isinstance(call.args[1], ast.Constant):
        return False
    value = call.args[1].value
    if type(value) is int:
        return 2 <= value <= 32
    return isinstance(value, str) and bool(re.fullmatch(r"(?:\d{1,3}\.){3}\d{1,3}|/?\d{1,2}", value))


def _runtime(test: TestResult, calls: list, tree: ast.Module):
    kind, message, line = test.error_type, test.error or "", test.error_line
    here = [(call, fn) for call, fn in calls if call.lineno <= line <= call.end_lineno]
    network = any(fn in _NETWORK for _, fn in here)
    address = any(fn in _ADDRESS for _, fn in here)
    # Error strings may include input or arbitrary text. Only select fixed
    # explanations. Never echo the original error, its operands or a result.
    if network and kind == "ValueError" and message.endswith(" has host bits set"):
        return (
            "Указан адрес узла",
            "В режиме strict=True нужен адрес сети. У него все биты узла равны нулю.",
            "Если дан адрес компьютера и нужна его сеть, добавь strict=False в вызов. "
            "Если в условии уже дан адрес сети, сначала сверь его и маску.",
            "Какие биты адреса должны обнулиться при наложении маски?",
        )
    if network and kind == "NameError" and any(
        kw.arg == "strict" and isinstance(kw.value, ast.Name) and kw.value.id in {"true", "false"}
        and message.startswith(f"name '{kw.value.id}' is not defined")
        for call, fn in here if fn in _NETWORK for kw in call.keywords
    ):
        return (
            "Проверь регистр в значении strict",
            "Python считает слова false и true именами переменных.",
            "Логические значения пишутся с заглавной буквы, False или True. Кавычки не нужны.",
            "Тебе нужно проверить адрес сети или найти сеть по адресу узла?",
        )
    if network and kind == "TypeError" and "unexpected keyword argument" in message and (
        "ip_network()" in message or "IPv4Network." in message
    ):
        return (
            "Проверь название аргумента",
            "У функции создания сети есть аргументы address и strict. Отдельного аргумента для маски нет.",
            "Передай адрес и маску вместе через косую черту. Если указываешь режим проверки, напиши strict без опечаток.",
            "Какие имена аргументов показывает редактор внутри скобок?",
        )
    invalid = kind == "ValueError" and "does not appear to be an IPv4 or IPv6" in message
    if address and (invalid or kind == "AddressValueError") and "/" in message:
        return (
            "В функции адреса указана маска",
            "ip_address и IPv4Address принимают один адрес без маски.",
            "Для отдельного узла оставь только IP. Если нужна сеть, используй ip_network с адресом и маской.",
            "Дальше по коду тебе нужен один адрес или целая сеть?",
        )
    if network and ((kind == "NetmaskValueError" and "." in message)
                    or (invalid and re.search(r"/[^/']*\.", message))):
        return (
            "Проверь маску IPv4",
            "В двоичной записи маски сети единицы идут подряд слева, а оставшиеся биты равны нулю.",
            "Переведи каждый октет маски в восемь бит и соедини их. Сверь маску с условием.",
            "Есть ли единица после первого нуля?",
        )
    if network and (kind == "NetmaskValueError" or (invalid and "/" in message)):
        return (
            "Проверь адрес и префикс IPv4",
            "После косой черты можно указать длину префикса от 0 до 32 или маску из четырёх октетов.",
            "Проверь обе части по отдельности. В адресе нужны четыре числа от 0 до 255 через точки. "
            "Между адресом и маской поставь одну косую черту без пробелов.",
            "Какую строку фактически получает функция?",
        )
    if (network or address) and (invalid or kind == "AddressValueError"):
        return (
            "Проверь запись IPv4-адреса",
            "В IPv4-адресе четыре десятичных числа от 0 до 255, разделённые точками.",
            "Посмотри значение перед вызовом. Проверь число частей, лишние пробелы и ведущие нули.",
            "Все четыре октета попадают в допустимый диапазон?",
        )
    if kind == "TypeError" and "object of type 'IPv4Network' has no len()" in message:
        return (
            "У сети нет длины для len()",
            "Объект сети можно перебирать в цикле, но len() для него не определена.",
            "Количество адресов хранится в свойстве num_addresses. Для этого не нужно создавать список из всей сети.",
            "В задаче нужны все адреса сети или только те, которые удовлетворяют условию?",
        )
    if kind == "TypeError" and "'IPv4Address' object cannot be interpreted as an integer" in message:
        if any(isinstance(c, ast.Call) and c.lineno == line and isinstance(c.func, ast.Name)
               and c.func.id == "bin" for c in ast.walk(tree)):
            return (
                "Для bin() нужно целое число",
                "При обходе сети ты получаешь объект IPv4Address. Его можно перевести в целое число.",
                "Сначала преобразуй адрес с помощью int(), затем передай полученное число в bin().",
                "Важны ли в задаче ведущие нули? Сколько бит в полном IPv4-адресе?",
            )
    if kind == "TypeError" and message in {"'IPv4Address' object is not callable", "'int' object is not callable"}:
        if any(isinstance(c, ast.Call) and c.lineno == line and isinstance(c.func, ast.Attribute)
               and c.func.attr in _PROPERTIES for c in ast.walk(tree)):
            return (
                "После свойства стоят лишние скобки",
                "Свойство сети уже содержит значение. Круглые скобки пытаются вызвать его как функцию.",
                "Обратись к свойству без скобок. Проверь тип полученного значения в отладчике.",
                "Что редактор показывает рядом с именем, свойство или метод?",
            )
    if kind == "AttributeError" and "'IPv4Network' object has no attribute" in message:
        return (
            "У сети нет такого свойства или метода",
            "Проверь имя после точки. У объекта сети и у отдельного адреса разные свойства.",
            "Нажми Ctrl+Пробел после точки и сверь написание имени. Например, маска записывается как netmask.",
            "Какой объект стоит перед точкой?",
        )
    return None


def ip_feedback(problem: Problem, result: GradeResult, source: str) -> Explanation | None:
    if "ege13" not in problem.tags or result.status != "fail" or "ipaddress" not in source:
        return None
    if problem.files or any(t.stdin or t.file for t in problem.tests):
        return None
    first = next((t for t in result.tests if t.verdict != "OK"), None)
    if first is None or first.verdict not in {"RE", "WA"}:
        return None
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return None
    calls = list(_constructors(tree))
    if not calls:
        return None
    if first.verdict == "WA":
        wrong = next((call for call, fn in calls if fn in _NETWORK and _mask_argument(call)), None)
        if wrong is None:
            return None
        line = wrong.lineno
        advice = (
            "Проверь второй аргумент сети",
            "Второй аргумент задаёт режим strict. Маска, переданная на этом месте, не задаёт размер сети.",
            "Соедини адрес и маску через косую черту в одной строке или передай их парой как первый аргумент.",
            "Совпадает ли свойство prefixlen с длиной префикса из условия?",
        )
    else:
        line = first.error_line
        if not line:
            return None
        advice = _runtime(first, calls, tree)
        if not advice:
            return None
    title, why, how, question = advice
    return Explanation(
        headline=title, what=f"{title} на строке {line}.", why=why, how=how, line=line,
        kind="runtime" if first.verdict == "RE" else "logic", action="ip_help",
        thought=why, question=question, self_check=question,
    )
