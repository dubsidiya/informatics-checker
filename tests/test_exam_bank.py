"""Regression checks for the student-visible EGE set and its source data."""
import re
import unittest
from ipaddress import IPv4Address, IPv4Network
from itertools import permutations, product
from math import comb

from checker.ans_review import build_payload, practice_step
from checker.catalog import validate_exam_bank
from checker.mentor_safety import exposes_answer
from checker.problems import DATA_PATH, archived_summaries, distinct_problems, exam_bank, get_problem, list_summaries
from checker.store import pick_exam_ids
from checker.explain import attach_explanation, deepen_explanation
from checker.grade import _calibrated_first, _student_hint_tests
from checker.logic import build_hints
from checker.models import GradeResult, TestResult
from checker.solutions import build_solution, solution_source
from checker.mentor_topics import topic_guide
from checker.topics import list_topic_cards
from checker.tutor import build_idea_steps, local_reply, sanitize_reply
from checker.tutor_guide import hint_reply, problem_guide


def evaluate(expr, values):
    for op in '≡≠→∨∧':
        depth = 0
        for i, c in enumerate(expr):
            depth += (c == '(') - (c == ')')
            if depth == 0 and c == op:
                a = evaluate(expr[:i], values)
                b = evaluate(expr[i+1:], values)
                return {'≡': a == b, '≠': a != b, '→': a <= b, '∨': a or b, '∧': a and b}[op]
    if expr.startswith('¬'):
        return not evaluate(expr[1:], values)
    if expr.startswith('(') and expr.endswith(')'):
        return evaluate(expr[1:-1], values)
    return values[expr]


def possible_orders(statement):
    expr = statement.split('выражением ', 1)[1].split('.', 1)[0].replace(' ', '')
    variables = sorted(set(re.findall('[a-z]', expr)))
    rows = [[cell.strip() for cell in line.split('|')[1:-1]] for line in statement.splitlines() if line.startswith('|')][2:]
    truth = []
    for bits in product((0, 1), repeat=4):
        values = dict(zip(variables, bits))
        truth.append({**values, 'F': int(evaluate(expr, values))})
    for order in permutations(variables):
        matches = [[idx for idx, row in enumerate(truth)
                    if all(not cell or row[var] == int(cell) for var, cell in zip((*order, 'F'), cells))]
                   for cells in rows]
        if any(len(set(choice)) == len(rows) for choice in product(*matches)):
            yield ''.join(order)


