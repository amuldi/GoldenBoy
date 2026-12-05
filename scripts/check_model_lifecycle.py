"""Fail when a registered model is near (or past) its recorded retirement
date, or has none recorded. Dates live in `goldenboy/core/model_lifecycle.py`
and are maintained by hand: this does not discover newly announced
deprecations, it stops recorded ones from being forgotten.

usage: python scripts/check_model_lifecycle.py [--warning-days N]
"""
import argparse
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from goldenboy.core.model_lifecycle import models_needing_review  # noqa: E402
from goldenboy.core.model_registry import ModelRegistry  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--warning-days", type=int, default=90)
    args = parser.parse_args()
    findings = models_needing_review(ModelRegistry(), date.today(), args.warning_days)
    for key, reason in findings:
        print(f"REVIEW {key}: {reason}")
    if not findings:
        print("All registered Anthropic models have a recorded date outside the warning window.")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
