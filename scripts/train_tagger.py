"""Fine-tune a French encoder to tag the descriptive fields (see zelles/extraction/tagger.py).

Standalone, so it runs on a free GPU notebook with only torch and transformers:

    python train_tagger.py check tagdata.jsonl
    python train_tagger.py train tagdata.jsonl --out tagger

The data is ``zelles corpus tagdata`` output: one chunk a line, its text and the spans its
train key marks. A few tenders are held out to pick the best epoch; the model folder
written to ``--out`` is what ``ZELLES_TAGGER_DIR`` points to.
"""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter
from pathlib import Path
from typing import Any

FIELDS = (
    "hardware",
    "shutters",
    "installation",
    "opening_type",
    "accessibility",
    "finish",
    "glazing_type",
    "profile_system",
    "safety_glazing",
    "air_inlets",
)
LABELS = ["O", *(f"{p}-{f}" for f in FIELDS for p in ("B", "I"))]
WINDOW, STRIDE = 512, 128


def load(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def split(rows: list[dict[str, Any]], held: int, seed: int) -> tuple[list[Any], list[Any]]:
    """Train and held-out rows, held out by whole tenders."""
    cases = sorted({r["case"] for r in rows})
    random.Random(seed).shuffle(cases)  # noqa: S311 - a reproducible split
    out = set(cases[:held])
    return [r for r in rows if r["case"] not in out], [r for r in rows if r["case"] in out]


def encode(tokenizer: Any, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Windows of tokens with one label each: B on a span's first token, I on the rest."""
    index = {name: i for i, name in enumerate(LABELS)}
    windows: list[dict[str, Any]] = []
    for row in rows:
        enc = tokenizer(
            row["text"],
            return_offsets_mapping=True,
            truncation=True,
            max_length=WINDOW,
            stride=STRIDE,
            return_overflowing_tokens=True,
        )
        for ids, mask, offsets in zip(
            enc["input_ids"], enc["attention_mask"], enc["offset_mapping"], strict=True
        ):
            labels = []
            for a, b in offsets:
                if b <= a:
                    labels.append(-100)
                    continue
                label = "O"
                for start, end, field in row["spans"]:
                    if a < end and b > start:
                        label = f"{'B' if a <= start else 'I'}-{field}"
                        break
                labels.append(index.get(label, 0))
            windows.append({"input_ids": ids, "attention_mask": mask, "labels": labels})
    return windows


def check(args: argparse.Namespace) -> None:
    rows = load(args.data)
    spans = Counter(field for r in rows for _, _, field in r["spans"])
    print(f"{len(rows)} chunks, {len({r['case'] for r in rows})} tenders")
    for field, n in spans.most_common():
        print(f"  {field}: {n} spans")


def train(args: argparse.Namespace) -> None:
    import numpy as np  # noqa: PLC0415
    import torch  # noqa: PLC0415
    from transformers import (  # noqa: PLC0415
        AutoModelForTokenClassification,
        AutoTokenizer,
        DataCollatorForTokenClassification,
        Trainer,
        TrainingArguments,
    )

    rows = load(args.data)
    fit, held = split(rows, args.held_out, args.seed)
    tokenizer = AutoTokenizer.from_pretrained(args.base)
    model = AutoModelForTokenClassification.from_pretrained(
        args.base,
        num_labels=len(LABELS),
        id2label=dict(enumerate(LABELS)),
        label2id={name: i for i, name in enumerate(LABELS)},
    )

    def score(guess: Any, gold: Any) -> dict[str, float]:
        keep = gold != -100
        tp = int(((guess == gold) & (gold > 0) & keep).sum())
        fp = int(((guess != gold) & (guess > 0) & keep).sum())
        fn = int(((guess != gold) & (gold > 0) & keep).sum())
        p = tp / (tp + fp) if tp + fp else 0.0
        r = tp / (tp + fn) if tp + fn else 0.0
        return {"f1": 2 * p * r / (p + r) if p + r else 0.0, "precision": p, "recall": r}

    def metrics(pred: Any) -> dict[str, float]:
        """Token-level F1 on the held-out tenders, the O label left out, overall and per field."""
        guess = np.argmax(pred.predictions, axis=-1)
        gold = pred.label_ids
        found = score(guess, gold)
        for i, field in enumerate(FIELDS):
            mine = {2 * i + 1, 2 * i + 2}
            found[f"f1_{field}"] = score(
                np.where(np.isin(guess, list(mine)), guess, 0),
                np.where(np.isin(gold, list(mine)) | (gold == -100), gold, 0),
            )["f1"]
        return found

    out = Path(args.out)
    train_set = encode(tokenizer, fit)
    marked = sum(1 for w in train_set for label in w["labels"] if label > 0)
    print(f"{len(train_set)} training windows, {marked} tokens inside a value")
    steps = -(-len(train_set) // args.batch) * args.epochs
    trainer = Trainer(
        model=model,
        args=TrainingArguments(
            output_dir=f"{out}-run",
            num_train_epochs=args.epochs,
            learning_rate=args.lr,
            per_device_train_batch_size=args.batch,
            per_device_eval_batch_size=args.batch,
            weight_decay=0.01,
            warmup_steps=max(1, steps // 10),  # a tenth of the run
            eval_strategy="epoch",
            save_strategy="epoch",
            save_total_limit=1,
            load_best_model_at_end=True,
            # the held-out loss falls every epoch; F1 sits at 0 for the first ones and a tie
            # there would keep the first, barely trained, epoch
            metric_for_best_model="eval_loss",
            logging_steps=20,
            fp16=args.fp16 and torch.cuda.is_available(),
            report_to="none",
            seed=args.seed,
        ),
        train_dataset=train_set,
        eval_dataset=encode(tokenizer, held),
        data_collator=DataCollatorForTokenClassification(tokenizer),
        compute_metrics=metrics,
    )
    trainer.train()
    final = trainer.evaluate()
    trainer.save_model(str(out))
    tokenizer.save_pretrained(str(out))
    report = {
        "base": args.base,
        "train_tenders": len({r["case"] for r in fit}),
        "held_out_tenders": len({r["case"] for r in held}),
        "epochs": args.epochs,
        "held_out": {k: round(v, 4) for k, v in final.items() if isinstance(v, float)},
        "best_checkpoint": trainer.state.best_model_checkpoint,
        "epochs_seen": [
            {k: round(v, 4) for k, v in log.items() if k in {"epoch", "eval_loss", "eval_f1"}}
            for log in trainer.state.log_history
            if "eval_loss" in log
        ],
        "train_loss": [
            round(log["loss"], 4) for log in trainer.state.log_history if "loss" in log
        ],
    }
    (out / "train_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    if not final.get("eval_f1"):
        raise SystemExit("The model tags nothing on the held-out tenders: do not use it.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "train"):
        cmd = sub.add_parser(name)
        cmd.add_argument("data", type=Path)
        if name == "train":
            cmd.add_argument("--out", default="tagger")
            cmd.add_argument("--base", default="FacebookAI/xlm-roberta-base")
            cmd.add_argument("--epochs", type=int, default=8)
            cmd.add_argument("--lr", type=float, default=5e-5)
            cmd.add_argument("--batch", type=int, default=16)
            cmd.add_argument("--held-out", type=int, default=4)
            cmd.add_argument("--seed", type=int, default=13)
            cmd.add_argument("--fp16", action="store_true", help="half precision on a GPU")
    args = parser.parse_args()
    {"check": check, "train": train}[args.command](args)


if __name__ == "__main__":
    main()
