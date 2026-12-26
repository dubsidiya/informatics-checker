"""Live debugger, embedded in the isolated Python launcher, never run in the HTTP process."""
import ast
import builtins
import dis
import io
import itertools
import json
import operator
import os
import runpy
import sys
import types
from functools import lru_cache
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network


IP_ADDRESSES = (IPv4Address, IPv6Address)
IP_NETWORKS = (IPv4Network, IPv6Network)
NETWORK_FIELDS = {"network_address", "broadcast_address", "netmask", "hostmask", "prefixlen", "num_addresses", "version"}
ADDRESS_FIELDS = {"packed", "compressed", "exploded", "version"}


def network_snapshot(net):
    # Indexing a network or reading its broadcast address populates cached
    # properties. Only the debugger's copy should acquire those properties.
    kind = type(net)
    if kind not in IP_NETWORKS:
        raise ValueError
    address, prefix = net.network_address, net.prefixlen
    if type(address) not in IP_ADDRESSES or type(prefix) is not int:
        raise ValueError
    return kind((int(address), prefix))


def ip_text(value):
    if type(value) in IP_NETWORKS:
        return str(network_snapshot(value))
    if type(value) in IP_ADDRESSES:
        return str(value)
    raise ValueError


class Console(io.StringIO):
    def write(self, text):
        if self.tell() + len(text) > 16000:
            raise OverflowError("Вывод превысил 16 000 символов.")
        return super().write(text)


def preview(value, depth=0):
    """Bound even recursive values. Avoid calling user-defined repr while paused."""
    kind = type(value)
    if kind in IP_ADDRESSES or kind in IP_NETWORKS:
        try:
            return ip_text(value)[:160]
        except Exception:
            return f"<{kind.__name__}>"
    if kind in (str, bytes):
        return repr(value[:160]) + ("…" if len(value) > 160 else "")
    if kind is int and value.bit_length() > 1024:
        return f"<int, {value.bit_length()} бит>"
    if kind in (int, float, bool, complex, range, type(None)):
        return repr(value)
    if kind in (list, tuple, dict, set, frozenset):
        if depth >= 2:
            return f"<{kind.__name__}, {len(value)}>"
        if kind in (set, frozenset) and not value:
            return kind.__name__ + "()"
        left, right = {list: "[]", tuple: "()"}.get(kind, "{}")
        if kind is frozenset:
            left, right = "frozenset({", "})"
        if kind is dict:
            parts = [preview(k, depth+1) + ": " + preview(v, depth+1)
                     for k, v in itertools.islice(value.items(), 8)]
        else:
            parts = [preview(v, depth+1) for v in itertools.islice(value, 8)]
        if len(value) > 8:
            parts.append(f"… +{len(value)-8}")
        body = ", ".join(parts) + ("," if kind is tuple and len(value) == 1 else "")
        return left + body[:220] + ("…" if len(body) > 220 else "") + right
    return f"<{kind.__name__}>"


OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
       ast.Mod: operator.mod, ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
       ast.BitAnd: operator.and_, ast.BitOr: operator.or_, ast.BitXor: operator.xor,
       ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.Gt: operator.gt,
       ast.LtE: operator.le, ast.GtE: operator.ge}
# Exact built-in bool participates in arithmetic like an int in Python.
NUMBERS = (int, float, bool)
SCALARS = NUMBERS + (str, type(None))
CONTAINERS = (bytes, list, tuple, range, dict, set, frozenset)
BINARY_FORMATS = {"b"} | {f"0{width}b" for width in range(1, 129)}
MAX_WINDOW = 256


class WindowLimit(ValueError):
    pass


def small_number(value):
    return type(value) is float or (type(value) in (int, bool) and value.bit_length() <= 1024)


def aggregate(name, items):
    # Only materialised sequences of plain numbers. Reading a generator would
    # advance the student's loop, and overloaded comparisons may change state.
    if type(items) not in (list, tuple):
        raise ValueError
    if len(items) > MAX_WINDOW:
        raise WindowLimit
    if not all(small_number(item) for item in items):
        raise ValueError
    if name == "sum":
        return sum(items)
    return min(items) if name == "min" else max(items)


