"""Train the article reader's small model on a large model's answers (distillation).

The input is what `zelles corpus silver --pairs` writes from public train
tenders: one JSON line per article, with the reader's prompt and the answer the
teacher gives it. The output, in --out, is a LoRA adapter, a GGUF file that
Ollama serves to the article reader, and train_report.json.

    pip install unsloth
    python train_student.py check pairs.jsonl     # tokenize and count, no GPU
    python train_student.py train pairs.jsonl --out student
    python train_student.py export student/adapter --out student   # the GGUF again

Training needs a CUDA GPU with 16 GB, such as a free Kaggle or Colab T4. The
script does not import zelles, so it runs in a bare notebook. Each prompt is
tokenized alone, as Ollama tokenizes it at inference, then its answer, and only
the answer's tokens are learned.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import shutil
import statistics
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

MODEL = "numind/NuExtract3"
STOP = "<|im_end|>"
IGNORE = -100  # the label of a token the loss skips
# Unsloth's Qwen3.5 recipe: the 8 full-attention layers and every MLP. The 24
# linear-attention layers add in_proj_qkv, in_proj_z and out_proj (--targets).
TARGETS = ("q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj")

Tokenize = Callable[[str], list[int]]
Example = dict[str, list[int]]


@dataclass(frozen=True)
class Pair:
    case: str
    prompt: str
    completion: str
    empty: bool  # the answer gives no value: the article has nothing for the reader


@dataclass
class Report:
    model: str
    pairs_file: str
    pairs_sha256: str
    pairs: int = 0
    tenders: int = 0
    empty_share: float = 0.0
    held_out: list[str] = field(default_factory=list)
    dropped_empty: int = 0
    too_long: int = 0
    train_examples: int = 0
    eval_examples: int = 0
    train_tokens: int = 0
    learned_tokens: int = 0
    tokens_median: int = 0
    tokens_p90: int = 0
    tokens_max: int = 0
    args: dict[str, str] = field(default_factory=dict)
    log: list[dict[str, Any]] = field(default_factory=list)
    seconds: float = 0.0
    gpu: str = ""
    gguf: str = ""


def read_pairs(path: Path) -> list[Pair]:
    pairs = []
    with path.open(encoding="utf-8") as lines:
        for number, line in enumerate(lines, 1):
            if not line.strip():
                continue
            data = json.loads(line)
            completion = str(data.get("completion", ""))
            if not data.get("prompt") or not completion.endswith(STOP):
                raise ValueError(f"{path}:{number}: not a line of `zelles corpus silver --pairs`")
            answer = json.loads(completion.removesuffix(STOP))
            empty = not any(answer.values())
            pairs.append(Pair(str(data.get("case", "")), data["prompt"], completion, empty))
    return pairs


def hold_out(
    pairs: Sequence[Pair], count: int, seed: int
) -> tuple[list[Pair], list[Pair], list[str]]:
    """Split by tender: the held-out tenders' articles score the loss and never train it."""
    cases = sorted({p.case for p in pairs if p.case})
    if count <= 0 or len(cases) <= count:
        return list(pairs), [], []
    held = sorted(random.Random(seed).sample(cases, count))
    return [p for p in pairs if p.case not in held], [p for p in pairs if p.case in held], held


def cap_empty(pairs: Sequence[Pair], share: float | None, seed: int) -> list[Pair]:
    """Drop articles with no value, at random, until they are at most `share` of the pairs."""
    empty = [i for i, p in enumerate(pairs) if p.empty]
    if share is None or share >= 1 or not empty:
        return list(pairs)
    keep = min(len(empty), int(share * (len(pairs) - len(empty)) / (1 - share)))
    dropped = set(empty) - set(random.Random(seed).sample(empty, keep))
    return [p for i, p in enumerate(pairs) if i not in dropped]


def to_examples(
    pairs: Iterable[Pair], tokenize: Tokenize, max_tokens: int
) -> tuple[list[Example], int]:
    """Token ids with the prompt's labels masked; a pair longer than max_tokens is left out."""
    examples, too_long = [], 0
    for pair in pairs:
        prompt, answer = tokenize(pair.prompt), tokenize(pair.completion)
        if len(prompt) + len(answer) > max_tokens:
            too_long += 1
            continue
        examples.append(
            {
                "input_ids": prompt + answer,
                "attention_mask": [1] * (len(prompt) + len(answer)),
                "labels": [IGNORE] * len(prompt) + answer,
            }
        )
    return examples, too_long


