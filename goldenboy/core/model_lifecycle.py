"""Retirement dates for registered models, so a stale registry fails a check
instead of failing in production.

Source: platform.claude.com/docs/en/about-claude/model-deprecations, checked
2026-12-05. `date` is the earliest announced retirement ("not sooner than").
Only Anthropic models are listed; OpenAI dates have not been verified here.
"""
from datetime import date
from typing import Dict, List, Tuple

from goldenboy.core.model_registry import ModelRegistry

RETIREMENT_NOT_BEFORE: Dict[str, date] = {
    "anthropic:claude-opus-5-5": date(2027, 9, 22),
    "anthropic:claude-sonnet-5-5": date(2027, 9, 28),
    "anthropic:claude-haiku-5-5": date(2027, 10, 7),
}


def models_needing_review(
    registry: ModelRegistry, today: date, warning_days: int = 90
) -> List[Tuple[str, str]]:
    """`(model key, reason)` for each registered Anthropic model that has no
    recorded retirement date, or whose date is within `warning_days`."""
    findings: List[Tuple[str, str]] = []
    for key, spec in sorted(registry.all().items()):
        if spec.provider != "anthropic":
            continue
        retires = RETIREMENT_NOT_BEFORE.get(key)
        if retires is None:
            findings.append((key, "no retirement date recorded"))
        elif (retires - today).days <= warning_days:
            findings.append((key, f"may retire on or after {retires.isoformat()}"))
    return findings
