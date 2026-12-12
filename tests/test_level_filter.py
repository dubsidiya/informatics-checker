# -*- coding: utf-8 -*-
import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class LevelFilterTests(unittest.TestCase):
    def test_ege5_saved_level_falls_back_when_the_topic_has_no_such_tasks(self):
        raw = json.loads((ROOT / "data" / "problems.json").read_text(encoding="utf-8"))
        brief = [{"topic": item["topic"], "level": item["level"]} for item in raw]
        ege5 = [item for item in brief if item["topic"] == "ЕГЭ 5"]
        self.assertGreaterEqual(len(ege5), 30)
        self.assertTrue(all(item["level"] == "средне" for item in ege5))
        script = r"""
const api = require("./web/level_filter.js");
const problems = JSON.parse(require("fs").readFileSync(0, "utf8"));
function check(cond, code) { if (!cond) process.exit(code); }
check(api.levelForTopic(problems, "ЕГЭ 5", "старт") === "все", 4);
check(api.levelForTopic(problems, "ЕГЭ 5", "сложно") === "все", 5);
check(api.levelForTopic(problems, "ЕГЭ 5", "средне") === "средне", 6);
check(api.levelForTopic(problems, "ЕГЭ 5", "нет такого") === "все", 7);
const empty = api.emptyLevels(problems, "ЕГЭ 5");
check(empty.indexOf("старт") >= 0 && empty.indexOf("сложно") >= 0, 8);
check(empty.indexOf("средне") < 0 && empty.indexOf("все") < 0, 9);
check(api.levelForTopic(problems, "все", "старт") === "старт", 10);
check(api.levelHasTasks(problems, "ЕГЭ 5", "старт") === false, 11);
process.stdout.write("ok");
"""
        proc = subprocess.run(
            ["node", "-e", script],
            input=json.dumps(brief, ensure_ascii=False),
            text=True,
            cwd=ROOT,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        self.assertEqual(proc.stdout.strip(), "ok")

    def test_page_restores_level_and_hides_empty_examples(self):
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="examples-block"', html)
        self.assertIn("level_filter.js", html)
        self.assertIn('localStorage.getItem("lesson-level")', js)
        self.assertIn('localStorage.setItem("lesson-level"', js)
        self.assertIn("function syncLevelToTopic()", js)
        self.assertIn("inactive", js)
        self.assertNotIn("отдельный пример ввода не показан", js)
        self.assertIn("examples-block", js)
        sections = js.split("function solutionSections", 1)[1].split("function renderSolution", 1)[0]
        self.assertLess(sections.index("solution-steps"), sections.index("solution-code"))
        self.assertIn("return method + code", sections)
        self.assertIn("SOLUTION_UNLOCK_FAILURES = 4", js)


if __name__ == "__main__":
    unittest.main()
