"""Continue the mentor LoRA in short steps with a rest after each one.

The GPU is busy for one step, then the process sleeps so the chip can
cool. A thermal warning stretches the rest. The run stops itself.
"""

from __future__ import annotations

import os
import subprocess
import time
import types

import mlx.core as mx

from mlx_lm.lora import train_model
from mlx_lm.tuner.callbacks import TrainingCallback
from mlx_lm.tuner.datasets import load_dataset
from mlx_lm.utils import load

ROOT = "/Users/vladkharin/Desktop/lashin/mentor-finetune"
STEPS = 60
REST_SECONDS = 40
EXTRA_REST_SECONDS = 80
ALREADY_DONE = 200


def thermal_limited() -> bool:
    try:
        text = subprocess.check_output(["pmset", "-g", "therm"], text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return False
    for line in text.splitlines():
        if "CPU_Speed_Limit" in line:
            digits = "".join(ch for ch in line if ch.isdigit())
            if digits and int(digits) < 100:
                return True
        lowered = line.lower()
        if "warning" in lowered and "no thermal warning" not in lowered and "no performance warning" not in lowered:
            return True
    return False


class Rest(TrainingCallback):
    def on_train_loss_report(self, info: dict) -> None:
        loss = float(info["train_loss"])
        step = int(info["iteration"])
        if loss != loss:
            raise SystemExit(f"loss became nan at step {step}, stopping")
        pause = REST_SECONDS
        if thermal_limited():
            pause += EXTRA_REST_SECONDS
            print(f"thermal limit, extra rest {EXTRA_REST_SECONDS}s", flush=True)
        print(
            f"step {ALREADY_DONE + step} loss {loss:.3f}, rest {pause}s",
            flush=True,
        )
        time.sleep(pause)


def main() -> None:
    os.nice(10)
    args = types.SimpleNamespace(
        model=f"{ROOT}/qwen7b",
        data=f"{ROOT}/data",
        train=True,
        test=False,
        fine_tune_type="lora",
        optimizer="adam",
        optimizer_config={"adam": {}, "adamw": {}, "muon": {}, "sgd": {}, "adafactor": {}},
        seed=2,
        num_layers=16,
        batch_size=1,
        iters=STEPS,
        val_batches=1,
        learning_rate=1e-5,
        lr_schedule=None,
        steps_per_report=1,
        steps_per_eval=10**9,
        grad_accumulation_steps=1,
        resume_adapter_file=f"{ROOT}/adapters/0000200_adapters.safetensors",
        adapter_path=f"{ROOT}/adapters",
        save_every=10,
        max_seq_length=2048,
        grad_checkpoint=True,
        lora_parameters={"rank": 8, "dropout": 0.0, "scale": 20.0},
        mask_prompt=True,
        trust_remote_code=False,
        hf_dataset=False,
    )
    print(
        f"cool train: {STEPS} steps, {REST_SECONDS}s rest, from step {ALREADY_DONE}",
        flush=True,
    )
    model, tokenizer = load(args.model)
    train_set, valid_set, _test_set = load_dataset(args, tokenizer)
    train_model(args, model, train_set, valid_set, Rest())
    mx.eval(model.parameters())
    print(f"cool train finished at step {ALREADY_DONE + STEPS}", flush=True)


if __name__ == "__main__":
    main()