def prepare(
    args: argparse.Namespace, tokenize: Tokenize
) -> tuple[list[Example], list[Example], Report]:
    pairs = read_pairs(args.pairs)
    train, held, held_cases = hold_out(pairs, args.held_out, args.seed)
    capped = cap_empty(train, args.max_empty_share, args.seed)  # the loss keeps every article
    train_set, long_train = to_examples(capped, tokenize, args.max_tokens)
    eval_set, long_eval = to_examples(held, tokenize, args.max_tokens)
    lengths = sorted(len(e["input_ids"]) for e in train_set + eval_set) or [0]
    return (
        train_set,
        eval_set,
        Report(
            model=args.model,
            pairs_file=args.pairs.name,
            pairs_sha256=hashlib.sha256(args.pairs.read_bytes()).hexdigest()[:16],
            pairs=len(pairs),
            tenders=len({p.case for p in pairs}),
            empty_share=round(sum(p.empty for p in pairs) / max(len(pairs), 1), 3),
            held_out=held_cases,
            dropped_empty=len(train) - len(capped),
            too_long=long_train + long_eval,
            train_examples=len(train_set),
            eval_examples=len(eval_set),
            train_tokens=sum(len(e["input_ids"]) for e in train_set),
            learned_tokens=sum(sum(t != IGNORE for t in e["labels"]) for e in train_set),
            tokens_median=round(statistics.median(lengths)),
            tokens_p90=lengths[int(0.9 * (len(lengths) - 1))],
            tokens_max=lengths[-1],
            args={k: str(v) for k, v in vars(args).items() if k != "func"},
        ),
    )


def summary(report: Report) -> str:
    return "\n".join(
        [
            f"{report.pairs} articles from {report.tenders} tenders, "
            f"{report.empty_share:.0%} with no value",
            f"held out to score the loss: {', '.join(report.held_out) or 'none'} "
            f"({report.eval_examples} articles)",
            f"training on {report.train_examples} articles: {report.train_tokens:,} tokens "
            f"an epoch, {report.learned_tokens:,} of them learned",
            f"tokens an article: median {report.tokens_median}, 90% under {report.tokens_p90}, "
            f"longest {report.tokens_max}",
            f"left out: {report.too_long} longer than --max-tokens, "
            f"{report.dropped_empty} with no value (--max-empty-share)",
        ]
    )


def text_tokenizer(tokenizer: Any) -> Any:
    """The text tokenizer, also when the loader returns a multimodal processor around it."""
    return getattr(tokenizer, "tokenizer", tokenizer)


def tokenizer_function(tokenizer: Any) -> Tokenize:
    """Ids with no special token added: the prompt already holds the chat markers."""
    text = text_tokenizer(tokenizer)
    return lambda s: list(text(s, add_special_tokens=False)["input_ids"])


def collate(batch: Sequence[Example], pad_id: int) -> dict[str, Any]:
    import torch

    width = max(len(e["input_ids"]) for e in batch)

    def padded(key: str, value: int) -> Any:
        return torch.tensor([e[key] + [value] * (width - len(e[key])) for e in batch])

    return {
        "input_ids": padded("input_ids", pad_id),
        "attention_mask": padded("attention_mask", 0),
        "labels": padded("labels", IGNORE),
    }


def write_report(out: Path, report: Report) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "train_report.json").write_text(json.dumps(asdict(report), indent=2), encoding="utf-8")


def export_gguf(model: Any, tokenizer: Any, out: Path, quant: str) -> str:
    """Write the quantized GGUF file and a Modelfile for `ollama create` in `out`.

    The export first writes merged 16-bit weights and a 16-bit GGUF file, about
    16 GB for a 4B model: they are deleted once the quantized file is out.
    """
    model.save_pretrained_gguf(str(out / "gguf"), tokenizer, quantization_method=quant)
    written = [f for f in out.glob("gguf*/**/*.gguf") if "mmproj" not in f.name.lower()]
    if not written:
        raise SystemExit(f"no GGUF file was written under {out}")
    named = [f for f in written if quant.lower() in f.name.lower()]
    gguf = min(named or written, key=lambda f: f.stat().st_size).replace(
        out / f"student-{quant}.gguf"
    )
    for folder in out.glob("gguf*"):
        if folder.is_dir():
            shutil.rmtree(folder)
    (out / "Modelfile").write_text(
        f"FROM ./{gguf.name}\nPARAMETER stop {STOP}\nPARAMETER temperature 0\n", encoding="utf-8"
    )
    return gguf.name


def check(args: argparse.Namespace, tokenize: Tokenize | None = None) -> None:
    if tokenize is None:
        from transformers import AutoTokenizer

        tokenize = tokenizer_function(AutoTokenizer.from_pretrained(args.model))
    print(summary(prepare(args, tokenize)[2]))


