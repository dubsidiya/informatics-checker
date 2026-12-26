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

    def test_collection_pages_do_not_step_and_follow_changes(self):
        state = self.start("a=list(range(10000))\na[-1]=-8\nprint(a[-1])", points=[{"line": 2}])
        self.assertNotIn("collection", state)
        self.assertEqual(state["globals"][0]["size"], 10000)
        root = dict(scope="globals", frame=0, name="a", path=[], start=500)
        page = self.command("inspect", collection=root)
        self.assertEqual((page["steps"], page["line"]), (state["steps"], 2))
        items = page["collection"]["items"]
        self.assertEqual([x["index"] for x in items], list(range(500, 520)))
        self.assertEqual(values(items)["[519]"], "519")
        root["start"] = 9999
        self.assertEqual(values(self.command("inspect", collection=root)["collection"]["items"]), {"[9999]": "9999"})
        step = self.command("next", collection=root)
        self.assertEqual(step["line"], 3)
        self.assertEqual(values(step["collection"]["items"]), {"[9999]": "-8"})
        self.assertEqual(self.command("continue")["stdout"], "-8\n")

    def test_collection_nested_frames_and_watches(self):
        source = ("a = [(5, 6)]\ndef show(a):\n print(a[0]['x'][1])\n"
                  "show([{'x': (8, 9)}])")
        state = self.start(source, points=[{"line": 3}])
        local, main = state["frames"]
        root = dict(scope="locals", frame=local["id"], name="a", path=[0, 0], start=0)
        page = self.command("inspect", collection=root)["collection"]
        self.assertEqual(page["trail"], ["[0]", "['x']"])
        self.assertEqual(values(page["items"]), {"[0]": "8", "[1]": "9"})
        other = dict(root, scope="watches", frame=main["id"], name="a[0]", path=[])
        page = self.command("inspect", watches=["a[0]"], collection=other)["collection"]
        self.assertEqual(values(page["items"]), {"[0]": "5", "[1]": "6"})
        for missing in (other, dict(root, frame=main["id"]), dict(root, path=[5]), dict(root, name="__builtins__")):
            self.assertNotIn("collection", self.command("inspect", collection=missing))
        self.assertEqual(self.command("continue")["stdout"], "9\n")

    def test_collection_offsets_and_scope_are_checked_before_inspection(self):
        source = ("d={i*i: i for i in range(50)}\ns={12,24,36}\nf=frozenset(s)\n"
                  "b=bytes(range(40))\nr=range(3,10**12,7)\nprint(len(d))")
        state = self.pool.handle(dict(action="start", code=source, points=[{"line": 6}]), "alice", scope="paper")
        self.assertEqual(state["status"], "paused")
        root = dict(scope="globals", frame=0, name="d", path=[], start=49)
        cmd = dict(action="inspect", session=state["session"], collection=root)
        for owner, scope in (("alice", ""), ("alice", "other"), ("bob", "paper")):
            result = self.pool.handle(cmd, owner, scope=scope)
            self.assertFalse(result["ok"])
            self.assertNotIn("collection", result)

        def page(name, start):
            cmd["collection"] = dict(root, name=name, start=start)
            return self.pool.handle(cmd, "alice", scope="paper")["collection"]

        self.assertEqual(values(page("d", 49)["items"]), {"[2401]": "49"})
        for name in ("s", "f"):
            self.assertEqual({row["value"] for row in page(name, 0)["items"]}, {"12", "24", "36"})
        self.assertEqual(values(page("b", 38)["items"]), {"[38]": "38", "[39]": "39"})
        self.assertEqual(page("r", 10**11)["items"][0]["value"], "700000000003")
        self.assertEqual(page("b", 80)["start"], 0)

    def test_collection_view_is_bounded_even_for_large_networks_and_cycles(self):
        state = self.start("from ipaddress import ip_network\nnet=ip_network('0.0.0.0/0')\n"
                           "a=[]\na.append(a)\nr=range(10**80)\ns=input()\nprint(s)", points=[{"line": 6}])
        root = dict(scope="globals", frame=0, name="net", path=[], start=2**32-2)
        page = self.command("inspect", collection=root)["collection"]
        self.assertEqual(page["size"], 2**32)
        self.assertEqual([x["value"] for x in page["items"]], ["255.255.255.254", "255.255.255.255"])
        self.assertEqual(self.command("continue")["status"], "input")
        cycle = dict(root, name="a", path=[0]*6, start=0)
        waiting = self.command("inspect", collection=cycle)
        self.assertEqual(waiting["status"], "input")
        self.assertEqual(waiting["collection"]["items"][0]["size"], 1)
        for invalid in (dict(root, frame=True), dict(root, scope="unknown"), dict(root, start=-1),
                        dict(root, path=[False]), dict(root, path=[0]*7), dict(root, start=2**53)):
            reply = self.pool.handle(dict(session=self.token, action="inspect", collection=invalid), "alice")
            self.assertFalse(reply["ok"])
        self.assertEqual(self.command("input", value="abc")["stdout"], "abc\nabc\n")

    def test_collection_inspection_never_consumes_iterators_or_calls_pupil_methods(self):
        source = ("calls=[]\nclass Custom(list):\n"
                  " def __iter__(self): calls.append(1); return iter([])\n"
                  " def __getitem__(self,k): calls.append(2); return 42\n"
                  " def __len__(self): calls.append(3); return 4\n"
                  " def __repr__(self): calls.append(4); return 'custom'\n"
                  "x=Custom([2])\nit=iter(range(5))\na=[x,it]\nprint(next(it),calls)")
        state = self.start(source, points=[{"line": 10}])
        root = dict(scope="globals", frame=0, name="a", path=[], start=0)
        for var in ("x", "it"):
            self.assertNotIn("collection", self.command("inspect", collection=dict(root, name=var)))
        page = self.command("inspect", collection=root)["collection"]
        self.assertEqual(values(page["items"])["[0]"], "<Custom>")
        self.assertEqual(self.command("continue")["stdout"], "0 []\n")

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

    def test_ip_watches_and_conditional_stop_use_actual_values(self):
        source = ("from ipaddress import ip_network, ip_address\n"
                  "net = ip_network('192.0.2.6/29', strict=False)\n"
                  "ip = ip_address('192.0.2.6')\n"
                  "for addr in net:\n"
                  "    print(addr, int(addr) - int(net.network_address))")
        watches = ["net.netmask", "net.network_address", "net.broadcast_address", "net.prefixlen",
                   "net.num_addresses", "net[-1]", "addr.packed[-1]", "int(ip) - int(net.network_address)",
                   "bin(int(addr))[2:].count('1')", "int(addr).bit_count()"]
        opts = {"points": [{"line": 5, "condition": "addr.packed[-1] == 3"}], "watches": watches}
        result = self.start(source, **opts)
        self.assertEqual(result["detail"], "Точка останова")
        self.assertEqual(result["stdout"], "192.0.2.0 0\n192.0.2.1 1\n192.0.2.2 2\n")
        self.assertEqual(values(result["globals"]), {"net": "192.0.2.0/29", "ip": "192.0.2.6", "addr": "192.0.2.3"})
        self.assertEqual([row["value"] for row in result["frames"][0]["watches"]],
                         ["255.255.255.248", "192.0.2.0", "192.0.2.7", "29", "8", "192.0.2.7", "3", "6", "5", "5"])
        self.assertEqual(self.command("inspect", **opts)["frames"], result["frames"])
        final = self.command("continue", **opts)
        self.assertEqual(final["status"], "done")
        self.assertTrue(final["stdout"].endswith("192.0.2.7 7\n"))

    def test_compound_breakpoint_compares_networks_and_stops_before_print(self):
        source = ("from ipaddress import ip_network\n"
                  "na = ip_network('10.0.0.1/29', strict=False)\n"
                  "nb = ip_network('10.0.0.5/29', strict=False)\n"
                  "other = ip_network('10.0.0.0/30')\n"
                  "for addr in na:\n"
                  "    print(addr)")
        condition = "na == nb and na != other and 2 <= addr.packed[-1] < 5 and not addr.packed[-1] % 2"
        opts = {"points": [{"line": 6, "condition": condition}],
                "watches": [condition, "addr", "na == other", "nb == na != other", "na[-1] - 1", "na[0] + 1"]}
        for i in [2, 4]:
            r = self.start(source, **opts) if i == 2 else self.command("continue", **opts)
            self.assertEqual(r["detail"], "Точка останова")
            self.assertEqual(r["stdout"], "".join(f"10.0.0.{j}\n" for j in range(i)))
            self.assertEqual([w["value"] for w in r["frames"][0]["watches"]],
                             ["True", f"10.0.0.{i}", "False", "True", "10.0.0.6", "10.0.0.1"])
        self.assertEqual(self.command("continue", **opts)["status"], "done")

    def test_logical_operators_preserve_operands_and_short_circuit(self):
        source = "best = None\nn = 4\na = []\nprint(n)"
        condition = "(best is None or n < best) and not a"
        watches = ["n or missing", "0 and missing", "a and a[0]", "best is not None", "best is None",
                   "n < 3 < 1 / 0", "0 or n and 'yes'", "n > 0 and n < 7 or 1 / 0", "not n == 4", "2 <= n < 4"]
        r = self.start(source, points=[{"line": 4, "condition": condition}], watches=watches)
        self.assertEqual(r["detail"], "Точка останова")
        self.assertEqual([w["value"] for w in r["frames"][0]["watches"]],
                         ["4", "0", "[]", "False", "True", "False", "'yes'", "True", "False", "False"])
        self.assertEqual(self.command("continue")["stdout"], "4\n")

    def test_sum_of_boolean_comparisons_counts_matching_numbers_in_a_triple(self):
        source = ("triples = [(10, 20, 30), (1000, 9999, 12), (10000, 999, 9876)]\n"
                  "for a, b, c in triples:\n"
                  "    print((1000 <= a < 10000) + (1000 <= b < 10000) + (1000 <= c < 10000))")
        count = "(1000 <= a < 10000) + (1000 <= b < 10000) + (1000 <= c < 10000)"
        r = self.start(source, points=[{"line": 3, "condition": count + " == 1 and a + b + c >= 10000"}],
                       watches=[count, "int(a >= 1000)", "int(b >= 1000)", "True + True", "-(a > 0)",
                                "(a > b) * c", "True & False", "int(a)", "int(1 << 1024)"])
        self.assertEqual(r["detail"], "Точка останова")
        self.assertEqual(r["stdout"], "0\n2\n")
        self.assertEqual([w["value"] for w in r["frames"][0]["watches"]],
                         ["1", "1", "0", "2", "-1", "9876", "False", "10000", "недоступно"])
        self.assertEqual(self.command("continue")["stdout"], "0\n2\n1\n")

    def test_watch_binary_padding_and_octets_match_python(self):
        source = ("from ipaddress import ip_network\n"
                  "net = ip_network('10.0.0.0/29')\n"
                  "addr = net[2]\n"
                  "print(f'{int(addr):032b}', int(str(net.netmask).split('.')[3]))")
        watches = ["format(int(addr), '032b')", "f'{int(addr):032b}'", "f'{int(addr):032b}'.count('0')",
                   "int(str(net.netmask).split('.')[3])", "format(addr.packed[-1], '08b')",
                   "format(int(addr), '01000000000b')", "f'{2:0999999b}'", "format(1, 'f')",
                   "f'{2:{3}b}'", "int('9' * 1000000)"]
        r = self.start(source, points=[{"line": 4}], watches=watches)
        bits = "00001010000000000000000000000010"
        self.assertEqual([w["value"] for w in r["frames"][0]["watches"]],
                         [repr(bits), repr(bits), "29", "248", "'00000010'"] + ["недоступно"] * 5)
        self.assertEqual(self.command("continue")["stdout"], bits + " 248\n")

    def test_ip_text_and_bits_agree_with_the_program_at_a_conditional_stop(self):
        source = ("from ipaddress import ip_network\n"
                  "net = ip_network('10.0.0.0/29')\n"
                  "for ip in net:\n"
                  "    print(ip.packed.hex(), f'{ip:b}')")
        condition = "int(bin(int(ip))[2:].zfill(32)[-8:], 2) == 6 and f'{ip:b}'.count('1') == 4"
        watches = ["ip.packed.hex()", "ip.packed[-2:].hex()", "bin(int(ip))[2:].zfill(32)", "f'{ip:b}'",
                   "format(ip, 'b')", "str(ip).replace('.', '')", "int(f'{ip:b}'[-8:], 2)",
                   "int(ip).bit_length()", "f'{ip:b}'[:16].count('1')", "int(ip.packed.hex(), 16)"]
        result = self.start(source, points=[{"line": 4, "condition": condition}], watches=watches)
        self.assertEqual(result["detail"], "Точка останова")
        self.assertEqual(len(result["stdout"].splitlines()), 6)
        bits = "00001010000000000000000000000110"
        self.assertEqual(list(values(result["frames"][0]["watches"]).values()),
                         ["'0a000006'", "'0006'"] + [repr(bits)] * 3 + ["'10006'", "6", "28", "2", "167772166"])
        self.assertEqual(self.command("continue")["stdout"].splitlines()[6], "0a000006 " + bits)

    def test_triple_observations_do_not_advance_the_loop_or_change_the_list(self):
        source = ("a = [1, -137, 54, 1002, -8]\n"
                  "for i in range(len(a)-2):\n"
                  "    print(sum(a[i:i+3]))\n"
                  "print(a)")
        opts = {"points": [{"line": 3, "condition": "sum(a[i:i+3]) == 919 and abs(a[i]) > 100"}],
                "watches": ["a[i:i+3]", "sum(a[i:i+3])", "min(a[i:i+3])", "max(a[i:i+3])", "abs(a[i])",
                            "str(abs(a[i]))[-1]", "min(a[i], a[i+1])", "max(a[i], a[i+1], a[i+2])",
                            "a[i:i+3][::-1]", "sum(a[i:i+2]) % 10 == 7"]}
        result = self.start(source, **opts)
        self.assertEqual(result["detail"], "Точка останова")
        self.assertEqual(result["stdout"], "-82\n")
        self.assertEqual(list(values(result["frames"][0]["watches"]).values()), [
            "[-137, 54, 1002]", "919", "-137", "1002", "137", "'7'", "-137", "1002", "[1002, 54, -137]", "True"])
        self.assertEqual(self.command("inspect", **opts)["frames"], result["frames"])
        self.assertEqual(self.command("continue", **opts)["stdout"], "-82\n919\n1048\n[1, -137, 54, 1002, -8]\n")

    def test_bounded_watch_operations_allow_short_windows_in_long_sequences(self):
        source = "a = [1]*10000\nt = (3, 5, 6)\nprint(len(a))"
        exprs = ["sum(a[-3:])", "max(t[:2])", "sum(t[::-1])", "sum(a)", "a[:]", "a[::0]",
                 "'1'.zfill(10000000)", "int('10', 100)", "min(t[:0])", "abs(1 << 1024)"]
        result = self.start(source, points=[{"line": 3}], watches=exprs)
        self.assertEqual(list(values(result["frames"][0]["watches"]).values()),
                         ["3", "5", "14"] + ["недоступно"] * 7)
        for row in result["frames"][0]["watches"][3:5]:
            self.assertEqual(row["reason"], "Возьми срез до 256 элементов")
        self.assertEqual(self.command("continue")["stdout"], "10000\n")

    def test_unavailable_watches_show_the_cause_and_recover_on_the_next_line(self):
        opts = {"watches": ["n", "a[2]", "1 / 0", "a[", "d['missing']", "a.pop()"]}
        result = self.start("a=[2]\nd={}\nn = a[0]\nprint(n)", points=[{"line": 3}], **opts)
        rows = result["frames"][0]["watches"]
        self.assertEqual([w["reason"] for w in rows[:5]],
                         ["Имя пока не определено", "Индекс за границами", "Деление на ноль",
                          "Проверь запись выражения", "Такого ключа нет"])
        self.assertEqual(rows[-1]["value"], "недоступно")
        n = self.command("next", **opts)["frames"][0]["watches"][0]
        self.assertEqual(n, {"name": "n", "type": "int", "value": "2"})
        self.assertEqual(self.command("continue")["stdout"], "2\n")

    def test_only_plain_numbers_and_text_are_used_in_watches(self):
        source = ("seen = []\n"
                  "class Custom:\n"
                  "    def __abs__(self): seen.append('abs')\n"
                  "    def __lt__(self, other): seen.append('lt')\n"
                  "    def __radd__(self, other): seen.append('sum')\n"
                  "    def hex(self): seen.append('hex')\n"
                  "    def zfill(self, n): seen.append('zfill')\n"
                  "    def replace(self, *args): seen.append('replace')\n"
                  "x = Custom()\n"
                  "a = [3,x]\n"
                  "it = iter([8, 9])\n"
                  "max = lambda *args: seen.append('max')\n"
                  "print(seen, next(it))")
        watches = ["sum(a)", "abs(x)", "min(a)", "max(1,2)", "sum(it)", "x.hex()",
                   "x.zfill(32)", "x.replace('.', '')", "str(x)", "int(x,2)"]
        r = self.start(source, points=[{"line": 13}], watches=watches)
        self.assertEqual(list(values(r["frames"][0]["watches"]).values()), ["недоступно"] * 10)
        self.assertEqual(self.command("continue")["stdout"], "[] 8\n")

    def test_conditions_do_not_dispatch_truth_comparison_or_format_to_user_code(self):
        source = ("calls = []\n"
                  "class Custom:\n"
                  "    def __bool__(self): calls.append(1); return True\n"
                  "    def __eq__(self, other): calls.append(2); return True\n"
                  "    def __format__(self, spec): calls.append(3); return ''\n"
                  "    def split(self, sep): calls.append(4); return []\n"
                  "x = Custom()\n"
                  "format = lambda n, spec: calls.append(5)\n"
                  "print(calls)")
        watches = ["not x", "x or 1", "x and 2", "x == x", "f'{x:032b}'", "x.split('.')",
                   "format(2, '08b')", "True or x", "False and x", "x is not None"]
        r = self.start(source, points=[{"line": 9, "condition": "True and x"}], watches=watches)
        self.assertEqual(r["detail"], "Проверь условие точки останова")
        self.assertEqual([w["value"] for w in r["frames"][0]["watches"]],
                         ["недоступно"] * 7 + ["True", "False", "True"])
        self.assertEqual(self.command("continue")["stdout"], "[]\n")

    def test_ip_watches_do_not_fill_network_caches_or_advance_iterators(self):
        source = ("from ipaddress import ip_network\n"
                  "net = ip_network('192.0.2.0/31')\n"
                  "before = sorted(vars(net))\n"
                  "addresses = net.hosts()\n"
                  "print(before == sorted(vars(net)), next(addresses))")
        watches = ["net.hostmask", "net.broadcast_address", "net[0]", "net[-2]", "net[2]", "net[-3]",
                   "next(addresses)", "net.hosts()", "net._prefixlen", "net.__dict__"]
        state = self.start(source, points=[{"line": 5}], watches=watches)
        self.assertEqual([row["value"] for row in state["frames"][0]["watches"]],
                         ["0.0.0.1", "192.0.2.1", "192.0.2.0", "192.0.2.0"] + ["недоступно"] * 6)
        self.assertEqual(self.command("continue")["stdout"], "True 192.0.2.0\n")

    def test_ip_bit_operations_remain_bounded_and_match_the_running_program(self):
        source = ("from ipaddress import ip_network, ip_address\n"
                  "net = ip_network('192.0.2.0/29')\n"
                  "host = ip_address('192.0.2.6')\n"
                  "print(int(host) & int(net.hostmask), int(host) >> 24)")
        names = ["int(host) & int(net.hostmask)", "int(host) >> 24", "1 << (32 - net.prefixlen)",
                 "host in net", "host not in net", "str(net.netmask)", "1 << 1000000000", "1 << -1",
                 "bin(1 << 1024)", "net[1:4]"]
        result = self.start(source, points=[{"line": 4}], watches=names)
        view = values(result["frames"][0]["watches"])
        self.assertEqual(list(view.values()), ["6", "192", "8", "True", "False", "'255.255.255.248'"] + ["недоступно"] * 4)
        self.assertEqual(self.command("continue")["stdout"], f"{view[names[0]]} {view[names[1]]}\n")

    def test_ip_watch_boundaries_and_network_address_comparison(self):
        source = ("from ipaddress import ip_network, ip_address\n"
                  "host = ip_address('192.0.2.1')\n"
                  "for prefix in (30, 31, 32):\n"
                  "    net = ip_network(f'{host}/{prefix}', strict=False)\n"
                  "    print(prefix)")
        result = self.start(source, points=[{"line": 5, "condition": "net.network_address == host"}],
                            watches=["net[0]", "net[-1]", "net.netmask", "net.num_addresses", "bin(int(net.hostmask))"])
        self.assertEqual(result["stdout"], "30\n31\n")
        self.assertEqual([row["value"] for row in result["frames"][0]["watches"]],
                         ["192.0.2.1", "192.0.2.1", "255.255.255.255", "1", "'0b0'"])
        self.command("continue")
        for cidr, last, size in (("0.0.0.0/0", "255.255.255.255", 2**32),
                                 ("2001:db8::/64", "2001:db8::ffff:ffff:ffff:ffff", 2**64)):
            self.start("from ipaddress import ip_network\nnet = ip_network(" + repr(cidr) + ")")
            done = self.command("continue", watches=["net[-1]", "net.broadcast_address", "net.num_addresses"])
            self.assertEqual(values(done["globals"])["net"], cidr)
            self.assertEqual([row["value"] for row in done["frames"][0]["watches"]], [last, last, str(size)])

    def test_watch_shortcuts_never_dispatch_to_pupil_objects_or_shadowed_builtins(self):
        source = ("from ipaddress import IPv4Address\n"
                  "events = []\n"
                  "class Address(IPv4Address):\n"
                  "    @property\n"
                  "    def packed(self): events.append('packed')\n"
                  "    def __int__(self): events.append('int'); return 0\n"
                  "    def __str__(self): events.append('str'); return ''\n"
                  "    def count(self, x): events.append('count')\n"
                  "    def bit_count(self): events.append('bits')\n"
                  "x = Address('192.0.2.1')\n"
                  "bin = len = lambda v: events.append('call')\n"
                  "print(events)")
        watches = ["x.packed", "int(x)", "str(x)", "x.count(1)", "x.bit_count()", "bin(7)", "len(events)",
                   "bin.__name__", "x.real", "x.__dict__"]
        state = self.start(source, points=[{"line": 12}], watches=watches)
        self.assertEqual(values(state["globals"])["x"], "<Address>")
        self.assertEqual([r["value"] for r in state["frames"][0]["watches"]], ["недоступно"] * len(watches))
        self.assertEqual(self.command("continue")["stdout"], "[]\n")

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

    def test_unknown_table_in_debugger_stops_on_open_instead_of_reading_first_csv(self):
        from checker.problems import get_problem

        code = "folder = 'school/'\nprint(open(folder + 'Магазн.csv').readline())"
        result = self.pool.handle(
            {"action": "start", "code": code}, "alice", files=get_problem("ege3-160").data_files
        )
        self.assertTrue(result["ok"], result.get("detail"))
        self.token = result["session"]
        error = self.command("continue")
        self.assertEqual((error["status"], error["line"]), ("error", 2))
        self.assertEqual(error["stdout"], "")
        self.assertIn("FileNotFoundError", error["detail"])
        self.assertIn("open", error["detail"])

    def test_table_paths_in_debugger_open_the_named_attachment(self):
        from checker.problems import get_problem

        code = "print(open(r'C:\\ЕГЭ\\Магазин.csv').readline().split(';')[0])"
        result = self.pool.handle(
            {"action": "start", "code": code}, "alice", files=get_problem("ege3-160").data_files
        )
        self.assertTrue(result["ok"], result.get("detail"))
        self.token = result["session"]
        self.assertEqual(self.command("continue")["stdout"], "ID магазина\n")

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
