# -*- coding: utf-8 -*-
"""The offline runner must drop a program when the page goes away."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class OfflinePlayTests(unittest.TestCase):
    def test_dropped_runs_do_not_block_the_next_one(self):
        home = tempfile.mkdtemp()
        desk = tempfile.mkdtemp()
        env = os.environ.copy()
        env["CHECKER_OFFLINE_HOME"] = home
        env["CHECKER_DESKTOP"] = desk
        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "desktop" / "offline_server.py")],
            cwd=str(ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            line = proc.stdout.readline().strip()
            self.assertTrue(line.startswith("PORT "), line)
            port = int(line.split()[1])
            slow = json.dumps({
                "code": "while True:\n    pass\n",
                "stdin": "",
                "filename": "",
                "file": "",
            }).encode()
            request = (
                f"POST /api/playground HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                "Content-Type: application/json\r\nConnection: close\r\n"
                f"Content-Length: {len(slow)}\r\n\r\n"
            ).encode() + slow
            for _ in range(2):
                sock = socket.create_connection(("127.0.0.1", port), timeout=5)
                sock.sendall(request)
                time.sleep(0.2)
                sock.close()
            started = time.perf_counter()
            payload = json.dumps({"code": "print(2)\n", "stdin": "", "filename": "", "file": ""}).encode()
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/playground",
                data=payload,
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=5) as response:
                body = json.loads(response.read().decode())
            self.assertLess(time.perf_counter() - started, 3)
            self.assertTrue(body.get("ok"), body)
            self.assertEqual(body.get("stdout"), "2\n")
            self.assertNotIn("много запусков", body.get("detail") or "")

            def debug(**payload):
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/debug", data=json.dumps(payload).encode(),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=5) as response:
                    return json.load(response)

            first = debug(action="start", code="n = 2\nprint(n)")
            self.assertTrue(first.get("ok"), first)
            self.assertEqual(first["status"], "paused")
            done = debug(action="continue", session=first["session"])
            self.assertEqual(done["stdout"], "2\n")
        finally:
            proc.terminate()
            try:
                proc.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()


if __name__ == "__main__":
    unittest.main()
