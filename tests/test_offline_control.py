"""Use the desktop HTTP interface in an isolated profile, without sending reports."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path


class OfflineControlTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.desk = self.home / "desk"
        root = Path(__file__).resolve().parents[1]
        env = dict(os.environ, CHECKER_OFFLINE_HOME=str(self.home), CHECKER_DESKTOP=str(self.desk),
                   CONTROL_REPORT_URL="", CONTROL_REPORT_TOKEN="")
        proc = subprocess.Popen(
            [sys.executable, str(root / "desktop" / "offline_server.py")], cwd=root,
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        self.addCleanup(self.stop_server, proc)
        line = proc.stdout.readline()
        self.assertTrue(line.startswith("PORT "), line)
        self.base = f"http://127.0.0.1:{int(line.split()[1])}/api/"
        self.client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
        session = self.post("student/register", {"student": "Локальный тест", "password": "test-pass"})
        self.csrf = session["csrf"]

    @staticmethod
    def stop_server(proc):
        proc.terminate()
        try:
            proc.communicate(timeout=4)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()

    def post(self, path, body):
        request = urllib.request.Request(
            self.base + path, data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "X-CSRF-Token": getattr(self, "csrf", "")},
        )
        with self.client.open(request, timeout=5) as response:
            return json.load(response)

    def test_autosaves_and_final_copy_use_the_right_version(self):
        with self.client.open(self.base.replace("/api/", "/control"), timeout=5) as response:
            self.assertIn("Передай файл учителю", response.read().decode())
        paper = self.post("control/start", {})
        key = next(t["id"] for t in paper["tasks"] if not t.get("parts"))
        base = {"token": paper["token"]}
        edit = dict(base, answers={key: "10"}, current=3, savedAt=200)
        self.assertTrue(self.post("control/progress", edit)["ok"])
        inspected = self.post("control/validate", dict(edit, answers={key: "99"}, drafts={key: {"code": "if ("}}))
        self.assertIn({"id": key, "field": "code", "reason": "syntax", "line": 1}, inspected["issues"])
        self.assertFalse(list(self.desk.glob("*.txt")))
        for action in ("progress", "grade"):
            too_long = dict(edit, drafts={key: {"code": "print(0)\n".ljust(30000) + "if ("}})
            with self.assertRaises(urllib.error.HTTPError) as rejected:
                self.post("control/" + action, too_long)
            with rejected.exception as response:
                self.assertEqual(response.code, 400)
                self.assertIn("30000", json.load(response)["detail"])
        late = self.post("control/progress", dict(base, savedAt=100))
        self.assertEqual(late["state"], "stale")
        self.assertEqual(self.post("control/resume", base)["progress"]["answers"][key], "10")
        with self.assertRaises(urllib.error.HTTPError) as rejected:
            self.post("control/grade", dict(base, savedAt=0))
        with rejected.exception as response:
            self.assertEqual(response.code, 400)
            self.assertIn("свежий черновик", json.load(response)["detail"])
        final = dict(base, answers={key: 0}, drafts={key: {"code": "print(0)"}})
        result = self.post("control/grade", final)
        self.assertEqual(result["report_status"], "disabled")
        self.assertEqual(self.post("control/grade", edit), result)
        replay = self.post("control/grade", dict(edit, sync_submission=True))
        with self.assertRaises(urllib.error.HTTPError) as rejected:
            self.post("control/validate", edit)
        with rejected.exception as response:
            self.assertEqual(response.code, 400)
        accepted = replay.pop("progress")
        self.assertEqual(result, replay)
        self.assertEqual(accepted["answers"][key], "0")
        self.assertEqual(accepted["drafts"][key]["code"], "print(0)")
        restored = self.post("control/resume", base)
        self.assertTrue(restored["finished"])
        self.assertFalse(restored["expired"])
        self.assertEqual(restored["progress"]["answers"][key], "0")
        self.assertEqual(restored["progress"]["drafts"][key]["code"], "print(0)")
        self.assertEqual(restored["progress"]["current"], 3)
        reports = list(self.desk.glob("*.txt"))
        self.assertEqual(len(reports), 1)
        text = reports[0].read_text(encoding="utf-8")
        self.assertIn("Ответ: 0", text)
        self.assertIn("print(0)", text)
        self.assertFalse((self.home / "outbox").exists())

    def test_different_questions_from_two_windows_survive_in_one_desktop_report(self):
        paper = self.post("control/start", {})
        a, b = [t["id"] for t in paper["tasks"] if not t.get("parts")][:2]

        def edit(key, stamp):
            return {"token": paper["token"], "savedAt": stamp, "editedAt": {key: stamp},
                    "answers": {key: str(stamp)}, "drafts": {key: {"code": f"print({stamp})"}}}

        self.assertTrue(self.post("control/progress", edit(a, 789))["ok"])
        combined = self.post("control/progress", edit(b, 456))
        self.assertEqual(combined["updates"][a]["draft"]["code"], "print(789)")
        final = self.post("control/grade", dict(edit(b, 456), sync_submission=True))
        self.assertEqual(final["progress"]["answers"], {a: "789", b: "456"})
        self.assertTrue(final["submitted"])
        self.assertEqual(self.post("control/resume", {"token": paper["token"]})["progress"], final["progress"])
        reports = list(self.desk.glob("*.txt"))
        self.assertEqual(len(reports), 1)
        text = reports[0].read_text(encoding="utf-8")
        for stamp in ("789", "456"):
            self.assertIn(f"print({stamp})", text)

    def test_unreadable_offline_papers_are_not_overwritten(self):
        path = self.home / "papers.json"
        for damaged in (b'{"papers":', b'{"accounts":null}', bytes([128])):
            path.write_bytes(damaged)
            with self.assertRaises(urllib.error.HTTPError) as rejected:
                self.post("student/register", {"student": "Другой", "password": "test-pass"})
            with rejected.exception as response:
                self.assertEqual(response.code, 400)
                self.assertIn("papers.json", json.load(response)["detail"])
            self.assertEqual(path.read_bytes(), damaged)

    def test_completed_offline_paper_keeps_only_public_questions_and_exact_files(self):
        paper = self.post("control/start", {})
        token = {"token": paper["token"]}
        self.post("control/grade", token)
        path = self.home / "papers.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        stored = next(iter(state["papers"].values()))
        questions = stored["questions"]
        self.assertEqual(len(questions), 10)
        for field in ("answer", "expected", "grading", "bank_json"):
            self.assertNotIn(f'"{field}":', json.dumps(state))
        # A previous edition may have different text. Do not fetch a fresh
        # prompt or compute a new deadline when reopening the saved result.
        first = paper["tasks"][0]["id"]
        questions[first]["statement"] = "Условие предыдущей редакции"
        stored["deadline"] -= 30
        path.write_text(json.dumps(state), encoding="utf-8")
        restored = self.post("control/resume", token)
        self.assertEqual(restored["deadline"], paper["deadline"] - 30_000)
        self.assertEqual(restored["tasks"][0], questions[first])
        files = [q for q in restored["tasks"] if q["file"]]
        self.assertEqual(len(files), 2)
        for task in files:
            name, version = task["file"], task["file_version"]
            original = (self.home / "paper_files" / f"{version}-{name}").read_bytes()
            url = self.base + "control/file/" + name + "?v=" + version
            with self.client.open(url, timeout=5) as response:
                self.assertEqual(response.read(), original)
            with self.assertRaises(urllib.error.HTTPError) as rejected:
                self.client.open(url.replace(version, "0" * 64), timeout=5)
            self.assertEqual(rejected.exception.code, 404)
            rejected.exception.close()
