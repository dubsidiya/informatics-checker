from __future__ import annotations

"""Authenticated door in front of a local Ollama.

The checker on the server reaches this process through an SSH tunnel.
Ollama itself stays on 127.0.0.1 and is not exposed. Only /api/chat is
forwarded, so a caller cannot pull models or read the disk through us.
"""

import json
import os
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

_LOCK = threading.Lock()
_OLLAMA = threading.BoundedSemaphore(1)
_KEEP = 40
_ITEMS: deque[dict] = deque(maxlen=_KEEP)


def gateway_token() -> str:
    return (os.environ.get("LLM_TOKEN") or os.environ.get("MIMO_TOKEN") or "").strip()


def ollama_chat_url() -> str:
    base = (os.environ.get("OLLAMA_URL") or "http://127.0.0.1:11434").rstrip("/")
    return base + "/api/chat"


def cloud_api_key() -> str:
    return (os.environ.get("XAI_API_KEY") or os.environ.get("CLOUD_API_KEY") or "").strip()


def cloud_configured() -> bool:
    return bool(cloud_api_key())


def cloud_model() -> str:
    return (os.environ.get("CLOUD_MODEL") or "grok-4.7").strip() or "grok-4.7"


def cloud_chat_url() -> str:
    base = (os.environ.get("CLOUD_API_URL") or "https://api.x.ai/v1").rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def cloud_messages(payload: dict) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    for item in payload.get("messages") or []:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = item.get("content")
        if role in {"system", "user", "assistant"} and isinstance(content, str) and content.strip():
            found.append({"role": role, "content": content})
    return found


def cloud_request_body(payload: dict) -> bytes:
    effort = (os.environ.get("CLOUD_REASONING") or "low").strip() or "low"
    body: dict = {
        "model": cloud_model(),
        "messages": cloud_messages(payload),
        "temperature": 0.3,
        "max_tokens": 1200,
        "stream": False,
    }
    if effort and effort != "default":
        body["reasoning_effort"] = effort
    return json.dumps(body, ensure_ascii=False).encode("utf-8")


def ollama_from_upstream(body: bytes, *, cloud: bool) -> bytes:
    """Cloud replies are OpenAI-shaped. The checker still reads Ollama's message.content."""
    if not cloud:
        return body
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return b""
    content = ""
    choices = payload.get("choices") if isinstance(payload, dict) else None
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        message = choices[0].get("message")
        raw = message.get("content") if isinstance(message, dict) else None
        if isinstance(raw, str):
            content = raw
        elif isinstance(raw, list):
            parts: list[str] = []
            for part in raw:
                if isinstance(part, str):
                    parts.append(part)
                elif isinstance(part, dict) and isinstance(part.get("text"), str):
                    parts.append(part["text"])
            content = "".join(parts)
    content = content.strip()
    if not content:
        return b""
    return json.dumps(
        {"message": {"role": "assistant", "content": content}, "model": cloud_model()},
        ensure_ascii=False,
    ).encode("utf-8")


def monitor_enabled() -> bool:
    return os.environ.get("MIMO_MONITOR") == "1"


def _log_path() -> Path:
    raw = os.environ.get("MIMO_LOG") or str(Path.home() / "Library/Logs/informatics-checker/mentor.jsonl")
    return Path(raw)


def _read_log(path: Path) -> list[dict]:
    found: list[dict] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            found.append(item)
    return found[-_KEEP:]


