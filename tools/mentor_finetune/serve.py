"""Local mentor that loads only while someone is waiting for a hint.

The process stays up so the gateway always has a port to call. The weights
stay on disk until the first /api/chat, then drop again after keep_alive
with no new question. The checker sends keep_alive of 3 minutes.
"""

from __future__ import annotations

import argparse
import gc
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import mlx.core as mx
from mlx_lm import generate, load
from mlx_lm.sample_utils import make_sampler


def keep_alive_seconds(value: object) -> float:
    if value is None:
        return 180
    if isinstance(value, bool):
        return 180
    if isinstance(value, (int, float)):
        return max(0.0, float(value))
    text = str(value).strip().lower()
    if not text:
        return 180
    if text == "-1":
        return -1
    factor = 1.0
    if text.endswith("ms"):
        factor, text = 0.001, text[:-2]
    elif text.endswith("m"):
        factor, text = 60.0, text[:-1]
    elif text.endswith("h"):
        factor, text = 3600.0, text[:-1]
    elif text.endswith("s"):
        text = text[:-1]
    try:
        return max(0.0, float(text) * factor)
    except ValueError:
        return 180


class Mentor:
    def __init__(self, model_path: str, adapter_path: str) -> None:
        self.model_path = model_path
        self.adapter_path = adapter_path
        self.model = None
        self.tokenizer = None
        self.sampler = None
        self.server: HTTPServer | None = None
        self.timer: threading.Timer | None = None
        self.busy = False
        self.unload = False
        self.lock = threading.Lock()

    def ensure(self) -> None:
        if self.model is not None:
            return
        print("loading mentor", flush=True)
        self.model, self.tokenizer = load(self.model_path, adapter_path=self.adapter_path)
        self.sampler = make_sampler(0.0)
        print("mentor loaded", flush=True)

    def release(self) -> None:
        self.model = None
        self.tokenizer = None
        self.sampler = None
        gc.collect()
        mx.clear_cache()
        print("mentor unloaded", flush=True)

    def arm(self, seconds: float) -> None:
        with self.lock:
            if self.timer is not None:
                self.timer.cancel()
                self.timer = None
            if seconds < 0:
                return
            self.timer = threading.Timer(max(0.2, seconds), self._expire)
            self.timer.daemon = True
            self.timer.start()

    def _expire(self) -> None:
        with self.lock:
            if self.busy:
                self.timer = threading.Timer(15, self._expire)
                self.timer.daemon = True
                self.timer.start()
                return
            self.unload = True
            server = self.server
        if server is not None:
            server.shutdown()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="/Users/vladkharin/Desktop/lashin/mentor-finetune/qwen7b")
    parser.add_argument("--adapter", default="/Users/vladkharin/Desktop/lashin/mentor-finetune/adapters")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=11435)
    args = parser.parse_args()
    mentor = Mentor(args.model, args.adapter)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            if self.path.rstrip("/") != "/api/chat":
                self.send_error(404)
                return
            length = int(self.headers.get("Content-Length", "0") or "0")
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            messages = payload.get("messages") or []
            options = payload.get("options") if isinstance(payload.get("options"), dict) else {}
            try:
                asked = int(options.get("num_predict") or 180)
            except (TypeError, ValueError):
                asked = 180
            with mentor.lock:
                mentor.busy = True
                if mentor.timer is not None:
                    mentor.timer.cancel()
                    mentor.timer = None
            try:
                mentor.ensure()
                assert mentor.tokenizer is not None and mentor.sampler is not None
                prompt = mentor.tokenizer.apply_chat_template(
                    messages,
                    add_generation_prompt=True,
                    tokenize=False,
                )
                text = generate(
                    mentor.model,
                    mentor.tokenizer,
                    prompt=prompt,
                    max_tokens=max(32, min(asked, 200)),
                    sampler=mentor.sampler,
                )
            except Exception as exc:
                print(f"mentor error: {exc}", flush=True)
                self.send_error(500)
                if mentor.model is not None:
                    mentor.arm(keep_alive_seconds(payload.get("keep_alive")))
                return
            finally:
                with mentor.lock:
                    mentor.busy = False
            body = json.dumps(
                {"model": "mentor", "message": {"role": "assistant", "content": text}},
                ensure_ascii=False,
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            mentor.arm(keep_alive_seconds(payload.get("keep_alive")))

        def log_message(self, fmt: str, *log_args) -> None:
            print(fmt % log_args, flush=True)

    print(f"mentor idle on http://{args.host}:{args.port}/api/chat", flush=True)
    while True:
        HTTPServer.allow_reuse_address = True
        server = HTTPServer((args.host, args.port), Handler)
        mentor.server = server
        mentor.unload = False
        server.serve_forever()
        server.server_close()
        mentor.server = None
        if not mentor.unload:
            break
        mentor.release()


if __name__ == "__main__":
    main()
