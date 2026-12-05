"""The `goldenboy` argument parser."""
from argparse import ArgumentParser

from goldenboy.cli.common import _BUDGET_HELP, _budget_percentage
from goldenboy.core.failure_memory import FailureCategory
from goldenboy.core.telemetry import (
    VALID_OUTCOMES,
    VALID_VERIFICATION_STATUSES,
)


def build_parser() -> ArgumentParser:
    parser = ArgumentParser(prog="goldenboy", description="Golden Boy - Budget-Aware Execution Layer")
    parser.add_argument(
        "-v", "--verbose", action="store_true",
        help="Show internal INFO/WARNING logs (budget checks, per-unit execution) alongside output.",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    p_status = subparsers.add_parser("status", help="Show current budget state and any pending checkpoint")
    p_status.add_argument("--budget", type=_budget_percentage, default=100.0, help=_BUDGET_HELP)
    p_status.add_argument("--json", action="store_true", help="Emit machine-readable JSON instead of text")

    p_plan = subparsers.add_parser("plan", help="Estimate a task's cost and show the resulting risk mode")
    p_plan.add_argument("task", type=str, help="The task to analyze")
    p_plan.add_argument("--budget", type=_budget_percentage, default=100.0, help=_BUDGET_HELP)

    p_run = subparsers.add_parser("run", help="Execute the example plan adaptively (demo)")
    p_run.add_argument("task", type=str, help="A label for the run (see 'plan' for a task-driven estimate)")
    p_run.add_argument("--budget", type=_budget_percentage, default=100.0, help=_BUDGET_HELP)

    p_resume = subparsers.add_parser("resume", help="Resume the previous checkpoint")
    p_resume.add_argument("--budget", type=_budget_percentage, default=100.0, help=_BUDGET_HELP)

    p_doctor = subparsers.add_parser(
        "doctor", help="Check Python version, optional dependencies, config, and checkpoint state"
    )
    p_doctor.add_argument("--json", action="store_true", help="Emit machine-readable JSON instead of text")

    p_analyze = subparsers.add_parser(
        "analyze", help="Full task-intelligence decision: type, complexity, risk, action, and why"
    )
    p_analyze.add_argument("task", type=str, help="The task to analyze")
    p_analyze.add_argument("--budget", type=_budget_percentage, default=100.0, help=_BUDGET_HELP)
    p_analyze.add_argument(
        "--progress", type=float, default=None,
        help="Reported progress on the task, 0.0-1.0 (omit if genuinely unknown)",
    )
    p_analyze.add_argument("--json", action="store_true", help="Emit the GoldenBoyDecision protocol payload")
    p_analyze.add_argument("--quiet", action="store_true", help="Suppress the header banner")

    p_validate = subparsers.add_parser(
        "validate", help="Validate config, checkpoint, and local history data quality"
    )
    p_validate.add_argument("--json", action="store_true", help="Emit machine-readable JSON instead of text")
    p_validate.add_argument("--quiet", action="store_true", help="Suppress the header banner")

    p_replay = subparsers.add_parser(
        "replay", help="Backtest baseline policies against recorded (or exported) history"
    )
    p_replay.add_argument(
        "--dataset", type=str, default=None,
        help="Path to a history JSONL file (default: this project's .goldenboy/history.jsonl)",
    )
    p_replay.add_argument("--json", action="store_true", help="Emit machine-readable JSON instead of a table")
    p_replay.add_argument("--quiet", action="store_true", help="Suppress non-essential notes")

    p_report = subparsers.add_parser(
        "report",
        help="Record actual execution telemetry for a task Golden Boy previously analyzed",
    )
    p_report.add_argument(
        "--outcome", type=str, default=None, choices=sorted(VALID_OUTCOMES),
        help="What the execution concluded with (required unless --json-file is given)",
    )
    p_report.add_argument(
        "--verification-status", dest="verification_status", type=str, default=None,
        choices=sorted(VALID_VERIFICATION_STATUSES),
        help="Whether the outcome was actually backed by collected evidence (e.g. a real test run)",
    )
    p_report.add_argument("--failure-reason", dest="failure_reason", type=str, default=None)
    p_report.add_argument("--task-id", dest="task_id", type=str, default=None)
    p_report.add_argument("--execution-id", dest="execution_id", type=str, default=None)
    p_report.add_argument(
        "--task-type", dest="task_type", type=str, default=None,
        help="Echo of the task_type from the original 'goldenboy analyze' decision, for calibration",
    )
    p_report.add_argument(
        "--estimated-cost-percentage", dest="estimated_cost_percentage", type=float, default=None,
        help="Echo of estimated_cost_percentage from the original 'goldenboy analyze' decision",
    )
    p_report.add_argument(
        "--estimated-cost-confidence", dest="estimated_cost_confidence", type=float, default=None,
    )
    p_report.add_argument("--actual-input-tokens", dest="actual_input_tokens", type=int, default=None)
    p_report.add_argument("--actual-output-tokens", dest="actual_output_tokens", type=int, default=None)
    p_report.add_argument(
        "--actual-total-tokens", dest="actual_total_tokens", type=int, default=None,
        help="Used with --estimated-cost-percentage to compute calibration error",
    )
    p_report.add_argument("--actual-cost-usd", dest="actual_cost_usd", type=float, default=None)
    p_report.add_argument("--duration-seconds", dest="duration_seconds", type=float, default=None)
    p_report.add_argument("--tool-calls", dest="tool_calls", type=int, default=None)
    p_report.add_argument("--files-touched", dest="files_touched", type=int, default=None)
    p_report.add_argument("--lines-added", dest="lines_added", type=int, default=None)
    p_report.add_argument("--lines-removed", dest="lines_removed", type=int, default=None)
    p_report.add_argument("--tests-run", dest="tests_run", type=int, default=None)
    p_report.add_argument("--tests-passed", dest="tests_passed", type=int, default=None)
    p_report.add_argument("--tests-failed", dest="tests_failed", type=int, default=None)
    p_report.add_argument("--retry-count", dest="retry_count", type=int, default=None)
    p_report.add_argument(
        "--json-file", dest="json_file", type=str, default=None,
        help="Read the full telemetry record from a JSON file instead of the flags above",
    )
    p_report.add_argument("--json", action="store_true", help="Emit the recorded record as JSON")
    p_report.add_argument("--quiet", action="store_true", help="Suppress the confirmation line")

    p_calibrate = subparsers.add_parser(
        "calibrate",
        help="Compare estimated vs. actual cost (MAE/RMSE/bias) over recorded execution telemetry",
    )
    p_calibrate.add_argument(
        "--dataset", type=str, default=None,
        help="Path to a telemetry JSONL file (default: this project's .goldenboy/telemetry.jsonl)",
    )
    p_calibrate.add_argument("--json", action="store_true", help="Emit machine-readable JSON instead of text")
    p_calibrate.add_argument("--quiet", action="store_true", help="Suppress non-essential notes")

    p_benchmark = subparsers.add_parser(
        "benchmark", help="Measure estimator/risk-engine/CLI-startup latency on this machine, now"
    )
    p_benchmark.add_argument("--json", action="store_true", help="Emit machine-readable JSON instead of text")

    p_export = subparsers.add_parser(
        "export", help="Export config, checkpoint, and history as one reproducible JSON document"
    )
    p_export.add_argument("--output", type=str, default=None, help="Write to this path instead of stdout")
    p_export.add_argument("--quiet", action="store_true", help="Suppress the 'Exported to ...' confirmation")

    p_policy = subparsers.add_parser(
        "policy", help="Policy Engine: evaluate one action (ALLOW/DENY/REQUIRE_APPROVAL), code-enforced"
    )
    p_policy.add_argument(
        "tool", type=str, help="Tool/action name being requested (e.g. 'bash', 'file_write')"
    )
    p_policy.add_argument(
        "--command", dest="shell_command", type=str, default=None,
        help="Shell command text, if this action runs one",
    )
    p_policy.add_argument(
        "--path", dest="paths", action="append", default=[],
        help="A file path this action touches (repeatable)",
    )
    p_policy.add_argument("--estimated-cost-percentage", type=float, default=0.0)
    p_policy.add_argument(
        "--session-calls", type=int, default=0,
        help="How many times this tool has already been called this session",
    )
    p_policy.add_argument("--session-spent-percentage", type=float, default=0.0)
    p_policy.add_argument("--day-spent-percentage", type=float, default=0.0)
    p_policy.add_argument(
        "--policy-file", type=str, default=None,
        help="Path to a policy config JSON file (default: .goldenboy/policy.json)",
    )
    p_policy.add_argument("--task-id", type=str, default=None)
    p_policy.add_argument("--audit", action="store_true", help="Also record this decision to the audit log")
    p_policy.add_argument("--json", action="store_true")

    p_route = subparsers.add_parser(
        "route", help="Model Router: map task complexity + budget risk to a provider-neutral tier"
    )
    p_route.add_argument("task", type=str, help="The task to route")
    p_route.add_argument("--budget", type=_budget_percentage, default=100.0, help=_BUDGET_HELP)
    p_route.add_argument(
        "--router-file", type=str, default=None,
        help="Path to a router config JSON file mapping tiers to real model names "
        "(default: .goldenboy/router.json)",
    )
    p_route.add_argument("--json", action="store_true")
    p_route.add_argument("--quiet", action="store_true", help="Suppress the header banner")

    p_plan_route = subparsers.add_parser(
        "plan-route",
        help="Adaptive Model Router: preview a real RoutingPlan (provider, model, token "
        "budget, estimated cost, fallback chain) from real ModelRegistry pricing -- "
        "distinct from 'route', which previews the old provider-neutral ModelTier decision",
    )
    p_plan_route.add_argument("task", type=str, help="The task/prompt to route")
    p_plan_route.add_argument(
        "--available-budget-usd", type=float, default=1.0,
        help="Caller-supplied USD budget for this task (default: 1.0)",
    )
    p_plan_route.add_argument(
        "--task-type", type=str, default=None,
        help="Override the auto-classified task type",
    )
    p_plan_route.add_argument(
        "--strategy", type=str, default=None, choices=["cost_first", "quality_first", "adaptive"],
        help="Override .goldenboy/adaptive_router.json's strategy for this call",
    )
    p_plan_route.add_argument(
        "--min-quality", type=str, default="fast", choices=["fast", "balanced", "frontier"],
        help="Minimum ModelSpec.quality_class required (default: fast)",
    )
    p_plan_route.add_argument("--requires-tools", action="store_true")
    p_plan_route.add_argument("--requires-vision", action="store_true")
    p_plan_route.add_argument("--requires-structured-output", action="store_true")
    p_plan_route.add_argument("--json", action="store_true")
    p_plan_route.add_argument("--quiet", action="store_true", help="Suppress the header banner")

    p_audit = subparsers.add_parser("audit", help="Show recent Audit Log entries")
    p_audit.add_argument("--limit", type=int, default=20, help="Show at most this many recent entries")
    p_audit.add_argument("--json", action="store_true")

    p_spend = subparsers.add_parser(
        "spend", help="Budget ledger: record/inspect session- and day-level token spend against a limit"
    )
    p_spend.add_argument("action", choices=["record", "status", "reset-session"])
    p_spend.add_argument("--label", type=str, default=None, help="Required for 'record'")
    p_spend.add_argument("--task-type", type=str, default=None)
    p_spend.add_argument("--estimated-tokens", type=int, default=None, help="Required for 'record'")
    p_spend.add_argument("--actual-tokens", type=int, default=None)
    p_spend.add_argument(
        "--budget-limit", type=int, default=None,
        help="Token limit for the reported window; omit to report totals without an enforced limit",
    )
    p_spend.add_argument("--window", choices=["session", "daily", "all"], default="session")
    p_spend.add_argument("--json", action="store_true")

    p_snapshot = subparsers.add_parser(
        "snapshot",
        help="Git-based checkpoint/verify/rollback of working-tree changes "
        "(distinct from the task-plan checkpoint shown by 'goldenboy status')",
    )
    p_snapshot.add_argument("action", choices=["create", "verify", "rollback", "list"])
    p_snapshot.add_argument("--label", type=str, default="")
    p_snapshot.add_argument(
        "--check", dest="checks", action="append", default=[],
        help="A command to run for 'verify' (repeatable, e.g. --check 'pytest tests/' --check mypy)",
    )
    p_snapshot.add_argument(
        "--id", dest="snapshot_id", type=str, default=None,
        help="Snapshot id for 'rollback' (default: latest)",
    )
    p_snapshot.add_argument(
        "--rollback-on-fail", action="store_true",
        help="With 'verify': automatically roll back to the latest snapshot if verification fails",
    )
    p_snapshot.add_argument("--repo-dir", type=str, default=".")
    p_snapshot.add_argument("--json", action="store_true")

    p_loop = subparsers.add_parser(
        "loop",
        help="Loop detection: record an attempt and check whether the same signature repeated too often",
    )
    p_loop.add_argument("action", choices=["record", "status", "reset"])
    p_loop.add_argument("--tool", type=str, default=None, help="Required for 'record'")
    p_loop.add_argument(
        "--args", dest="args_summary", type=str, default="", help="Short summary of the arguments used"
    )
    p_loop.add_argument(
        "--error", dest="error_summary", type=str, default="",
        help="Short summary of the resulting error, if any",
    )
    p_loop.add_argument(
        "--threshold", type=int, default=None, help="Override GoldenBoyConfig.loop_repeat_threshold"
    )
    p_loop.add_argument("--json", action="store_true")

    p_failure = subparsers.add_parser(
        "failure", help="Failure memory: record/list/resolve/find-similar past task failures"
    )
    p_failure.add_argument("action", choices=["record", "list", "resolve", "similar"])
    p_failure.add_argument("--cause", type=str, default=None, help="Required for 'record' and 'similar'")
    p_failure.add_argument("--task-type", dest="task_type", type=str, default=None)
    p_failure.add_argument("--signature", type=str, default=None, help="Required for 'resolve'")
    p_failure.add_argument("--resolution", type=str, default=None, help="Required for 'resolve'")
    p_failure.add_argument(
        "--min-similarity", type=float, default=0.4, help="Threshold for 'similar' (0.0-1.0)"
    )
    p_failure.add_argument(
        "--category", type=str, default=None,
        choices=[c.value for c in FailureCategory],
        help="Override the auto-classified category for 'record' (default: classified from --cause)",
    )
    p_failure.add_argument("--json", action="store_true")

    p_risk = subparsers.add_parser(
        "risk",
        help="Risk Budget: cumulative point-based risk accounting, distinct from budget/policy "
        "(record an operation, check status, or reset the session)",
    )
    p_risk.add_argument("action", choices=["record", "status", "reset"])
    p_risk.add_argument("--operation", type=str, default=None, help="Required for 'record'")
    p_risk.add_argument(
        "--repeat-count", dest="repeat_count", type=int, default=1,
        help="How many times this same signature has now occurred (e.g. from 'goldenboy loop record' "
        "or a failure's attempt_count) -- repeats beyond the first cost extra, per config",
    )
    p_risk.add_argument(
        "--config-file", dest="config_file", type=str, default=None,
        help="Path to a risk-budget config JSON file (default: .goldenboy/risk_budget.json)",
    )
    p_risk.add_argument("--json", action="store_true")

    p_trace = subparsers.add_parser(
        "trace",
        help="Execution Trace: every recorded Audit Log entry for one task, in order "
        "(distinct from 'goldenboy audit', which shows recent entries unfiltered)",
    )
    p_trace.add_argument("task_id", type=str, help="The task_id to trace")
    p_trace.add_argument("--json", action="store_true")

    p_heartbeat = subparsers.add_parser(
        "heartbeat",
        help="Experimental: cheap local check for whether anything needs attention "
        "(no LLM call, not a background daemon — see README.md)",
    )
    p_heartbeat.add_argument(
        "--budget", type=float, default=None, help="Current remaining budget percentage, if known"
    )
    p_heartbeat.add_argument(
        "--previous-budget", dest="previous_budget", type=float, default=None,
        help="The remaining budget percentage as of the last check, to detect a change",
    )
    p_heartbeat.add_argument("--json", action="store_true")

    return parser
