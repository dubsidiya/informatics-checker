from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from checker import llm_gateway
from checker.llm_gateway import GatewayHandler


class _Ollama(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or "0")
        incoming = json.loads(self.rfile.read(length).decode("utf-8"))
        body = json.dumps({"message": {"role": "assistant", "content": "наводка"}, "model": incoming.get("model")}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args) -> None:
        return


def _restore(name: str, previous: str | None) -> None:
    if previous is None:
        os.environ.pop(name, None)
    else:
        os.environ[name] = previous


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self._old_token = os.environ.get("LLM_TOKEN")
        self._old_ollama = os.environ.get("OLLAMA_URL")
        self._old_cloud = os.environ.get("XAI_API_KEY")
        self._old_cloud_alias = os.environ.get("CLOUD_API_KEY")
        self._old_cloud_url = os.environ.get("CLOUD_API_URL")
        os.environ.pop("XAI_API_KEY", None)
        os.environ.pop("CLOUD_API_KEY", None)
        os.environ.pop("CLOUD_API_URL", None)
        upstream = ThreadingHTTPServer(("127.0.0.1", 0), _Ollama)
        self.upstream = upstream
        self.upstream_thread = threading.Thread(target=upstream.serve_forever, daemon=True)
        self.upstream_thread.start()
        os.environ["OLLAMA_URL"] = f"http://127.0.0.1:{upstream.server_address[1]}"
        os.environ["LLM_TOKEN"] = "test-token"
        self.gateway = ThreadingHTTPServer(("127.0.0.1", 0), GatewayHandler)
        self.gateway_thread = threading.Thread(target=self.gateway.serve_forever, daemon=True)
        self.gateway_thread.start()
        self.base = f"http://127.0.0.1:{self.gateway.server_address[1]}"

    def tearDown(self):
        self.gateway.shutdown()
        self.upstream.shutdown()
        _restore("LLM_TOKEN", self._old_token)
        _restore("OLLAMA_URL", self._old_ollama)
        _restore("XAI_API_KEY", self._old_cloud)
        _restore("CLOUD_API_KEY", self._old_cloud_alias)
        _restore("CLOUD_API_URL", self._old_cloud_url)

    def test_chat_requires_the_token_and_forwards_only_that_route(self):
        body = json.dumps({"model": "mimo-v2.6", "messages": [{"role": "user", "content": "привет"}]}).encode()
        with self.assertRaises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(urllib.request.Request(self.base + "/api/chat", data=body, method="POST"), timeout=3)
        self.assertEqual(denied.exception.code, 401)

        request = urllib.request.Request(
            self.base + "/api/chat",
            data=body,
            headers={"Authorization": "Bearer test-token", "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=3) as response:
            payload = json.loads(response.read().decode())
        self.assertEqual(payload["message"]["content"], "наводка")
        self.assertEqual(payload["model"], "mimo-v2.6")

        blocked = urllib.request.Request(
            self.base + "/api/pull",
            data=body,
            headers={"Authorization": "Bearer test-token"},
            method="POST",
        )
        with self.assertRaises(urllib.error.HTTPError) as missing:
            urllib.request.urlopen(blocked, timeout=3)
        self.assertEqual(missing.exception.code, 404)


class _Cloud(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or "0")
        incoming = json.loads(self.rfile.read(length).decode("utf-8"))
        _Cloud.last = incoming
        _Cloud.auth = self.headers.get("Authorization")
        reply = json.dumps(
            {"choices": [{"message": {"role": "assistant", "content": "Сверь знак в условии."}}]}
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)

    def log_message(self, fmt: str, *args) -> None:
        return


class CloudGatewayTests(unittest.TestCase):
    def setUp(self):
        self._saved = {
            name: os.environ.get(name)
            for name in ("LLM_TOKEN", "XAI_API_KEY", "CLOUD_API_KEY", "CLOUD_API_URL", "CLOUD_MODEL", "CLOUD_REASONING")
        }
        upstream = ThreadingHTTPServer(("127.0.0.1", 0), _Cloud)
        self.upstream = upstream
        self.upstream_thread = threading.Thread(target=upstream.serve_forever, daemon=True)
        self.upstream_thread.start()
        os.environ["LLM_TOKEN"] = "test-token"
        os.environ["XAI_API_KEY"] = "cloud-key"
        os.environ.pop("CLOUD_API_KEY", None)
        os.environ["CLOUD_API_URL"] = f"http://127.0.0.1:{upstream.server_address[1]}/v1"
        os.environ["CLOUD_MODEL"] = "grok-4.7"
        os.environ["CLOUD_REASONING"] = "low"
        self.gateway = ThreadingHTTPServer(("127.0.0.1", 0), GatewayHandler)
        self.gateway_thread = threading.Thread(target=self.gateway.serve_forever, daemon=True)
        self.gateway_thread.start()
        self.base = f"http://127.0.0.1:{self.gateway.server_address[1]}"

    def tearDown(self):
        self.gateway.shutdown()
        self.upstream.shutdown()
        for name, previous in self._saved.items():
            _restore(name, previous)

    def test_cloud_key_translates_chat_and_hides_the_key_from_the_checker(self):
        body = json.dumps(
            {
                "model": "mimo-v2.6",
                "messages": [
                    {"role": "system", "content": "Ты учитель."},
                    {"role": "user", "content": "Задача: сумма\n\nКод ученика: print(a - b)"},
                ],
            }
        ).encode()
        request = urllib.request.Request(
            self.base + "/api/chat",
            data=body,
            headers={"Authorization": "Bearer test-token", "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=3) as response:
            payload = json.loads(response.read().decode())
        self.assertEqual(payload["message"]["content"], "Сверь знак в условии.")
        self.assertEqual(payload["model"], "grok-4.7")
        self.assertEqual(_Cloud.auth, "Bearer cloud-key")
        self.assertEqual(_Cloud.last["model"], "grok-4.7")
        self.assertEqual(_Cloud.last["reasoning_effort"], "low")
        self.assertEqual(_Cloud.last["messages"][1]["content"], "Задача: сумма\n\nКод ученика: print(a - b)")
        self.assertNotIn("cloud-key", json.dumps(payload))


class MonitorLogTests(unittest.TestCase):
    def test_log_keeps_only_the_latest_entries(self):
        previous_monitor = os.environ.get("MIMO_MONITOR")
        previous_log = os.environ.get("MIMO_LOG")
        previous_items = list(llm_gateway._ITEMS)
        llm_gateway._ITEMS.clear()
        folder = tempfile.TemporaryDirectory()
        try:
            os.environ["MIMO_MONITOR"] = "1"
            os.environ["MIMO_LOG"] = str(Path(folder.name) / "mentor.jsonl")
            for index in range(llm_gateway._KEEP + 5):
                llm_gateway.remember(f"q{index}", f"a{index}", True, index)
            lines = Path(os.environ["MIMO_LOG"]).read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), llm_gateway._KEEP)
            self.assertEqual(json.loads(lines[0])["question"], "q5")
            self.assertEqual(json.loads(lines[-1])["question"], f"q{llm_gateway._KEEP + 4}")
            self.assertEqual(len(llm_gateway._ITEMS), llm_gateway._KEEP)
        finally:
            folder.cleanup()
            llm_gateway._ITEMS.clear()
            llm_gateway._ITEMS.extend(previous_items)
            if previous_monitor is None:
                os.environ.pop("MIMO_MONITOR", None)
            else:
                os.environ["MIMO_MONITOR"] = previous_monitor
            if previous_log is None:
                os.environ.pop("MIMO_LOG", None)
            else:
                os.environ["MIMO_LOG"] = previous_log


if __name__ == "__main__":
    unittest.main()