def binary_text(value, spec):
    # Never use an arbitrary format string or call a pupil's __format__.
    if type(value) in IP_ADDRESSES and type(spec) is str and spec == "b":
        return format(int(value), "032b" if type(value) is IPv4Address else "0128b")
    if (type(value) is int and value.bit_length() <= 1024 and type(spec) is str
            and len(spec) <= 5 and spec in BINARY_FORMATS):
        return format(value, spec)
    raise ValueError


def truth(value):
    if type(value) in SCALARS or type(value) in CONTAINERS:
        return bool(value)
    raise ValueError


def compare(a, op, b):
    if isinstance(op, (ast.Is, ast.IsNot)):
        if a is None or b is None or type(a) is bool or type(b) is bool:
            return (a is b) != isinstance(op, ast.IsNot)
        raise ValueError
    if isinstance(op, (ast.In, ast.NotIn)):
        if type(a) in IP_ADDRESSES and type(b) in IP_NETWORKS:
            return (a in network_snapshot(b)) != isinstance(op, ast.NotIn)
        if (type(a) is str and type(b) is str) or (type(a) is int and type(b) is range):
            return (a in b) != isinstance(op, ast.NotIn)
        raise ValueError
    if type(a) in SCALARS and type(b) in SCALARS:
        return OPS[type(op)](a, b)
    if type(a) in IP_ADDRESSES and type(b) in IP_ADDRESSES:
        return OPS[type(op)](a, b)
    if type(a) in IP_NETWORKS and type(b) in IP_NETWORKS:
        return OPS[type(op)](network_snapshot(a), network_snapshot(b))
    raise ValueError


@lru_cache(maxsize=64)
def expression(text):
    return ast.parse(text, mode="eval").body


