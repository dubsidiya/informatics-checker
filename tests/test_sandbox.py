# -*- coding: utf-8 -*-
import os
import unittest

os.environ.setdefault("CHECKER_ENV", "test")
os.environ.setdefault("CHECKER_RUNNER", "local")

from checker.grade import grade_solution
from checker.problems import all_problems, get_problem
from checker.safety import find_forbidden
from checker.sandbox import run_playground, run_student
from tests.test_grade import SOLUTIONS


class SandboxTests(unittest.TestCase):
    def test_timeout_kills_the_student_process(self):
        result = run_student("while True:\n    pass\n", "", timeout=0.4)
        self.assertTrue(result.timed_out)
        self.assertEqual(result.error_type, "TimeoutError")

    def test_cancel_stops_a_running_program(self):
        import time

        started = time.perf_counter()
        result = run_playground("while True:\n    pass\n", "", timeout=8, cancel=lambda: True)
        self.assertLess(time.perf_counter() - started, 2)
        self.assertFalse(result.timed_out)
        self.assertEqual(result.error_type, "Cancelled")

    def test_a_print_flood_is_stopped_before_it_fills_memory(self):
        import time

        started = time.perf_counter()
        result = run_playground("while True:\n    print('x' * 10000)\n", "", timeout=8)
        self.assertLess(time.perf_counter() - started, 5)
        self.assertLess(len(result.stdout), 300_000)
        self.assertEqual(result.error_type, "OutputLimit")

    def test_file_task_rejects_a_foreign_path(self):
        result = run_student(
            "print(open('/etc/passwd').read()[:20])\n",
            "",
            timeout=2,
            files=["ege24/long-c-1.txt"],
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("ABCCC", result.stdout)
        self.assertNotIn("root", result.stdout)

    def test_file_task_rejects_write_mode(self):
        result = run_student(
            "open('24.txt', 'x')\n",
            "",
            timeout=2,
            files=["ege24/long-c-1.txt"],
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PermissionError", result.stderr)

    def test_two_attached_files_keep_separate_names(self):
        files = ["ege24/long-c-1.txt", "ege17/17-271.txt"]
        both = run_student(
            "a = open('long-c-1.txt').read(4)\n"
            "b = open('17-271.txt').read(4)\n"
            "print(a)\n"
            "print(b)\n",
            "",
            timeout=2,
            files=files,
        )
        self.assertEqual(both.returncode, 0, both.stderr)
        lines = [line for line in both.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 2)
        self.assertNotEqual(lines[0], lines[1])
        wrong = run_student(
            "print(open('missing.txt').read(4))\n",
            "",
            timeout=2,
            files=files,
        )
        self.assertNotEqual(wrong.returncode, 0)
        self.assertIn("FileNotFoundError", wrong.stderr)
        self.assertNotIn(lines[0], wrong.stdout)

    def test_ege24_alias_and_real_name_both_open(self):
        problem = next(item for item in all_problems() if item.topic == "ЕГЭ 24" and len(item.files) == 1)
        source = SOLUTIONS[problem.id]
        real = problem.files[0].rsplit("/", 1)[-1]
        self.assertIn(real, source)
        aliased = source.replace(real, "24.txt")
        self.assertNotEqual(source, aliased)
        self.assertEqual(grade_solution(problem, source).status, "ok")
        self.assertEqual(grade_solution(problem, aliased).status, "ok")

    def test_wrong_topic_alias_does_not_open_ege24(self):
        problem = next(item for item in all_problems() if item.topic == "ЕГЭ 24" and len(item.files) == 1)
        result = grade_solution(problem, "print(open('17.txt').read())\n")
        self.assertEqual(result.status, "fail")

    def test_io_import_is_forbidden_even_with_a_file(self):
        blocked = find_forbidden("import io\nprint(io.open('24.txt').read())\n", allow_open=True)
        self.assertIsNotNone(blocked)

    def test_indirect_builtin_escape_is_forbidden(self):
        for source in (
            "print(globals()['__builtins__']['open']('/etc/passwd').read())\n",
            "print(getattr(object, '__subclasses__'))\n",
            "print(__builtins__.__dict__['eval']('2+2'))\n",
        ):
            self.assertIsNotNone(find_forbidden(source), source)

    def test_harmless_text_is_not_blocked(self):
        self.assertIsNone(find_forbidden("print('open')\n"))

    def test_io_and_builtins_aliases_cannot_escape_the_fixture(self):
        # io.open used to stay the real opener inside the launcher, so a task
        # that allows open() could read /etc/passwd through io.open.
        for source in (
            "import io\nprint(io.open('/etc/passwd').read(20))\n",
            "import builtins as b\nprint(b.open('/etc/passwd').read(20))\n",
        ):
            result = run_playground(source, "", "input.txt", "fixture-ok", timeout=2)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "fixture-ok", source)
            file_result = run_student(source, "", timeout=2, files=["ege24/long-c-1.txt"])
            self.assertEqual(file_result.returncode, 0, file_result.stderr)
            self.assertNotIn("root", file_result.stdout)
            self.assertIn("ABCCC", file_result.stdout)

    def test_sys_import_is_allowed_for_stdin_and_recursion(self):
        self.assertIsNone(find_forbidden("import sys\nsys.setrecursionlimit(2000)\nprint(sys.stdin.read())\n"))
        self.assertIsNotNone(find_forbidden("import sys\nprint(sys.modules)\n"))
        result = run_playground(
            "import sys\nsys.setrecursionlimit(1500)\nprint(sys.getrecursionlimit())\nprint(sys.stdin.read())\n",
            "привет",
            timeout=2,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = [line for line in result.stdout.splitlines() if line]
        self.assertEqual(lines, ["1500", "привет"])

    def test_stdlib_imports_that_read_sys_modules_still_work(self):
        result = run_playground(
            "import json, re, string\nprint(json.dumps({'ok': 1}))\nprint(re.sub('a', 'b', 'a'))\nprint(string.digits[:3])\n",
            "",
            timeout=2,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('"ok"', result.stdout)
        self.assertIn("b", result.stdout)
        self.assertIn("012", result.stdout)

    def test_student_still_cannot_read_sys_modules_or_path(self):
        for source in (
            "import sys\nprint(sys.modules)\n",
            "import sys\nprint(getattr(sys, 'modules'))\n",
            "import sys\nprint(sys.path)\n",
            "import sys\nprint(sys.__dict__)\n",
        ):
            result = run_playground(source, "", timeout=2)
            self.assertNotEqual(result.returncode, 0, source)
            self.assertIn("AttributeError", result.stderr, source)
            self.assertNotIn("sandbox", result.stdout.lower())

    def test_sys_cannot_reach_the_real_open(self):
        result = run_playground(
            "import sys\nprint(sys.modules['builtins'].open('/etc/passwd').read(20))\n",
            "",
            timeout=2,
        )
        self.assertNotIn("root", result.stdout)
        file_result = run_student(
            "import sys\nprint(sys.modules['os'].listdir('/'))\n",
            "",
            timeout=2,
            files=["ege24/long-c-1.txt"],
        )
        self.assertNotIn("root", file_result.stdout)
        self.assertNotIn("etc", file_result.stdout)

    def test_io_aliases_with_open_are_rejected_by_the_ast_gate(self):
        self.assertIsNotNone(find_forbidden("import io as x\nprint(x.open('24.txt').read())\n", allow_open=True))
        self.assertIsNotNone(find_forbidden("import builtins\nbuiltins.open('/etc/passwd')\n", allow_open=True))
        self.assertIsNone(find_forbidden("import math\nimport itertools\n", allow_open=True))

    def test_playground_cannot_read_the_working_directory(self):
        # The student process must not inherit the checker's cwd: otherwise a
        # plain relative open() would read a file from the project directory.
        import tempfile

        secret = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, dir=".", encoding="utf-8")
        secret.write("SECRET_MARKER")
        secret.close()
        name = os.path.basename(secret.name)
        cwd = os.getcwd()
        try:
            os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
            result = run_student(f"print(open({name!r}).read())\n", "", timeout=2)
            self.assertNotIn("SECRET_MARKER", result.stdout)
        finally:
            os.chdir(cwd)
            os.unlink(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", name))

    def test_playground_reads_only_uploaded_file(self):
        result = run_playground(
            "print(open('anything.txt').read().strip())\n",
            "",
            "input.txt",
            "hello",
            timeout=2,
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), "hello")

    def test_playground_cannot_write_uploaded_file(self):
        result = run_playground(
            "open('input.txt', 'w').write('bad')\n",
            "",
            "input.txt",
            "hello",
            timeout=2,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PermissionError", result.stderr)

    def test_playground_can_read_empty_uploaded_file(self):
        result = run_playground(
            "print(repr(open('empty.txt').read()))\n",
            "",
            "empty.txt",
            "",
            timeout=2,
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), "''")


if __name__ == "__main__":
    unittest.main()
