"""The student training script's data side, which runs without a GPU, a model or Unsloth."""

from __future__ import annotations

import importlib.util
import json
import sys
from argparse import Namespace
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts" / "train_student.py"
_spec = importlib.util.spec_from_file_location("train_student", SCRIPT)
assert _spec is not None and _spec.loader is not None
ts = importlib.util.module_from_spec(_spec)
sys.modules["train_student"] = ts  # dataclasses look their module up by name
_spec.loader.exec_module(ts)


def chars(text: str) -> list[int]:
    """One id a character: enough to check lengths and masks."""
    return [ord(c) for c in text]


def _line(case: str, values: list[str], article: str = "Article") -> str:
    completion = json.dumps({"hardware": values}, ensure_ascii=False) + ts.STOP
    prompt = f"<|im_start|>user\n{article}<|im_end|>\n<|im_start|>assistant\n"
    return json.dumps({"case": case, "prompt": prompt, "completion": completion})


def _pairs(tmp_path: Path, lines: list[str]) -> Path:
    path = tmp_path / "pairs.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _args(pairs: Path, **changes: object) -> Namespace:
    args = {"pairs": pairs, "model": "m", "max_tokens": 1000, "held_out": 0, "seed": 1}
    return Namespace(**(args | {"max_empty_share": None} | changes))


def test_only_the_answer_is_learned(tmp_path: Path) -> None:
    pair = ts.read_pairs(_pairs(tmp_path, [_line("26-1", ["Crémone à came"])]))[0]
    (example,), too_long = ts.to_examples([pair], chars, 1000)
    prompt, answer = chars(pair.prompt), chars(pair.completion)
    assert too_long == 0
    assert example["input_ids"] == prompt + answer
    assert example["labels"] == [ts.IGNORE] * len(prompt) + answer
    assert example["attention_mask"] == [1] * len(prompt + answer)
    assert not pair.empty


def test_a_pair_longer_than_the_window_is_left_out(tmp_path: Path) -> None:
    pairs = ts.read_pairs(_pairs(tmp_path, [_line("26-1", []), _line("26-2", [], "x" * 500)]))
    examples, too_long = ts.to_examples(pairs, chars, 300)
    assert (len(examples), too_long) == (1, 1)
    assert pairs[0].empty


def test_a_line_that_is_not_a_pair_is_refused(tmp_path: Path) -> None:
    path = _pairs(tmp_path, [json.dumps({"prompt": "p", "completion": "{}"})])
    with pytest.raises(ValueError, match=r"pairs\.jsonl:1"):
        ts.read_pairs(path)


def test_held_out_tenders_never_train(tmp_path: Path) -> None:
    lines = [_line(case, ["v"], f"{case} {n}") for case in ("a", "b", "c", "d") for n in (1, 2)]
    pairs = ts.read_pairs(_pairs(tmp_path, lines))
    train, held, cases = ts.hold_out(pairs, 1, seed=1)
    assert len(cases) == 1
    assert {p.case for p in held} == set(cases)
    assert not {p.case for p in train} & set(cases)
    assert (len(train), len(held)) == (6, 2)
    assert ts.hold_out(pairs, 1, seed=1)[2] == cases  # the same seed holds out the same tender
    assert ts.hold_out(pairs, 4, seed=1) == (pairs, [], [])  # nothing left to train on


def test_articles_with_no_value_are_capped(tmp_path: Path) -> None:
    lines = [_line("a", ["v"], f"full {n}") for n in range(6)]
    lines += [_line("a", [], f"empty {n}") for n in range(6)]
    pairs = ts.read_pairs(_pairs(tmp_path, lines))
    capped = ts.cap_empty(pairs, 0.25, seed=1)
    assert sum(not p.empty for p in capped) == 6
    assert sum(p.empty for p in capped) == 2  # 2 of 8 is a quarter
    assert ts.cap_empty(pairs, None, seed=1) == pairs
    assert sum(p.empty for p in ts.cap_empty(pairs, 0.0, seed=1)) == 0


def test_check_counts_the_pairs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    lines = [_line(case, ["v"] if n else [], f"{case} {n}") for case in "abc" for n in range(2)]
    path = _pairs(tmp_path, [*lines, _line("d", ["v"], "x" * 2000)])
    ts.check(_args(path, held_out=1), chars)
    out = capsys.readouterr().out
    assert "7 articles from 4 tenders, 43% with no value" in out
    assert "left out: 1 longer than --max-tokens" in out
    train, held, report = ts.prepare(_args(path, held_out=1), chars)
    assert report.train_examples + report.eval_examples + report.too_long == 7
    assert report.learned_tokens == sum(sum(t != ts.IGNORE for t in e["labels"]) for e in train)
    assert len(held) == report.eval_examples


def test_the_command_line_parses_each_command(tmp_path: Path) -> None:
    args = ts.parser().parse_args(["train", "pairs.jsonl", "--targets", "q_proj,out_proj"])
    assert args.targets == ("q_proj", "out_proj")
    assert args.func is ts.train
    assert ts.parser().parse_args(["export", "student/adapter"]).func is ts.export