def evaluate(text, frame):
    """Read-only subset. Never dispatch watch calls or arbitrary attributes to pupil objects."""
    code = frame.f_code

    def local(name):
        return name in code.co_varnames or name in code.co_cellvars or name in code.co_freevars

    def read(node):
        if isinstance(node, ast.Name) and not node.id.startswith("__"):
            if node.id in frame.f_locals:
                return frame.f_locals[node.id]
            if local(node.id) or node.id not in frame.f_globals:
                # An unbound local must not fall through to a global of the same name.
                raise NameError
            return frame.f_globals[node.id]
        if isinstance(node, ast.Constant) and type(node.value) in SCALARS:
            return node.value
        if isinstance(node, ast.JoinedStr) and len(node.values) == 1:
            part = node.values[0]
            if isinstance(part, ast.FormattedValue) and part.conversion == -1 and part.format_spec:
                parts = part.format_spec.values
                if len(parts) == 1 and isinstance(parts[0], ast.Constant):
                    return binary_text(read(part.value), parts[0].value)
            raise ValueError
        if isinstance(node, ast.Attribute):
            value = read(node.value)
            if type(value) in IP_NETWORKS and node.attr in NETWORK_FIELDS:
                return getattr(network_snapshot(value), node.attr)
            if type(value) in IP_ADDRESSES and node.attr in ADDRESS_FIELDS:
                return getattr(value, node.attr)
            raise ValueError
        if isinstance(node, ast.Subscript):
            seq = read(node.value)
            if isinstance(node.slice, ast.Slice) and type(seq) in (str, bytes, list, tuple):
                parts = [read(n) if n else None for n in (node.slice.lower, node.slice.upper, node.slice.step)]
                if all(n is None or type(n) is int for n in parts):
                    span = slice(*parts)
                    size = len(range(*span.indices(len(seq))))
                    if type(seq) in (list, tuple) and size > MAX_WINDOW:
                        raise WindowLimit
                    if size <= 16000:
                        return seq[span]
                raise ValueError
            key = read(node.slice)
            if type(seq) in IP_NETWORKS and type(key) is int:
                return network_snapshot(seq)[key]
            if type(seq) in (str, bytes, list, tuple, range, dict) and type(key) in SCALARS:
                return seq[key]
        if isinstance(node, ast.Call) and not node.keywords:
            if isinstance(node.func, ast.Name):
                name = node.func.id
                if name in frame.f_locals or local(name) or name in frame.f_globals:
                    raise ValueError
                if name == "format" and len(node.args) == 2:
                    return binary_text(read(node.args[0]), read(node.args[1]))
                if name == "int" and len(node.args) == 2:
                    digits, base = map(read, node.args)
                    if type(digits) is str and len(digits) <= 128 and type(base) is int and 2 <= base <= 36:
                        return int(digits, base)
                    raise ValueError
                if name in ("min", "max") and len(node.args) >= 2:
                    return aggregate(name, [read(arg) for arg in node.args])
                if len(node.args) != 1:
                    raise ValueError
                value = read(node.args[0])
                kind = type(value)
                if name in ("min", "max", "sum"):
                    return aggregate(name, value)
                if name == "abs" and small_number(value):
                    return abs(value)
                if name == "len" and (kind is str or kind in CONTAINERS):
                    return len(value)
                if name == "int" and (kind in IP_ADDRESSES or (kind is str and len(value) <= 128)
                                      or (kind in (int, bool) and value.bit_length() <= 1024)):
                    return int(value)
                if name == "str":
                    if small_number(value):
                        return str(value)
                    return ip_text(value)
                if name == "bin" and kind is int and value.bit_length() <= 1024:
                    return bin(value)
            if isinstance(node.func, ast.Attribute):
                value = read(node.func.value)
                method = node.func.attr
                if not node.args and type(value) is int and small_number(value):
                    if method == "bit_count":
                        return value.bit_count()
                    if method == "bit_length":
                        return value.bit_length()
                if method == "hex" and not node.args and type(value) is bytes and len(value) <= 80:
                    return value.hex()
                if type(value) is str and len(value) <= 160:
                    if method == "zfill" and len(node.args) == 1:
                        width = read(node.args[0])
                        if type(width) is int and 0 <= width <= 128:
                            return value.zfill(width)
                    if method == "replace" and len(node.args) == 2:
                        old, new = map(read, node.args)
                        if type(old) is str and type(new) is str and len(old) == 1 and len(new) <= 1:
                            return value.replace(old, new)
                    if method == "split" and len(node.args) == 1:
                        sep = read(node.args[0])
                        if type(sep) is str and len(sep) == 1:
                            return value.split(sep)
                if method == "count" and len(node.args) == 1 and type(value) is str and len(value) <= 16000:
                    target = read(node.args[0])
                    if type(target) is str:
                        return value.count(target)
            raise ValueError
        if isinstance(node, ast.BoolOp):
            # Like Python, return the actual operand and skip unnecessary reads.
            value = read(node.values[0])
            for other in node.values[1:]:
                if truth(value) == isinstance(node.op, ast.Or):
                    break
                value = read(other)
            return value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return not truth(read(node.operand))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            n = read(node.operand)
            if type(n) in NUMBERS:
                return -n
        if isinstance(node, ast.BinOp):
            a, b = read(node.left), read(node.right)
            if (type(a) in IP_ADDRESSES and type(b) is int and b.bit_length() <= 128
                    and isinstance(node.op, (ast.Add, ast.Sub))):
                return OPS[type(node.op)](a, b)
            if type(a) in NUMBERS and type(b) in NUMBERS:
                if all(type(n) is float or n.bit_length() <= 1024 for n in (a, b)):
                    if type(a) in (int, bool) and type(b) in (int, bool) and 0 <= b <= 1024:
                        if isinstance(node.op, ast.RShift):
                            return a >> b
                        if isinstance(node.op, ast.LShift) and a.bit_length() + b <= 1024:
                            return a << b
                    return OPS[type(node.op)](a, b)
        if isinstance(node, ast.Compare):
            left = read(node.left)
            for op, right_node in zip(node.ops, node.comparators):
                right = read(right_node)
                if not compare(left, op, right):
                    return False
                left = right
            return True
        raise ValueError

    return read(expression(text))


PAGE_SIZE = 20


