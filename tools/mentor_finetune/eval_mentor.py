"""Score held-out mentor bugs.

A hit is what the checker would keep and what undoes the inserted bug:
the JSON is accepted, and one replacement of look by instead restores
the original line. A dead end is a hit only when the program was not
about the task.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

os.environ.setdefault("CHECKER_ENV", "test")
os.environ.setdefault("CHECKER_RUNNER", "local")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from checker.mentor import _accepted, _place, _retry_note, parse_mentor  # noqa: E402


def sample(rows: list[dict], limit: int, seed: int) -> list[dict]:
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        groups[row["mutation"]].append(row)
    rng = random.Random(seed)
    for items in groups.values():
        rng.shuffle(items)
    picked: list[dict] = []
    keys = sorted(groups)
    while len(picked) < limit and any(groups.values()):
        for key in keys:
            if groups[key] and len(picked) < limit:
                picked.append(groups[key].pop())
    return picked


def judge(text: str, row: dict) -> str:
    accepted = _accepted(parse_mentor(text or ""), row["source"])
    if accepted is None:
        return "drop"
    path, line, look, instead = accepted
    if row["path"] == "dead_end":
        return "hit" if path == "dead_end" else "miss"
    placed = _place(row["source"], line, look)
    if placed is None:
        return "drop"
    current = row["source"].splitlines()[placed - 1]
    if current.replace(look, instead, 1) == row["original_line"]:
        return "hit"
    return "miss"


def ask_ollama(url: str, model: str, messages: list[dict]) -> str:
    body = json.dumps(
        {
            "model": model,
            "stream": False,
            "think": False,
            "messages": messages,
            "options": {"temperature": 0, "num_predict": 280},
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        url.rstrip("/") + "/api/chat",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        payload = json.loads(response.read().decode("utf-8"))
    message = payload.get("message") if isinstance(payload, dict) else None
    content = message.get("content") if isinstance(message, dict) else ""
    return content if isinstance(content, str) else ""


class MlxMentor:
    def __init__(self, model_path: str, adapter_path: str | None) -> None:
        from mlx_lm import load
        from mlx_lm.sample_utils import make_sampler

        self.generate = __import__("mlx_lm", fromlist=["generate"]).generate
        self.model, self.tokenizer = load(model_path, adapter_path=adapter_path or None)
        self.sampler = make_sampler(0.0)

    def ask(self, messages: list[dict]) -> str:
        prompt = self.tokenizer.apply_chat_template(
            messages,
            add_generation_prompt=True,
            tokenize=False,
        )
        return self.generate(
            self.model,
            self.tokenizer,
            prompt=prompt,
            max_tokens=280,
            sampler=self.sampler,
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=Path("/Users/vladkharin/Desktop/lashin/mentor-finetune/data/eval_fit.jsonl"))
    parser.add_argument("--backend", choices=("ollama", "mlx"), required=True)
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    parser.add_argument("--ollama-model", default="mimo-v2.6")
    parser.add_argument("--model", default="/Users/vladkharin/Desktop/lashin/mentor-finetune/model")
    parser.add_argument("--adapter", default="")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.data.read_text(encoding="utf-8").splitlines() if line.strip()]
    chosen = sample(rows, args.limit, args.seed)
    mlx = MlxMentor(args.model, args.adapter or None) if args.backend == "mlx" else None

    def ask(messages: list[dict]) -> str:
        if mlx is not None:
            return mlx.ask(messages)
        return ask_ollama(args.ollama_url, args.ollama_model, messages)

    counts: Counter[str] = Counter()
    by_mutation: dict[str, Counter[str]] = defaultdict(Counter)
    details = []
    started = time.monotonic()
    for index, row in enumerate(chosen, start=1):
        messages = row["messages"][:-1]
        try:
            text = ask(messages)
        except Exception as exc:
            text = ""
            verdict = "error"
            error = str(exc)
        else:
            error = ""
            verdict = judge(text, row)
            if verdict != "hit":
                raw = parse_mentor(text or "")
                messages = [
                    messages[0],
                    {
                        "role": "user",
                        "content": messages[1]["content"] + "\n\n" + _retry_note(raw, row["source"], text or ""),
                    },
                ]
                try:
                    text = ask(messages)
                    verdict = judge(text, row)
                except Exception as exc:
                    verdict = "error"
                    error = str(exc)
        counts[verdict] += 1
        by_mutation[row["mutation"]][verdict] += 1
        details.append(
            {
                "problem_id": row["problem_id"],
                "mutation": row["mutation"],
                "verdict": verdict,
                "error": error,
                "gold_look": row["look"],
                "gold_instead": row["instead"],
                "answer": text[:500],
            }
        )
        print(f"{index}/{len(chosen)} {row['mutation']} {verdict}", flush=True)
    summary = {
        "backend": args.backend,
        "adapter": args.adapter,
        "n": len(chosen),
        "counts": dict(counts),
        "hit_rate": counts["hit"] / len(chosen) if chosen else 0,
        "seconds": round(time.monotonic() - started, 1),
        "by_mutation": {key: dict(value) for key, value in sorted(by_mutation.items())},
        "details": details,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: summary[key] for key in ("n", "counts", "hit_rate", "seconds")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