def _write_log(path: Path, items: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in items[-_KEEP:])
    temporary = path.with_suffix(".jsonl.tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def load_history() -> None:
    path = _log_path()
    if not path.is_file():
        return
    raw_count = len(path.read_text(encoding="utf-8", errors="replace").splitlines())
    items = _read_log(path)
    _ITEMS.extend(items)
    if raw_count > _KEEP:
        _write_log(path, items)


def question_text(payload: dict) -> str:
    messages = payload.get("messages") or []
    users = [
        item.get("content")
        for item in messages
        if isinstance(item, dict) and item.get("role") == "user" and isinstance(item.get("content"), str)
    ]
    return users[-1] if users else ""


def answer_text(body: bytes) -> str:
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return ""
    message = payload.get("message") if isinstance(payload, dict) else None
    if isinstance(message, dict) and isinstance(message.get("content"), str):
        return message["content"]
    return ""


def remember(question: str, answer: str, ok: bool, ms: int) -> None:
    if not monitor_enabled():
        return
    item = {
        "at": time.strftime("%H:%M:%S"),
        "question": question,
        "answer": answer,
        "ok": ok,
        "ms": ms,
    }
    with _LOCK:
        _ITEMS.append(item)
        items = list(_ITEMS)
    try:
        _write_log(_log_path(), items)
    except OSError:
        return


def authorized(header: str | None, token: str) -> bool:
    if not token:
        return False
    expected = f"Bearer {token}"
    return header == expected


class GatewayHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self) -> None:  # noqa: N802
        if self.path.split("?", 1)[0] != "/api/chat":
            self._send(404, {"detail": "Только /api/chat."})
            return
        token = gateway_token()
        if not authorized(self.headers.get("Authorization"), token):
            self._send(401, {"detail": "Нужен токен."})
            return
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            length = 0
        if length <= 0 or length > 120_000:
            self._send(400, {"detail": "Плохое тело запроса."})
            return
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send(400, {"detail": "Нужен JSON."})
            return
        if not isinstance(payload, dict) or not isinstance(payload.get("messages"), list):
            self._send(400, {"detail": "Нужен список messages."})
            return
        payload["stream"] = False
        question = question_text(payload)
        if not _OLLAMA.acquire(blocking=False):
            self._send(503, {"detail": "Модель занята предыдущим вопросом."})
            return
        started = time.perf_counter()
        cloud = cloud_configured()
        if cloud:
            request = Request(
                cloud_chat_url(),
                data=cloud_request_body(payload),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {cloud_api_key()}",
                },
                method="POST",
            )
            try:
                timeout = float(os.environ.get("CLOUD_TIMEOUT") or "35")
            except ValueError:
                timeout = 35
            offline = "Облако не ответило."
        else:
            request = Request(
                ollama_chat_url(),
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            timeout = 45
            offline = "Ollama не ответила."
        try:
            try:
                with urlopen(request, timeout=timeout) as response:
                    body = response.read()
                    status = response.status
            except (URLError, TimeoutError, OSError, ValueError):
                remember(question, offline, False, round((time.perf_counter() - started) * 1000))
                self._send(502, {"detail": offline})
                return
            if cloud:
                translated = ollama_from_upstream(body, cloud=True)
                if not translated or not 200 <= status < 300:
                    remember(question, offline, False, round((time.perf_counter() - started) * 1000))
                    self._send(502, {"detail": offline})
                    return
                body = translated
                status = 200
            remember(question, answer_text(body), 200 <= status < 300, round((time.perf_counter() - started) * 1000))
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        finally:
            _OLLAMA.release()

    def do_GET(self) -> None:  # noqa: N802
        if self.path.split("?", 1)[0] == "/health":
            self._send(200, {"ok": True})
            return
        self._send(404, {"detail": "Страница не найдена."})

    def log_message(self, fmt: str, *args) -> None:
        return

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class MonitorHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/events":
            with _LOCK:
                items = list(_ITEMS)
            body = json.dumps(list(reversed(items)), ensure_ascii=False).encode("utf-8")
            self._bytes(200, "application/json; charset=utf-8", body)
            return
        if path == "/":
            self._bytes(200, "text/html; charset=utf-8", _PAGE.encode("utf-8"))
            return
        self._bytes(404, "application/json; charset=utf-8", b'{"detail":"not found"}')

    def log_message(self, fmt: str, *args) -> None:
        return

    def _bytes(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


_PAGE = """<!doctype html>
<meta charset="utf-8">
<title>MiMo</title>
<style>
  body { margin: 0; background: #14171c; color: #e8edf4; font: 16px/1.45 -apple-system, sans-serif; }
  main { max-width: 880px; margin: 0 auto; padding: 28px 20px 60px; }
  h1 { font-size: 22px; margin: 0 0 6px; }
  .note { color: #94a0b0; margin: 0 0 22px; }
  article { background: #1b2029; border: 1px solid #2c3440; border-radius: 12px; padding: 14px 16px; margin: 0 0 14px; }
  .meta { color: #94a0b0; font-size: 13px; margin-bottom: 10px; }
  h2 { font-size: 20px; margin: 0 0 8px; }
  h3 { font-size: 12px; letter-spacing: .05em; text-transform: uppercase; margin: 12px 0 6px; color: #94a0b0; }
  details { margin-top: 12px; color: #94a0b0; }
  summary { cursor: pointer; }
  pre { white-space: pre-wrap; word-break: break-word; margin: 0; font: 14px/1.45 ui-monospace, Menlo, monospace; }
  .bad { border-color: #ff6b6b; }
  .empty { color: #94a0b0; }
</style>
<main>
  <h1>MiMo — что приходит и что она отвечает</h1>
  <p class="note">Только этот Mac. Новое сверху. Страница сама обновляется.</p>
  <div id="list" class="empty">Пока никто не спрашивал.</div>
</main>
<script>
async function refresh() {
  const response = await fetch("/events", { cache: "no-store" });
  const items = await response.json();
  const list = document.getElementById("list");
  if (!items.length) {
    list.className = "empty";
    list.textContent = "Пока никто не спрашивал.";
    return;
  }
  list.className = "";
  list.innerHTML = items.map((item) => `
    <article class="${item.ok ? "" : "bad"}">
      <div class="meta"></div>
      <h2 class="task"></h2>
      <h3>Код, который ушёл</h3>
      <pre class="code"></pre>
      <h3>Ответ</h3>
      <pre class="answer"></pre>
      <details><summary>условие и разбор, которые ушли вместе с кодом</summary><pre class="full"></pre></details>
    </article>
  `).join("");
  [...list.querySelectorAll("article")].forEach((card, index) => {
    const question = items[index].question || "";
    const parts = question.split("Код ученика:");
    const head = (parts[0] || "").trim();
    const title = (head.split("\\n")[0] || "Задача").replace(/^Задача:\\s*/, "");
    card.querySelector(".meta").textContent = `${items[index].at} · ${(items[index].ms / 1000).toFixed(1)} с`;
    card.querySelector(".task").textContent = title;
    card.querySelector(".code").textContent = (parts[1] || "").trim();
    card.querySelector(".answer").textContent = items[index].answer || "";
    card.querySelector(".full").textContent = head;
  });
}
refresh();
setInterval(refresh, 2000);
</script>
"""


def serve(host: str = "127.0.0.1", port: int = 8788) -> None:
    if not gateway_token():
        raise SystemExit("Задай LLM_TOKEN, иначе шлюз никого не пустит.")
    if monitor_enabled():
        load_history()
        monitor_port = int(os.environ.get("MIMO_MONITOR_PORT") or "8789")
        monitor = ThreadingHTTPServer(("127.0.0.1", monitor_port), MonitorHandler)
        threading.Thread(target=monitor.serve_forever, daemon=True).start()
        print(f"mimo monitor on http://127.0.0.1:{monitor_port}", flush=True)
    httpd = ThreadingHTTPServer((host, port), GatewayHandler)
    where = cloud_model() if cloud_configured() else "ollama"
    print(f"mimo gateway on http://{host}:{port} → {where}", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    bind = (os.environ.get("MIMO_BIND") or "127.0.0.1").strip() or "127.0.0.1"
    port = int((os.environ.get("MIMO_PORT") or "8788").strip())
    serve(bind, port)