def collection_size(value):
    kind = type(value)
    if kind is IPv4Network:
        prefix = value.prefixlen
        if type(prefix) is int and 0 <= prefix <= 32:
            return 1 << (32 - prefix)
    if kind in (list, tuple, range, dict, set, frozenset, bytes):
        # A range may be larger than Py_ssize_t or an exact JS integer.
        try:
            size = len(value)
        except OverflowError:
            return None
        return size if size < 2**53 else None
    return None


def describe(name, value):
    row = {"name": name[:120], "type": type(value).__name__[:40], "value": preview(value)[:300]}
    size = collection_size(value)
    if size is not None and len(name) <= 120:
        row["size"] = size
    return row


def entries(value, start, stop):
    # Never look up a dictionary by key here. Hashing or comparing a key
    # could invoke pupil methods. Positions refer to this stop's iteration order.
    kind = type(value)
    if kind is dict:
        for key, item in itertools.islice(value.items(), start, stop):
            yield "[" + preview(key)[:96] + "]", item
    elif kind in (set, frozenset):
        for i, item in enumerate(itertools.islice(value, start, stop), start):
            yield "#" + str(i), item
    else:
        if kind is IPv4Network:
            value = network_snapshot(value)
        for i in range(start, stop):
            yield f"[{i}]", value[i]


def collection_page(view, value):
    trail = []
    for index in view["path"]:
        if index >= (collection_size(value) or 0):
            return None
        label, value = next(entries(value, index, index + 1))
        trail.append(label)
    size = collection_size(value)
    if size is None:
        return None
    start = view["start"] if view["start"] < size else 0
    rows = entries(value, start, min(size, start + PAGE_SIZE))
    items = [dict(describe(label, item), index=i) for i, (label, item) in enumerate(rows, start)]
    return dict(view, start=start, size=size, limit=PAGE_SIZE, trail=trail, items=items)


WATCH_REASONS = {
    WindowLimit: f"Возьми срез до {MAX_WINDOW} элементов",
    NameError: "Имя пока не определено",
    KeyError: "Такого ключа нет",
    IndexError: "Индекс за границами",
    ZeroDivisionError: "Деление на ноль",
    SyntaxError: "Проверь запись выражения",
    TypeError: "Проверь типы значений",
}


def variables(scope, limit, describe_row):
    rows = []
    for key, value in scope.items():
        if type(key) is not str or key.startswith("__") or type(value) in (types.ModuleType, types.FunctionType):
            continue
        rows.append(describe_row(key, value))
        if len(rows) == limit:
            break
    return rows


def stack(frame):
    while frame:
        if frame.f_code.co_filename == "student.py":
            yield frame
        frame = frame.f_back


