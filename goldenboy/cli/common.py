"""Helpers shared by the command modules."""
import sys
from argparse import ArgumentTypeError

_TASK_DISPLAY_LIMIT = 100  # display-only truncation; the full text still drives the estimate


_BUDGET_HELP = "Mock starting budget, as a percentage in (0, 100]"


def _budget_percentage(value: str) -> float:
    """--budget is a percentage of the session budget, not a token count; a
    value outside (0, 100] is almost always a unit mistake, so reject it."""
    try:
        parsed = float(value)
    except ValueError:
        raise ArgumentTypeError(f"invalid budget {value!r}: expected a number")
    if not 0.0 < parsed <= 100.0:
        raise ArgumentTypeError(
            f"budget {value} is out of range: --budget is a percentage in (0, 100], not a token count"
        )
    return parsed


def _display_task(task: str) -> str:
    """Truncate only for terminal display; the estimate is always computed
    from the full, untruncated task text."""
    if len(task) <= _TASK_DISPLAY_LIMIT:
        return task
    return task[:_TASK_DISPLAY_LIMIT].rstrip() + "…"


def _require_nonblank_task(task: str, command: str) -> None:
    if not task.strip():
        print(
            f"error: '{command}' needs a non-empty task description "
            f"(got {task!r}). Example: goldenboy {command} \"Add OAuth login\"",
            file=sys.stderr,
        )
        raise SystemExit(1)


def _print_budget(budget):
    if budget.confidence.value == "EXACT":
        confidence_note = ""
    else:
        confidence_note = f" ({budget.confidence.value.lower()}, source: {budget.source})"
    print(f"Remaining Budget: {budget.remaining_percentage:.2f}%{confidence_note}")
