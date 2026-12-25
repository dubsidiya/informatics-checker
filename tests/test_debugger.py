import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from checker.debugger import DebugPool


def values(rows):
    return {row["name"]: row["value"] for row in rows}


class DebugTests(unittest.TestCase):
    def setUp(self):
        self.pool = DebugPool()
        self.addCleanup(self.pool.close)
        self.token = ""

    def command(self, action, **data):
        result = self.pool.handle(dict(data, action=action, session=self.token), "alice")
        self.assertTrue(result["ok"], result.get("detail"))
        self.token = result["session"]
        return result

    def start(self, code, **data):
        return self.command("start", code=code, **data)

    def test_in_out_and_stack(self):
        self.assertEqual(self.start("def f(x):\n return x*2\nn=7\nv=f(n)\nprint(v)")["line"], 1)
        self.assertEqual(self.command("next")["line"], 3)
        self.assertEqual(self.command("next")["line"], 4)
        s = self.command("step")
        self.assertEqual([(r["name"], r["line"]) for r in s["frames"]], [("f", 2), ("<module>", 4)])
        self.assertEqual(values(s["frames"][0]["locals"]), {"x": "7"})
        self.assertEqual(values(s["globals"]), {"n": "7"})
        result = self.command("out")
        self.assertEqual(result["line"], 5)
        self.assertEqual(result["returned"]["value"], "14")
        done = self.command("continue")
        self.assertEqual(done["stdout"], "14\n")
        self.assertEqual(values(done["globals"])["v"], "14")
        self.assertFalse(self.pool.sessions)

    def test_recursive_calls_keep_their_own_watch_history(self):
        opts = {"points": [{"line": 2}], "watches": ["n", "len(a)"]}
        result = self.start("def f(n, a):\n a.append(n)\n if n: f(n-1, a)\n return n\n"
                            "x=[]\nf(2, x)\nprint(x)", **opts)
        seen = []
        for n in (2, 1, 0):
            ids = [frame["id"] for frame in result["frames"]]
            self.assertEqual(len(ids), len(set(ids)))
            if seen:
                self.assertEqual(ids[1:], seen)
            seen = ids
            inspected = self.command("inspect", **opts)
            self.assertEqual(inspected["frames"], result["frames"])
            for i, frame in enumerate(result["frames"][:-1]):
                self.assertEqual(values(frame["watches"]), {"n": str(n + i), "len(a)": str(2 - n)})
            result = self.command("continue", **opts)
        self.assertEqual(result["stdout"], "[2, 1, 0]\n")
        self.assertEqual(result["frames"][0]["id"], seen[-1])

    def test_sibling_calls_are_distinct_even_at_the_same_depth(self):
        opts = {"points": [{"line": 2}]}
        result = self.start("def f(n):\n return n\nfor i in range(10): f(i)", **opts)
        module = result["frames"][1]["id"]
        calls = set()
        for _ in range(10):
            self.assertEqual(result["frames"][1]["id"], module)
            calls.add(result["frames"][0]["id"])
            result = self.command("continue", **opts)
        self.assertEqual(len(calls), 10)
        self.assertEqual(result["status"], "done")

    def test_step_over_and_run_to_cursor(self):
        self.start("def f():\n return 3\nx=f()\nprint(x)")
        self.assertEqual(self.command("cursor", line=3)["line"], 3)
        self.assertEqual(self.command("next")["line"], 4)

    def test_conditional_and_repeated_breakpoint(self):
        bp = [{"line": 2, "condition": "i >= 2"}]
        s = self.start("for i in range(4):\n print(i)", points=bp)
        self.assertEqual(s["stdout"], "0\n1\n")
        s = self.command("continue", points=bp)
        self.assertEqual(values(s["globals"]), {"i": "3"})
        self.assertEqual(self.command("continue")["status"], "done")

    def test_ready_before_first_breakpoint(self):
        points = [{"line": 2}]
        result = self.start("x=2\nprint(x)", prepare=True, points=points)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["steps"], 0)
        self.assertEqual(self.command("continue", points=points)["line"], 2)

    def test_watches_never_evaluate_calls(self):
        self.start("x=[1, 2]\nprint(x)")
        s = self.command("next")
        w = ["len(x)", "x[-1] + x[0]", "x.clear()", "x.__class__", "missing"]
        view = self.command("inspect", watches=w)
        self.assertEqual(view["steps"], s["steps"])
        self.assertEqual([r["value"] for r in view["frames"][0]["watches"]],
                         ["2", "3", "недоступно", "недоступно", "недоступно"])
        self.assertEqual(self.command("continue")["stdout"], "[1, 2]\n")

    def test_unbound_local_does_not_inherit_the_value_of_a_global(self):
        opts = {"watches": ["n", "base"]}
        result = self.start("n=9\nbase=2\ndef f():\n n=4\n return n+base\nprint(f())",
                            points=[{"line": 4}], **opts)
        local, outer = result["frames"]
        self.assertEqual(values(local["watches"]), {"n": "недоступно", "base": "2"})
        self.assertEqual(values(outer["watches"])["n"], "9")
        self.assertEqual(values(self.command("next", **opts)["frames"][0]["watches"])["n"], "4")
        self.assertEqual(self.command("continue")["stdout"], "6\n")

    def test_step_out_distinguishes_failure_from_a_none_return(self):
        point = [{"line": 2}]
        failing = "def f():\n return 1/0\n"
        self.start(failing + "f()", points=point)
        result = self.command("out")
        self.assertEqual(result["status"], "error")
        self.assertNotIn("returned", result)
        self.start(failing + "try:\n f()\nexcept ZeroDivisionError:\n print('ok')", points=point)
        result = self.command("out")
        self.assertEqual(result["status"], "paused")
        self.assertNotIn("returned", result)
        self.assertEqual(self.command("continue")["stdout"], "ok\n")
        self.start("def f():\n return None\nf()", points=point)
        self.assertEqual(self.command("out")["returned"]["value"], "None")

    def test_step_out_does_not_show_yield_as_a_function_return(self):
        self.start("def f():\n yield 5\nfor x in f():\n print(x)", points=[{"line": 2}])
        result = self.command("out")
        self.assertNotIn("returned", result)
        self.assertEqual(self.command("continue")["stdout"], "5\n")

    def test_empty_sets_are_distinct_from_dictionaries(self):
        self.start("a={}\nb=set()\nc=frozenset()\nd=frozenset({1})\nprint(a,b,c,d)")
        result = self.command("continue")
        snapshot = values(result["globals"])
        self.assertEqual(snapshot, {"a": "{}", "b": "set()", "c": "frozenset()", "d": "frozenset({1})"})
        self.assertEqual(" ".join(snapshot.values()), result["stdout"].strip())

    def test_prompt_and_preloaded_input(self):
        self.start("a=input()\nb=input('b? ')\nprint(a+b)", stdin="один")
        self.assertEqual(self.command("continue")["status"], "input")
        self.assertEqual(self.command("inspect")["stdout"], "b? ")
        s = self.command("input", value="два")
        self.assertEqual(s["status"], "done")
        self.assertEqual(s["stdout"], "b? два\nодиндва\n")

    def test_prepared_breakpoint_preserves_multiline_input_until_exhausted(self):
        opts = {"points": [{"line": 3}]}
        source = "first=input()\nblank=input()\nlast=input()\nmore=input('Ещё? ')\nprint(first,blank,last,more)"
        self.assertEqual(self.start(source, prepare=True, stdin="ёж\r\n\r\n73", **opts)["status"], "ready")
        paused = self.command("continue", **opts)
        self.assertEqual((paused["status"], paused["line"]), ("paused", 3))
        self.assertEqual(values(paused["globals"]), {"first": "'ёж'", "blank": "''"})
        waiting = self.command("continue", **opts)
        self.assertEqual((waiting["status"], waiting["line"]), ("input", 4))
        self.assertEqual(values(waiting["globals"])["last"], "'73'")
        self.assertEqual(self.command("input", value="да")["stdout"], "Ещё? да\nёж  73 да\n")

    def test_upload_and_no_host_paths(self):
        self.start("print(open('x.txt').read())", filename="../../_launcher.py", file="ok")
        self.assertEqual(self.command("continue")["stdout"], "ok\n")
        result = self.pool.handle({"action": "start", "code": "open('abc')", "files": ["xyz"]}, "alice")
        self.assertFalse(result["ok"])

    def test_error_frames(self):
        self.start("def f(n):\n return 1/n\nf(0)")
        error = self.command("continue")
        self.assertEqual(error["status"], "error")
        self.assertEqual(error["line"], 2)
        self.assertEqual([f["line"] for f in error["frames"]], [2, 3])
        self.assertIn("ZeroDivisionError", error["detail"])

    def test_ownership_stop_cleanup(self):
        self.start("print(1)")
        s = self.pool.sessions[self.token]
        path = Path(s.work.name)
        for action in ("next", "stop"):
            self.pool.handle({"action": action, "session": self.token}, "bob")
        self.assertTrue(path.exists())
        self.assertEqual(self.command("next")["status"], "done")
        self.assertIsNotNone(s.proc.poll())
        self.assertFalse(path.exists())

    def test_invalid_requests(self):
        for data in ({"code": "x ="}, {"code": "import os"}, {"code": "x" * 80001},
                     {"code": "x=1", "points": [None]}, {"code": "x=1", "watches": ["a"]*11}):
            self.assertFalse(self.pool.handle(dict(data, action="start"), "alice")["ok"])
        self.assertFalse(self.pool.sessions)

    def test_slot_pressure_keeps_the_same_stack_and_does_not_consume_input(self):
        opts = {"points": [{"line": 3}], "watches": ["a"]}
        self.start("a=7\nprint(a)\nb=input('Число? ')\nprint(a+int(b))", prepare=True, **opts)
        proc = self.pool.sessions[self.token].proc

        def blocked(action, **extra):
            cmd = dict(extra, action=action, session=self.token, **opts)
            with patch.object(self.pool.slots, "acquire", return_value=False):
                result = self.pool.handle(cmd, "alice")
            self.assertFalse(result["ok"])
            self.assertTrue(result["not_started"])
            active = self.pool.sessions[self.token]
            self.assertFalse(active.busy)
            self.assertIsNotNone(active.expiry)
            self.assertIs(active.proc, proc)
            self.assertIsNone(proc.poll())

        blocked("continue")
        paused = self.command("continue", **opts)
        self.assertEqual(paused["line"], 3)
        blocked("next")
        blocked("inspect")
        self.assertEqual(self.command("inspect", **opts), paused)
        self.assertEqual(self.command("next", **opts)["status"], "input")
        blocked("input", value="12")
        waiting = self.command("inspect", **opts)
        self.assertEqual((waiting["status"], waiting["stdout"]), ("input", "7\nЧисло? "))
        resumed = self.command("input", value="13", **opts)
        self.assertEqual((resumed["status"], resumed["line"]), ("paused", 4))
        self.assertEqual(self.command("continue")["stdout"], "7\nЧисло? 13\n20\n")
        self.assertFalse(self.pool.sessions)

    def test_blocked_start_and_cancelled_or_expired_step_release_their_slots(self):
        with patch.object(self.pool.slots, "acquire", return_value=False):
            result = self.pool.handle({"action": "start", "code": "x=1"}, "alice")
        self.assertTrue(result["not_started"])
        self.assertFalse(self.pool.sessions)
        self.start("a=1\nprint(a)")
        command = {"action": "next", "session": self.token}

        def stop_while_queued(timeout):
            self.pool.stop(self.token, "alice")
            return False

        with patch.object(self.pool.slots, "acquire", side_effect=stop_while_queued):
            stopped = self.pool.handle(command, "alice")
        self.assertFalse(stopped.get("not_started"))
        self.assertFalse(self.pool.sessions)
        self.start("print(1)")
        self.pool.idle = 0.1
        with patch.object(self.pool.slots, "acquire", return_value=False):
            blocked = self.pool.handle(dict(command, session=self.token), "alice")
        self.assertTrue(blocked["not_started"])
        time.sleep(0.3)
        self.assertFalse(self.pool.sessions)

    def test_class_start_can_wait_for_a_short_burst_without_adding_workers(self):
        payload = {"action": "start", "code": "print(1)", "prepare": True}
        with patch.object(self.pool, "slots") as slots:
            slots.acquire.side_effect = [False, True]
            started = self.pool.handle(payload, "student:one")
            self.assertEqual(started.get("status"), "ready", started)
            self.assertEqual(slots.acquire.call_args.kwargs["timeout"], 1.5)
            slots.release.assert_called_once_with()
        for owner, request in [("guest:local", payload),
                               ("student:one", {"action": "continue", "session": started["session"]})]:
            with patch.object(self.pool, "slots") as slots:
                slots.acquire.return_value = False
                busy = self.pool.handle(request, owner)
                self.assertTrue(busy["not_started"])
                self.assertEqual(slots.acquire.call_args.kwargs["timeout"], 0.8)
                slots.release.assert_not_called()
        self.assertEqual(list(self.pool.sessions), [started["session"]])

    def test_timeout_idle_and_capacity(self):
        self.pool.capacity = 1
        self.pool.idle = 0.15
        self.start("print(1)")
        self.assertFalse(self.pool.handle({"action": "start", "code": "y=1"}, "bob")["ok"])
        time.sleep(0.35)
        self.assertFalse(self.pool.sessions)
        self.start("while True:\n pass")
        self.pool.timeout = 0.15
        self.assertFalse(self.pool.handle({"action": "continue", "session": self.token}, "alice")["ok"])
        self.assertFalse(self.pool.sessions)

    def test_pause_then_stop_running_loop(self):
        self.start("i=0\nwhile True:\n i+=1")
        for action in ("pause", "stop"):
            result = {}
            payload = {"action": "continue", "session": self.token}
            worker = threading.Thread(target=lambda: result.update(self.pool.handle(payload, "alice")))
            worker.start()
            for _ in range(100):
                if self.pool.sessions[self.token].busy:
                    break
                time.sleep(0.01)
            time.sleep(0.05)
            self.pool.handle(dict(payload, action=action), "alice")
            worker.join(timeout=2)
            self.assertFalse(worker.is_alive())
            if action == "pause":
                self.assertEqual(result["status"], "paused")
                self.assertGreater(int(values(result["globals"])["i"]), 0)
        self.assertFalse(self.pool.sessions)

    def test_recursive_values_and_print_limits(self):
        self.start("a=[]\na.append(a)\nprint('x'*20000)")
        result = self.command("continue")
        self.assertEqual(result["status"], "error")
        self.assertIn("OverflowError", result["detail"])
        self.assertLess(len(values(result["globals"])["a"]), 40)