class Debugger:
    def __init__(self):
        self.reader, self.writer = sys.stdin, sys.stdout
        self.console = Console()
        self.module = None
        self.anchor = None
        self.steps = 0
        self.returned = None
        self.frame_ids = {}
        self.next_frame_id = itertools.count(1)

    def send(self, status, frame=None, detail="", lines=None):
        data = {"status": status, "stdout": self.console.getvalue()[:16000],
                "steps": self.steps, "detail": detail, "frames": []}
        if self.returned:
            data["returned"] = self.returned
        if frame:
            view = self.cmd.get("collection") if status in ("input", "paused") else None

            def describe_visible(scope, token, name, value):
                # Only expand rows already visible at this stop. A page request
                # cannot introduce an expression or reach into another frame.
                if view and view["scope"] == scope and view["frame"] == token and view["name"] == name:
                    page = collection_page(view, value)
                    if page is not None:
                        data["collection"] = page
                return describe(name, value)

            data["globals"] = variables(frame.f_globals, 60,
                                        lambda k, v: describe_visible("globals", 0, k, v))
            visible = {}
            for i, current in enumerate(itertools.islice(stack(frame), 16)):
                # Match calls across stops without retaining frames or sending memory addresses.
                token = self.frame_ids.get(id(current)) or next(self.next_frame_id)
                visible[id(current)] = token
                line = (lines or {}).get(current, current.f_lineno)
                watches = []
                for text in self.cmd["watches"]:
                    try:
                        watches.append(describe_visible("watches", token, text, evaluate(text, current)))
                    except Exception as error:
                        reason = WATCH_REASONS.get(type(error), "Проверь выражение или разбей его на части")
                        watches.append({"name": text, "type": "", "value": "недоступно", "reason": reason})
                data["frames"].append({
                    "id": token, "name": current.f_code.co_name[:100], "line": line, "watches": watches,
                    "locals": [] if current.f_locals is current.f_globals else
                    variables(current.f_locals, 40 if i == 0 else 8,
                              lambda k, v: describe_visible("locals", token, k, v)),
                })
            self.frame_ids = visible
            data["line"] = data["frames"][0]["line"]
        self.writer.buffer.write(json.dumps(data, ensure_ascii=False).encode("utf-8", "replace") + b"\n")
        self.writer.flush()

    def receive(self):
        message = json.loads(self.reader.readline())
        self.points = {p["line"]: p["condition"] for p in message["points"]}
        self.cmd = message
        return message["action"]

    def read_input(self, prompt=""):
        self.console.write(str(prompt))
        line = sys.stdin.readline()
        if line:
            return line.rstrip("\n")
        frame = next(stack(sys._getframe(1)), None)
        while True:
            self.send("input", frame)
            if self.receive() == "input":
                value = self.cmd["value"]
                self.console.write(value + "\n")
                return value

    def trace(self, frame, event, arg):
        if frame.f_code.co_filename != "student.py":
            return None
        if event == "call":
            # A new activation may reuse a previous call's storage.
            self.frame_ids.pop(id(frame), None)
            if frame.f_code.co_name == "<module>":
                self.module = frame
        if event == "return" and frame is self.anchor and self.mode == "out":
            # CPython emits "return" on an exception or a suspended generator too.
            opcode = frame.f_code.co_code[frame.f_lasti]
            if dis.opname[opcode] in ("RETURN_VALUE", "RETURN_CONST"):
                self.returned = describe(frame.f_code.co_name + "()", arg)
        if event != "line":
            return self.trace
        self.steps += 1
        line = frame.f_lineno
        stop = self.mode == "step" or (self.mode == "cursor" and line == self.target)
        if self.mode in ("next", "out"):
            stop = frame is self.anchor and self.mode == "next" or frame in self.callers
        detail = ""
        if line in self.points:
            condition = self.points[line]
            try:
                match = evaluate(condition, frame) if condition else True
                if truth(match):
                    stop, detail = True, "Точка останова"
            except Exception:
                stop, detail = True, "Проверь условие точки останова"
        if self.steps % 512 == 0 and os.path.exists(".pause"):
            os.unlink(".pause")
            stop = True
        if stop:
            while True:
                self.send("paused", frame, detail)
                action = self.receive()
                if action != "inspect":
                    break
            self.returned = None
            self.anchor = frame
            self.callers = set(stack(frame.f_back))
            self.mode, self.target = action, self.cmd["line"]
        return self.trace

    def run(self):
        self.receive()
        # A prepared start is followed by a continue command. Only the
        # original start carries the pupil's preloaded input.
        stdin = self.cmd["stdin"]
        # Give the UI a token before a long run to the first breakpoint, so
        # pause and stop already work while the first continue is in flight.
        if self.cmd["prepare"]:
            self.send("ready")
            self.receive()
        self.mode = "continue" if self.points else "step"
        sys.stdin = sys.__stdin__ = io.StringIO(stdin)
        sys.stdout = sys.__stdout__ = sys.stderr = sys.__stderr__ = self.console
        builtins.input = self.read_input
        sys.settrace(self.trace)
        try:
            runpy.run_path("student.py", run_name="__main__")
        except BaseException as exc:
            sys.settrace(None)
            tb, frame, lines = exc.__traceback__, None, {}
            while tb:
                if tb.tb_frame.f_code.co_filename == "student.py":
                    frame = tb.tb_frame
                    lines[frame] = tb.tb_lineno
                tb = tb.tb_next
            if isinstance(exc, SystemExit) and exc.code in (None, 0):
                self.send("done", self.module)
            else:
                self.send("error", frame, f"{type(exc).__name__}: {str(exc)[:500]}", lines)
        else:
            sys.settrace(None)
            self.send("done", self.module)
