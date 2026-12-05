"""Measure `TaskClassifier` accuracy on the labeled sets in tests/data/.

The labels were written by the maintainers, not sampled from real usage:
`dev` guided keyword changes (so its score is in-sample), `holdout` was
written before those changes and not tuned against. Both are small.

usage: python scripts/eval_classifier.py [--show-misses]
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from goldenboy.core.task_classifier import TaskClassifier  # noqa: E402


def evaluate(name: str, show_misses: bool = False) -> None:
    path = ROOT / "tests" / "data" / f"labeled_tasks_{name}.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    classifier = TaskClassifier()
    totals = {"en": [0, 0], "ko": [0, 0]}
    for row in rows:
        language = "ko" if any("가" <= c <= "힣" for c in row["task"]) else "en"
        got = classifier.classify(row["task"]).task_type.value
        totals[language][0] += got == row["expected"]
        totals[language][1] += 1
        if show_misses and got != row["expected"]:
            print(f"  miss: expected {row['expected']}, got {got}: {row['task']}")
    summary = ", ".join(f"{lang} {ok}/{n}" for lang, (ok, n) in totals.items())
    print(f"{name}: {summary}")


if __name__ == "__main__":
    for dataset in ("dev", "holdout"):
        evaluate(dataset, show_misses="--show-misses" in sys.argv and dataset == "dev")