def train(args: argparse.Namespace) -> None:
    os.environ.setdefault("CUDA_VISIBLE_DEVICES", "0")  # Kaggle's two T4s: Unsloth uses one
    from unsloth import FastLanguageModel  # before transformers, which it patches

    # isort: split
    import torch
    from transformers import Trainer, TrainingArguments

    started = time.monotonic()
    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=args.model,
        max_seq_length=args.max_tokens,
        load_in_4bit=args.load_in_4bit,
        load_in_16bit=not args.load_in_4bit,
        full_finetuning=False,
    )
    train_set, eval_set, report = prepare(args, tokenizer_function(tokenizer))
    print(summary(report), flush=True)
    model = FastLanguageModel.get_peft_model(
        model,
        r=args.rank,
        lora_alpha=args.rank,
        lora_dropout=0,
        target_modules=list(args.targets),
        use_gradient_checkpointing="unsloth",
        random_state=args.seed,
    )
    by_epoch: dict[str, Any] = {"eval_strategy": "no", "save_strategy": "no"}
    if eval_set:  # keep the epoch with the lowest loss on the held-out tenders
        by_epoch = {
            "eval_strategy": "epoch",
            "save_strategy": "epoch",
            "load_best_model_at_end": True,
            "metric_for_best_model": "eval_loss",
            "greater_is_better": False,
            "save_total_limit": 2,
        }
    bf16 = torch.cuda.is_bf16_supported()
    pad_id = text_tokenizer(tokenizer).pad_token_id
    trainer = Trainer(
        model=model,
        args=TrainingArguments(
            output_dir=str(args.out / "checkpoints"),
            per_device_train_batch_size=1,
            per_device_eval_batch_size=1,
            gradient_accumulation_steps=args.accumulate,
            num_train_epochs=args.epochs,
            learning_rate=args.lr,
            lr_scheduler_type="cosine",
            warmup_steps=0.05,  # a ratio of the steps
            weight_decay=0.01,
            optim="adamw_8bit",
            bf16=bf16,
            fp16=not bf16,  # a T4 has no bf16
            logging_steps=10,
            prediction_loss_only=True,  # no logits kept: 248k-token vocabulary
            remove_unused_columns=False,
            report_to="none",
            seed=args.seed,
            **by_epoch,
        ),
        train_dataset=train_set,
        eval_dataset=eval_set or None,
        data_collator=lambda batch: collate(batch, pad_id),
    )
    trainer.train()
    model.save_pretrained(str(args.out / "adapter"))
    tokenizer.save_pretrained(str(args.out / "adapter"))
    report.log = list(trainer.state.log_history)
    report.seconds = round(time.monotonic() - started)
    report.gpu = torch.cuda.get_device_name(0)
    write_report(args.out, report)
    if not args.no_gguf:
        report.gguf = export_gguf(model, tokenizer, args.out, args.quant)
        write_report(args.out, report)
    print(f"done in {report.seconds / 60:.0f} min: {args.out}")


def export(args: argparse.Namespace) -> None:
    os.environ.setdefault("CUDA_VISIBLE_DEVICES", "0")
    from unsloth import FastLanguageModel

    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=str(args.adapter),
        max_seq_length=args.max_tokens,
        load_in_4bit=False,
        load_in_16bit=True,
    )
    print(export_gguf(model, tokenizer, args.out, args.quant))


def parser() -> argparse.ArgumentParser:
    main = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    commands = main.add_subparsers(dest="command", required=True)
    about = {
        "check": "tokenize the pairs and count them, without a GPU",
        "train": "train the LoRA adapter and write the GGUF file",
    }
    for name, run in (("check", check), ("train", train)):
        command = commands.add_parser(name, help=about[name])
        command.set_defaults(func=run)
        command.add_argument(
            "pairs", type=Path, help="JSON Lines of `zelles corpus silver --pairs`"
        )
        command.add_argument("--model", default=MODEL)
        command.add_argument(
            "--max-tokens", type=int, default=6144, help="longest prompt and answer kept"
        )
        command.add_argument(
            "--held-out", type=int, default=1, help="tenders kept out to score each epoch"
        )
        command.add_argument(
            "--max-empty-share", type=float, help="drop articles with no value above this share"
        )
        command.add_argument("--seed", type=int, default=3407)
        if name == "train":
            command.add_argument("--out", type=Path, default=Path("student"))
            command.add_argument("--epochs", type=float, default=2)
            command.add_argument("--lr", type=float, default=2e-4)
            command.add_argument("--rank", type=int, default=16)
            command.add_argument("--accumulate", type=int, default=8, help="articles a step")
            command.add_argument(
                "--targets",
                type=lambda s: tuple(s.split(",")),
                default=TARGETS,
                help="comma-separated module names to adapt",
            )
            command.add_argument(
                "--load-in-4bit",
                action="store_true",
                help="for an 8 GB GPU; Unsloth advises against it for Qwen3.5",
            )
            command.add_argument("--quant", default="q4_k_m")
            command.add_argument("--no-gguf", action="store_true")
    again = commands.add_parser("export", help="write the GGUF file again from a saved adapter")
    again.set_defaults(func=export)
    again.add_argument("adapter", type=Path)
    again.add_argument("--out", type=Path, default=Path("student"))
    again.add_argument("--quant", default="q4_k_m")
    again.add_argument("--max-tokens", type=int, default=6144)
    return main


def main(argv: Sequence[str] | None = None) -> None:
    args = parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
