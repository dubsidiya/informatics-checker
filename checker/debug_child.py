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


class Console(io.StringIO):
    def write(self, text):
        if self.tell() + len(text) > 16000:
            raise OverflowError("Вывод превысил 16 000 символов.")
        return super().write(text)


def preview(value, depth=0):
    """Bound even recursive values. Avoid calling user-defined repr while paused."""
    kind = type(value)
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
       ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.Gt: operator.gt,
       ast.LtE: operator.le, ast.GtE: operator.ge}
SCALARS = (int, float, bool, str, type(None))


@lru_cache(maxsize=64)
def expression(text):
    return ast.parse(text, mode="eval").body


def evaluate(text, frame):
    """Read-only subset for watches and conditional breakpoints. No eval or attribute access."""
    def read(node):
        if isinstance(node, ast.Name) and not node.id.startswith("__"):
            if node.id in frame.f_locals:
                return frame.f_locals[node.id]
            code = frame.f_code
            if node.id in code.co_varnames or node.id in code.co_cellvars or node.id in code.co_freevars:
                # The local or enclosing binding exists, but has no value at this stop.
                raise ValueError
            return frame.f_globals[node.id]
        if isinstance(node, ast.Constant) and type(node.value) in SCALARS:
            return node.value
        if isinstance(node, ast.Subscript):
            seq, key = read(node.value), read(node.slice)
            if type(seq) in (str, bytes, list, tuple, range, dict) and type(key) in SCALARS:
                return seq[key]
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "len"
                and len(node.args) == 1 and not node.keywords):
            seq = read(node.args[0])
            if type(seq) in (str, bytes, list, tuple, range, dict, set, frozenset):
                return len(seq)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            n = read(node.operand)
            if type(n) in (int, float):
                return -n
        if isinstance(node, ast.BinOp):
            a, b = read(node.left), read(node.right)
            if type(a) in (int, float) and type(b) in (int, float):
                if all(type(n) is float or n.bit_length() <= 1024 for n in (a, b)):
                    return OPS[type(node.op)](a, b)
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            a, b = read(node.left), read(node.comparators[0])
            if type(a) in SCALARS and type(b) in SCALARS:
                return OPS[type(node.ops[0])](a, b)
        raise ValueError

    return read(expression(text))


def describe(name, value):
    return {"name": name[:120], "type": type(value).__name__[:40], "value": preview(value)[:300]}


def variables(scope, limit):
    rows = []
    for key, value in scope.items():
        if type(key) is not str or key.startswith("__") or type(value) in (types.ModuleType, types.FunctionType):
            continue
        rows.append(describe(key, value))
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
            data["globals"] = variables(frame.f_globals, 60)
            visible = {}
            for i, current in enumerate(itertools.islice(stack(frame), 16)):
                # Match calls across stops without retaining frames or sending memory addresses.
                token = self.frame_ids.get(id(current)) or next(self.next_frame_id)
                visible[id(current)] = token
                line = (lines or {}).get(current, current.f_lineno)
                watches = []
                for text in self.cmd["watches"]:
                    try:
                        watches.append(describe(text, evaluate(text, current)))
                    except Exception:
                        watches.append({"name": text, "type": "", "value": "недоступно"})
                data["frames"].append({
                    "id": token, "name": current.f_code.co_name[:100], "line": line, "watches": watches,
                    "locals": [] if current.f_locals is current.f_globals else
                    variables(current.f_locals, 40 if i == 0 else 8),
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
                if type(match) not in SCALARS:
                    raise ValueError
                if match:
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