class ExamBankTests(unittest.TestCase):
    def test_quick_steps_cover_the_entire_bank_and_match_the_webhook(self):
        wrong = {"status": "fail", "explanation": {"kind": "logic"}, "tests": [{"verdict": "WA"}]}
        for pid in exam_bank():
            with self.subTest(pid=pid):
                p = get_problem(pid)
                step = practice_step(p, wrong)
                self.assertEqual(step, p.self_check)
                self.assertTrue(0 < len(step) <= 260)
                self.assertFalse(exposes_answer(step, p))
                payload = build_payload(1, p, "print(-1)", wrong, 1)
                self.assertEqual(payload["checker_explanation"]["next_step"], step)
                self.assertFalse(practice_step(p, {**wrong, "practice_assist": False}))
                self.assertFalse(practice_step(p, {**wrong, "status": "ok"}))

    def test_quick_steps_filter_unsafe_text_and_preserve_specific_errors(self):
        p = get_problem("ege25-313")
        wrong = {"status": "fail", "tests": [{"verdict": "WA"}]}
        for unsafe in (p.tests[0].stdout, solution_source(p.id), "x" * 261):
            step = practice_step(p, {**wrong, "explanation": {"kind": "format", "why": unsafe}})
            self.assertEqual(step, p.output_format)
        logic = {**wrong, "explanation": {"kind": "logic"}}
        self.assertFalse(practice_step(get_problem("sum-two"), logic))
        self.assertFalse(practice_step(p, {**logic, "tests": [{"verdict": "RE"}, {"verdict": "WA"}]}))
        ip = {"kind": "logic", "action": "ip_help", "why": "Проверь биты маски."}
        self.assertEqual(practice_step(get_problem("ege13-32"), {**wrong, "explanation": ip}), ip["why"])

    def test_guides_cover_every_published_question_without_spoilers(self):
        for pid in exam_bank():
            with self.subTest(pid=pid):
                p = get_problem(pid)
                g = p.guide
                self.assertIsNotNone(g)
                steps = [step["text"] for step in build_idea_steps(p)]
                self.assertEqual(steps, [g.start, p.fast_path, g.plan, p.self_check])
                self.assertEqual(steps, [hint_reply(p, level) for level in range(1, 5)])
                self.assertEqual(len(set(steps)), 4)
                self.assertTrue(all(s.strip() for s in [*steps, g.method, p.pitfall, g.why, g.cost]))
                self.assertNotIn("guide", p.public_dict())
                shown = " ".join([*steps, p.pitfall, g.method])
                for action in ("start", "read", "idea", "hint"):
                    raw = local_reply(p, {"action": action}, level=2)
                    self.assertEqual(sanitize_reply(raw, p, {}), raw)
                self.assertNotRegex(shown, r"print\s*\(|```|готовый ответ|Базовый шаблон")
                for case in p.tests:
                    answer = case.stdout.strip()
                    if case.hidden and len(answer) >= 2 and answer not in p.statement:
                        self.assertNotRegex(shown, r"(?<!\w)" + re.escape(answer) + r"(?!\w)")
                names = {path.rsplit("/", 1)[-1] for path in p.files}
                self.assertFalse(set(re.findall(r"[\w.-]+\.(?:txt|csv|png)\b", shown)) - names)
                source = solution_source(pid)
                solution = build_solution(p, source, failed_attempts=10, viewed=True)
                self.assertEqual([step["text"] for step in solution["steps"]], steps[:3])
                self.assertEqual(solution["why"], g.why)
                self.assertEqual(solution["complexity"], g.cost)
                self.assertEqual([m["detail"] for m in solution["common_mistakes"]], [p.pitfall, p.self_check])
                self.assertTrue(solution["annotated_code"])
                self.assertTrue(all(line["purpose"] for line in solution["annotated_code"]))

    def test_tutor_rejects_explicit_answers_but_keeps_useful_numbers(self):
        for pid in exam_bank():
            with self.subTest(pid=pid):
                p = get_problem(pid)
                public = {" ".join(t.stdout.split()) for t in p.examples}
                public.update(" ".join(t.stdout.split()) for t in p.tests if not t.hidden)
                for case in p.tests:
                    value = " ".join(case.stdout.split())
                    if not case.hidden or not value or value in public:
                        continue
                    for reply in (value, f"Итоговый ответ: **{value}**.", f"print({value})"):
                        self.assertFalse(sanitize_reply(reply, p))
                    if value.isdigit():
                        hint = f"Проверь границу цикла около {value} и сравни два соседних случая."
                        self.assertEqual(sanitize_reply(hint, p), hint)

    def test_hidden_mismatch_keeps_the_current_task_and_protects_the_answer(self):
        source = "print(0)"
        for pid in exam_bank():
            with self.subTest(pid=pid):
                p = get_problem(pid)
                tests = [TestResult(0, True, "WA", "", "99087651 99087652", "0")]
                hints = build_hints(source, p, _student_hint_tests(tests))
                result = GradeResult("fail", "", 0, 1, tests=tests, hints=hints)
                attach_explanation(p, result, source)
                deepen_explanation(p, result, 4)
                self.assertEqual(result.explanation.question, p.self_check)
                self.assertEqual(result.explanation.retry, p.guide.plan)
                self.assertIn(result.explanation.how, (p.output_format, p.guide.start, p.fast_path))
                self.assertNotIn("99087651", str(result.to_dict()))
                if "ege1" in p.tags:
                    self.assertNotIn("17.txt", str(result.to_dict()))
                if "ege25" in p.tags:
                    self.assertNotIn("99087651", str(build_hints("n = 0\nprint(n)", p, tests)))

    def test_correct_algorithm_is_not_accused_of_a_specific_bug_on_mismatch(self):
        # Simulate a mismatch without changing the algorithm or number of columns.
        # A wrong value alone cannot identify a missing condition or a wrong format.
        for pid in exam_bank():
            with self.subTest(pid=pid):
                p = get_problem(pid)
                source = solution_source(pid)
                tests = [TestResult(0, True, "WA", "", "unexpected", p.tests[0].stdout)]
                hints = build_hints(source, p, _student_hint_tests(tests))
                hints = _calibrated_first(p, tests, source, hints)
                self.assertEqual([h.detail for h in hints], [p.pitfall])

    def test_interrupted_runs_do_not_get_output_or_algorithm_diagnoses(self):
        for pid in exam_bank():
            p = get_problem(pid)
            for verdict, error in (("RE", "ZeroDivisionError"), ("TLE", "TimeoutError")):
                tests = [TestResult(0, True, verdict, "", "", "", error_type=error)]
                hints = build_hints("print(1 / 0)", p, tests)
                hints = _calibrated_first(p, tests, "print(1 / 0)", hints)
                self.assertTrue(hints, pid)
                self.assertEqual({h.kind for h in hints}, {"runtime"}, pid)

    def test_building_all_pairs_can_exhaust_resources_before_any_output(self):
        p = get_problem("ege17-243")
        source = "from itertools import combinations\nprint(len(list(combinations(data, 2))))"
        for verdict, error in (("RE", "MemoryError"), ("TLE", "TimeoutError")):
            tests = [TestResult(0, True, verdict, "", "", "", error_type=error)]
            hints = build_hints(source, p, tests)
            result = GradeResult("fail", "", 0, 1, tests=tests, hints=hints)
            attach_explanation(p, result, source)
            self.assertIn("соседи", result.explanation.why)
            self.assertEqual(result.explanation.how, p.guide.plan)

    def test_combinatorics_interpretations(self):
        words = map("".join, product("ABCD", repeat=3))
        valid = [s for s in words if "BC" not in s and "CB" not in s
                 and all("D" in s[max(0, i-1):i+2] for i, c in enumerate(s) if c == "A")]
        self.assertTrue(any("A" not in word for word in valid))
        self.assertEqual(len(valid), int(get_problem("ege8-32").tests[0].stdout))
        # Two independent nondecreasing triples from a five-letter alphabet.
        self.assertEqual(comb(5 + 3 - 1, 3) ** 2, int(get_problem("ege8-300").tests[0].stdout))
        task = get_problem("ege8-450")
        self.assertIn("Другие вхождения буквы А разрешены", task.statement)
        words = map("".join, product("УНЛИГБА", repeat=6))
        matches = [s for i, s in enumerate(words, 1)
                   if i % 2 and s.count("Н") >= 2 and re.search("А[^А]{2}А", s)]
        self.assertEqual([sum(s.count("А") == n for s in matches) for n in (2, 3, 4)], [261, 54, 3])
        self.assertEqual(len(matches), int(task.tests[0].stdout))

    def test_base_twenty_alternating_digits(self):
        task = get_problem("ege8-466")
        # A five-digit alternating number starts and ends with the same parity.
        # Each of the three middle digits has ten choices, including zero.
        ends = [(a, b) for a in range(1, 20) for b in range(20) if a + b == 26 and a % 2 == b % 2]
        self.assertEqual(int(task.tests[0].stdout), len(ends) * 10**3)
        self.assertNotIn(task.tests[0].stdout.strip(), solution_source(task.id))

    def test_table_instructions_match_files(self):
        for pid, number in exam_bank().items():
            if number != 9:
                continue
            p = get_problem(pid)
            path = DATA_PATH.parent / p.files[0]
            sep, label = (";", "точка с запятой") if path.suffix == ".csv" else ("\t", "табуляция")
            letters = "letter_cells" in p.tags
            self.assertIn(path.name, p.input_format, pid)
            self.assertIn(label, p.input_format, pid)
            self.assertIn("букв" if letters else "целых", p.input_format, pid)
            with path.open(encoding="utf-8") as file:
                width = len(file.readline().strip().split(sep))
                self.assertIn(f"строке {width} ", p.input_format, pid)
                self.assertGreater(width, 1, pid)
                file.seek(0)
                cell = "[A-Z]" if letters else r"-?\d+"
                row = re.compile(sep.join([cell] * width))
                self.assertTrue(all(row.fullmatch(line.rstrip("\n")) for line in file), pid)

    def test_exam_2027_fixes(self):
        for pid in ("ege1-162", "ege15-583", "ege18-95", "ege22-134", "ege25-329", "ege26-173", "ege27-98"):
            self.assertTrue(get_problem(pid).archived, pid)
        for pid, fragment in (("ege16-139", "2¹⁸⁹⁰"), ("ege16-180", "9⁹"), ("ege16-202", "8⁹ ≤ n ≤ 8¹⁰"),
                              ("ege16-240", "G(n) = 5ⁿ"), ("ege16-241", "nⁿ"), ("ege24-296", "CD"),
                              ("ege17-340", "первое вхождение"), ("ege23-318", "«M»"),
                              ("ege26-160", "наименьшей суммарной"), ("ege26-163", "второго и пятого")):
            self.assertIn(fragment, get_problem(pid).statement, pid)
        self.assertIn("f(14,26)", solution_source("ege23-339").replace(" ", ""))
        self.assertEqual(get_problem("ege20-105").tests[0].stdout.strip(), "112 120")

    def test_examples_and_hints_agree_with_the_question(self):
        self.assertNotIn("каждый третий", get_problem("ege26-90").statement)
        self.assertNotIn("четверичной", get_problem("ege5-403").statement)
        for n in (435, 436, 437, 509, 512):
            self.assertNotRegex(get_problem(f"ege14-{n}").statement, r"\dх\d")
        for n in (266, 297, 357):
            self.assertIn("минимальную", get_problem(f"ege24-{n}").fast_path)
        for pid, number in exam_bank().items():
            p = get_problem(pid)
            self.assertNotIn("Только ответ в том виде", p.output_format, pid)
            if number == 25:
                for case in p.tests:
                    for line in case.stdout.strip().splitlines():
                        self.assertRegex(line, r"^\d+ +\d+$", pid)

    def test_clusters_keep_separate_history(self):
        current = get_problem("ege27-98-2027")
        previous = get_problem("ege27-98")
        self.assertFalse(current.archived)
        self.assertEqual(current.files, previous.files[1:])
        self.assertEqual(len(previous.tests[0].stdout.split()), 4)
        self.assertEqual(current.tests[0].stdout.split(), previous.tests[0].stdout.split()[2:])
        self.assertIn("одной строке", current.output_format)
        self.assertIn("две характеристики", problem_guide(current)["work"])

    def test_task_specific_guidance(self):
        for pid, number in exam_bank().items():
            if number in (19, 20, 21):
                p = get_problem(pid)
                self.assertEqual(problem_guide(p)["work"], p.fast_path, pid)
                self.assertIn(p.output_format, topic_guide(p), pid)
            if number == 18:
                p = get_problem(pid)
                self.assertIn("RIGHT", topic_guide(p), pid)
                self.assertNotIn("удваива", topic_guide(p), pid)
                self.assertNotIn("диагонал", str(problem_guide(p)).lower(), pid)
            self.assertNotIn("_show(_answer)", solution_source(pid), pid)

    def test_published_set_matches_navigation(self):
        self.assertEqual(validate_exam_bank(), [])
        listed = {p["id"]: p["exam_number"] for p in list_summaries() if p["topic"].startswith("ЕГЭ ")}
        self.assertEqual(listed, exam_bank())
        self.assertEqual(set(listed.values()), set(range(1, 28)))
        self.assertEqual(len(distinct_problems()), sum(c["count"] for c in list_topic_cards()))
        self.assertTrue(any(p.id == "sum-two" for p in distinct_problems()))

    def test_retired_drills_are_available_only_by_old_id(self):
        old = ["author-ege13-03", "ege5-logic-table", "ege17-1", "ege1-20", "ege2-260", "ege12-307"]
        published = {p["id"] for p in list_summaries()}
        self.assertTrue(set(old).isdisjoint(published))
        self.assertEqual({p["id"] for p in archived_summaries(old + ["sum-two"])}, set(old))
        for pid in old:
            p = get_problem(pid)
            self.assertTrue(p.public_dict()["archived"], pid)
            self.assertNotIn(pid, pick_exam_ids(p.topic, "student", "seed"))
        self.assertEqual(get_problem("author-ege13-03").tests[0].stdout.strip(), "10")

    def test_truth_and_machine_tables_keep_their_cells(self):
        for pid, number in exam_bank().items():
            if number not in (2, 12):
                continue
            p = get_problem(pid)
            rows = [line for line in p.statement.splitlines() if line.startswith("|")]
            self.assertGreaterEqual(len(rows), 4, pid)
            for row in rows:
                self.assertEqual(row.count("|"), 6 if number == 2 else 5, pid)
            if number == 12:
                self.assertIn("q0", rows[2])
                self.assertIn("λ", rows[0])
                self.assertNotIn("replace", str(problem_guide(p)))

    def test_machine_and_algorithm_hints_match_the_task(self):
        self.assertIn("состояни", str(problem_guide(get_problem("ege12-395"))))
        plan = problem_guide(get_problem("ege5-411"))
        self.assertIn("R", plan["work"])
        self.assertNotIn("ответ 1, иначе 0", plan["work"])

    def test_network_questions_have_computed_answers(self):
        # Independent check: count suffixes with k set bits instead of walking every IP.
        for n, divisor, remainder in ((220, 2, False), (221, 2, False), (222, 3, False),
                                      (223, 5, True), (224, 5, True), (229, 5, False)):
            p = get_problem(f"ege13-{n}")
            address, mask = re.findall(r"(?:\d+\.){3}\d+", p.statement)[-2:]
            subnet = IPv4Network((address, mask))
            free = 32 - subnet.prefixlen
            fixed = int(subnet.network_address).bit_count()
            count = sum(comb(free, i) for i in range(free + 1) if ((fixed+i) % divisor == 0) == remainder)
            self.assertEqual(int(p.tests[0].stdout), count, p.id)
        for n in (237, 241, 242, 243, 244, 245):
            p = get_problem(f"ege13-{n}")
            address, mask = re.findall(r"(?:\d+\.){3}\d+", p.statement)[:2]
            subnet = IPv4Network((address, mask), strict=False)
            last_host = str(subnet.broadcast_address - 1).replace(".", "")
            self.assertEqual(p.tests[0].stdout.strip(), last_host, p.id)

    def test_truth_tables_identify_one_column_order(self):
        for pid, number in exam_bank().items():
            if number == 2:
                p = get_problem(pid)
                self.assertEqual(list(possible_orders(p.statement)), [p.tests[0].stdout.strip()], pid)

    def test_imported_formulas_and_attachments(self):
        for pid, literal in (("ege5-411", "122222₃"), ("ege14-485", "7¹⁷⁰"), ("ege14-487", "98897x21₁₉"),
                             ("ege25-338", "10¹⁰"), ("ege25-338", "3?12?14*5"), ("ege27-98", "Q₂")):
            self.assertIn(literal, get_problem(pid).statement, pid)
        for pid in exam_bank():
            p = get_problem(pid)
            names = {path.rsplit("/", 1)[-1] for path in p.files}
            mentioned = set(re.findall(r"[\w-]+\.(?:csv|xlsx?|docx?|txt)\b", p.statement))
            self.assertFalse(mentioned - names, pid)

    def test_network_masks_and_address_ranges(self):
        def addresses(n):
            return re.findall(r"(?:[\dA]+\.){3}[\dA]+", get_problem(f"ege13-{n}").statement)

        def check(n, answer):
            self.assertEqual(get_problem(f"ege13-{n}").tests[0].stdout.strip(), str(answer), n)

        def network(n):
            ip, mask = addresses(n)[:2]
            return IPv4Network((ip, mask), strict=False)

        # Infer all possible prefix lengths from the address and the network.
        for n in (53, 80, 83, 95, 100, 108, 126, 177, 191):
            ip, target = addresses(n)[-2:]
            options = [IPv4Network((ip, p), strict=False) for p in range(33)]
            valid = [net for net in options if str(net.network_address) == target]
            if n in (108, 177):
                check(n, len(valid))
            elif n in (53, 80, 191):
                check(n, valid[0].netmask.packed[3 if n == 191 else 2])
            elif n == 95:
                check(n, 32 - valid[-1].prefixlen)
            elif n == 126:
                check(n, valid[0].num_addresses)
            else:
                check(n, valid[0].prefixlen)

        # First differing bit separates two subnets.
        for n in (70, 98, 135, 150, 204, 214, 234):
            a, b = [int(IPv4Address(s)) for s in addresses(n)[-2:]]
            free = (a ^ b).bit_length()
            common = IPv4Network((a, 32-free), strict=False)
            if n in (70, 204):
                check(n, common.netmask.packed[2])
            elif n == 98:
                check(n, free)
            elif n == 135:
                check(n, common.prefixlen + 1)
            elif n == 150:
                check(n, IPv4Network((a, 33-free), strict=False).netmask.packed[2])
            elif n == 214:
                check(n, common.num_addresses // 2)
            else:
                check(n, comb(free, 21 - int(common.network_address).bit_count()))

        mask, host = addresses(32)[-2:]
        check(32, int(IPv4Address(host)) - int(IPv4Network((host, mask), strict=False).network_address))
        check(39, IPv4Network(("0.0.0.0", addresses(39)[-1])).num_addresses - 2)
        check(157, sum(int(ip).bit_count() == 16 for ip in network(157)))
        check(165, IPv4Network(("0.0.0.0", addresses(165)[-1])).num_addresses // 4)
        for n in (170, 180):
            check(n, network(n).num_addresses // 2)
        check(187, int(network(187).broadcast_address).bit_count())
        check(247, sum(network(247)[1].packed))
        check(248, sum(next(ip for ip in network(248).hosts() if int(ip).bit_count() % 5 == 0).packed))
        last = network(249).broadcast_address
        check(249, str(next(last-i for i in range(65536) if int(last-i).bit_count() == 16)).replace(".", ""))

        valid = []
        for prefix in range(33):
            net = IPv4Network((addresses(230)[-1], prefix), strict=False)
            remaining = 12 - int(net.network_address).bit_count()
            if remaining >= 0 and comb(32-prefix, remaining) == 45:
                valid.append(prefix)
        self.assertEqual(len(valid), 1)
        check(230, valid[0])

        for n in (197, 200, 202):
            ip, mask = addresses(n)[-2:]
            options = []
            for a in range(256):
                if n == 197 and a not in {256 - 2**k for k in range(9)}:
                    continue
                net = IPv4Network((ip.replace("A", str(a)), mask.replace("A", str(a))), strict=False)
                left = (int(net.network_address) >> 16).bit_count()
                low = (int(net.network_address) & 65535).bit_count()
                high = (int(net.broadcast_address) & 65535).bit_count()
                if (left <= low if n == 197 else left > high):
                    options.append(a)
            check(n, min(options) if n == 197 else max(options))
