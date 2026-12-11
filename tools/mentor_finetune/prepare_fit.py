"""Keep training rows the 9B LoRA run can actually see to the end.

Sequences longer than the training limit are cut from the front by the
trainer, which deletes the answer. Those rows are left out. Number edits are
capped so they do not crowd out the other bugs.
"""

from __future__ import annotations

import argparse
import json
import random
from collections import defaultdict
from pathlib import Path

from transformers import AutoTokenizer


def tokens(tokenizer, messages: list[dict]) -> int:
    return len(
        tokenizer.apply_chat_template(
            messages,
            tokenize=True,
            return_dict=False,
            add_generation_prompt=False,
        )
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=Path("/Users/vladkharin/Desktop/lashin/mentor-finetune/data"))
    parser.add_argument("--model", type=Path, default=Path("/Users/vladkharin/Desktop/lashin/mentor-finetune/model"))
    parser.add_argument("--max-seq", type=int, default=2048)
    parser.add_argument("--num-cap", type=int, default=150)
    args = parser.parse_args()
    tokenizer = AutoTokenizer.from_pretrained(args.model)
    train = [json.loads(line) for line in (args.data / "train_meta.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    hold = [json.loads(line) for line in (args.data / "eval.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]

    def fit(rows: list[dict]) -> list[dict]:
        kept = []
        for row in rows:
            if tokens(tokenizer, row["messages"]) <= args.max_seq:
                kept.append(row)
        return kept

    train_fit = fit(train)
    hold_fit = fit(hold)
    buckets: dict[str, list[dict]] = defaultdict(list)
    for row in train_fit:
        buckets[row["mutation"]].append(row)
    rng = random.Random(1)
    if len(buckets["num"]) > args.num_cap:
        buckets["num"] = rng.sample(buckets["num"], args.num_cap)
    chosen = [row for rows in buckets.values() for row in rows]
    rng.shuffle(chosen)
    valid = list(hold_fit)
    rng.shuffle(valid)
    valid = valid[:64]

    def dump(path: Path, rows: list[dict], messages_only: bool) -> None:
        with path.open("w", encoding="utf-8") as handle:
            for row in rows:
                payload = {"messages": row["messages"]} if messages_only else row
                handle.write(json.dumps(payload, ensure_ascii=False) + "\n")

    dump(args.data / "train.jsonl", chosen, True)
    dump(args.data / "valid.jsonl", valid, True)
    dump(args.data / "eval_fit.jsonl", hold_fit, False)
    print(
        json.dumps(
            {
                "train_raw": len(train),
                "train_fit": len(train_fit),
                "train_used": len(chosen),
                "hold_raw": len(hold),
                "hold_fit": len(hold_fit),
                "num_in_train": sum(1 for row in chosen if row["mutation"] == "num"),
                "max_seq": args.max_seq,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
