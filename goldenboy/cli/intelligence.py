"""Task analysis, history, telemetry, calibration, benchmark and export commands."""
import json as json_module
import os
import sys
from dataclasses import asdict

from goldenboy.adapters.mock import MockProvider
from goldenboy.analytics import data_quality
from goldenboy.analytics.engine import analyze as run_analytics
from goldenboy.cli.common import _display_task, _require_nonblank_task
from goldenboy.core.benchmark import run_all as run_benchmark
from goldenboy.core.calibration import calibrate
from goldenboy.core.checkpoint import CheckpointManager
from goldenboy.core.config import GoldenBoyConfig
from goldenboy.core.decision_engine import DecisionEngine
from goldenboy.core.errors import GoldenBoyError
from goldenboy.core.history import HistoryStore
from goldenboy.core.telemetry import (
    ExecutionTelemetry,
    TelemetryStore,
)
from goldenboy.replay.engine import run_backtest


def _history_store_for(dataset_path):
    """Resolve a HistoryStore for either the default local log
    (`.goldenboy/history.jsonl`) or an explicit `--dataset` file path --
    same on-disk format, just pointed elsewhere, so no separate loader is
    needed for an exported/shared JSONL file."""
    if not dataset_path:
        return HistoryStore()
    directory = os.path.dirname(dataset_path) or "."
    filename = os.path.basename(dataset_path)
    return HistoryStore(history_dir=directory, filename=filename)


def analyze_cmd(args):
    _require_nonblank_task(args.task, "analyze")
    if args.progress is not None and not (0.0 <= args.progress <= 1.0):
        print(
            f"error: 'analyze' --progress must be within [0.0, 1.0] (got {args.progress!r}).",
            file=sys.stderr,
        )
        raise SystemExit(1)

    provider = MockProvider(initial_percentage=args.budget)
    engine = DecisionEngine()
    decision = engine.decide(args.task, provider, progress=args.progress)

    if args.json:
        print(decision.to_json())
        return

    if not args.quiet:
        print(f"--- Golden Boy Analysis: '{_display_task(args.task)}' ---")
    print(
        f"Task type:        {decision.task.task_type} "
        f"(confidence: {decision.task.task_type_confidence:.2f})"
    )
    if decision.task.secondary_task_types:
        print(f"Also detected:    {', '.join(decision.task.secondary_task_types)}")
    print(f"Complexity:       {decision.task.complexity_label} ({decision.task.complexity:.2f})")
    if decision.task.complexity_signals:
        print(f"Complexity signals: {', '.join(decision.task.complexity_signals)}")
    print(
        f"Estimated cost:   {decision.task.estimated_cost_percentage:.2f}% "
        f"(confidence: {decision.task.estimated_cost_confidence:.2f})"
    )
    print(
        f"Remaining usage:  {decision.usage.remaining_percentage:.2f}% "
        f"({decision.usage.confidence.lower()}, source: {decision.usage.source})"
    )
    print(f"Risk:             {decision.risk.mode} ({decision.risk.reason_code})")
    print(f"Decision:         {decision.action.upper()} (confidence: {decision.confidence:.2f})")
    print(f"Reason:           {decision.reason}")
    if decision.recommendation:
        print("Recommendation:")
        for step in decision.recommendation:
            print(f"  - {step}")


def validate_cmd(args):
    exit_code = 0

    try:
        config = GoldenBoyConfig.load()
        config_ok = True
        config_detail = (
            f"safety_margin={config.safety_margin}, caution_ratio={config.caution_ratio}, "
            f"base_cost_per_unit={config.base_cost_per_unit}, max_budget_tokens={config.max_budget_tokens}, "
            f"stale_after_seconds={config.stale_after_seconds}"
        )
    except GoldenBoyError as e:
        config_ok = False
        config_detail = str(e)
        exit_code = 1

    cm = CheckpointManager()
    checkpoint_ok = True
    checkpoint_detail = "none present"
    if os.path.exists(cm.checkpoint_file):
        try:
            state = cm.load()
            deferred = len([u for u in state["plan"] if u.status == "deferred"])
            checkpoint_detail = f"task '{state['task_name']}', {deferred} unit(s) deferred"
        except GoldenBoyError as e:
            checkpoint_ok = False
            checkpoint_detail = str(e)
            exit_code = 1

    report = data_quality.validate(HistoryStore())
    if report.status == "POOR":
        exit_code = 1

    if args.json:
        payload = {
            "config": {"ok": config_ok, "detail": config_detail},
            "checkpoint": {"ok": checkpoint_ok, "detail": checkpoint_detail},
            "history_quality": asdict(report),
        }
        print(json_module.dumps(payload, indent=2))
    else:
        if not args.quiet:
            print("--- Golden Boy Validate ---")
        print(f"Config:     {'OK' if config_ok else 'ERROR'} — {config_detail}")
        print(f"Checkpoint: {'OK' if checkpoint_ok else 'ERROR'} — {checkpoint_detail}")
        print()
        print(report.render())

    if exit_code:
        raise SystemExit(exit_code)


def replay_cmd(args):
    store = _history_store_for(args.dataset)
    result = store.load_events()
    report = run_backtest(result.events)

    if args.json:
        payload = {
            "dataset_size": report.dataset_size,
            "corrupted_lines": result.corrupted_lines,
            "policies": [asdict(m) for m in report.policies],
            "limitations": report.limitations,
        }
        print(json_module.dumps(payload, indent=2))
        return

    if not args.quiet and result.corrupted_lines:
        print(f"Note: {result.corrupted_lines} corrupted line(s) skipped while loading the dataset.\n")
    print(report.render())


def _telemetry_store_for(dataset_path):
    """Same resolution rule as `_history_store_for`, for
    `.goldenboy/telemetry.jsonl` (or an explicit `--dataset` file)."""
    if not dataset_path:
        return TelemetryStore()
    directory = os.path.dirname(dataset_path) or "."
    filename = os.path.basename(dataset_path)
    return TelemetryStore(history_dir=directory, filename=filename)


def report_cmd(args):
    """Records one `ExecutionTelemetry` event -- what an external agent
    actually observed after acting on a prior `goldenboy analyze` decision.
    See `goldenboy.core.telemetry` for the full field contract and why
    every field but `--outcome` is optional."""
    if args.json_file:
        try:
            with open(args.json_file, "r", encoding="utf-8") as f:
                data = json_module.load(f)
        except OSError as e:
            print(f"error: could not read '{args.json_file}': {e}", file=sys.stderr)
            raise SystemExit(1)
        except json_module.JSONDecodeError as e:
            print(f"error: '{args.json_file}' is not valid JSON: {e}", file=sys.stderr)
            raise SystemExit(1)
        if "final_outcome" not in data:
            print("error: telemetry JSON file is missing required field 'final_outcome'", file=sys.stderr)
            raise SystemExit(1)
        # schema_version/recorded_at/actual_cost_percentage are set by
        # create() itself (the last is derived, not an input) -- dropped
        # here so a file that happens to be a previously-recorded event's
        # own to_dict() output can still be re-ingested.
        _derived_only = ("schema_version", "recorded_at", "actual_cost_percentage")
        kwargs = {k: v for k, v in data.items() if k not in _derived_only}
    else:
        if not args.outcome:
            print("error: 'report' requires either --outcome or --json-file", file=sys.stderr)
            raise SystemExit(1)
        kwargs = dict(
            final_outcome=args.outcome,
            verification_status=args.verification_status,
            failure_reason=args.failure_reason,
            task_id=args.task_id,
            execution_id=args.execution_id,
            task_type=args.task_type,
            estimated_cost_percentage=args.estimated_cost_percentage,
            estimated_cost_confidence=args.estimated_cost_confidence,
            actual_input_tokens=args.actual_input_tokens,
            actual_output_tokens=args.actual_output_tokens,
            actual_total_tokens=args.actual_total_tokens,
            actual_cost_usd=args.actual_cost_usd,
            duration_seconds=args.duration_seconds,
            tool_calls=args.tool_calls,
            files_touched=args.files_touched,
            lines_added=args.lines_added,
            lines_removed=args.lines_removed,
            tests_run=args.tests_run,
            tests_passed=args.tests_passed,
            tests_failed=args.tests_failed,
            retry_count=args.retry_count,
        )

    try:
        event = ExecutionTelemetry.create(**kwargs)
    except (ValueError, TypeError) as e:
        print(f"error: invalid telemetry: {e}", file=sys.stderr)
        raise SystemExit(1)

    TelemetryStore().append(event)

    if args.json:
        print(json_module.dumps(event.to_dict(), indent=2))
    elif not args.quiet:
        detail = f"outcome={event.final_outcome}"
        if event.verification_status:
            detail += f", verification={event.verification_status}"
        if event.actual_cost_percentage is not None:
            detail += f", actual_cost={event.actual_cost_percentage:.2f}%"
        print(f"Recorded telemetry: {detail}")


def calibrate_cmd(args):
    store = _telemetry_store_for(args.dataset)
    result = store.load_events()
    report = calibrate(result.events)

    if args.json:
        payload = {
            "sample_count": len(result.events),
            "corrupted_lines": result.corrupted_lines,
            "excluded_missing_data": report.excluded_missing_data,
            "overall": asdict(report.overall),
            "by_task_type": {k: asdict(v) for k, v in report.by_task_type.items()},
        }
        print(json_module.dumps(payload, indent=2))
        return

    if not args.quiet and result.corrupted_lines:
        print(f"Note: {result.corrupted_lines} corrupted line(s) skipped while loading the dataset.\n")
    print(report.render())


def benchmark_cmd(args):
    report = run_benchmark()
    if args.json:
        payload = asdict(report)
        print(json_module.dumps(payload, indent=2))
        return
    print(report.render())


def export_cmd(args):
    cm = CheckpointManager()
    checkpoint_state = None
    if os.path.exists(cm.checkpoint_file):
        try:
            state = cm.load()
            checkpoint_state = {
                "task_name": state["task_name"],
                "mode": state["mode"],
                "created_at": state.get("created_at"),
                "units": [
                    {
                        "id": u.id, "description": u.description,
                        "priority": u.priority.name, "status": u.status,
                    }
                    for u in state["plan"]
                ],
            }
        except GoldenBoyError:
            checkpoint_state = None

    config = GoldenBoyConfig.load()
    store = HistoryStore()
    load_result = store.load_events()
    quality = data_quality.validate(store)
    analytics_report = run_analytics(store)

    payload = {
        "config": asdict(config),
        "checkpoint": checkpoint_state,
        "history": {
            "quality": asdict(quality),
            "analytics": asdict(analytics_report),
            "events": [e.to_dict() for e in load_result.events],
        },
    }

    text = json_module.dumps(payload, indent=2)
    if args.output:
        try:
            with open(args.output, "w", encoding="utf-8") as f:
                f.write(text)
        except OSError as e:
            print(f"error: could not write '{args.output}': {e}", file=sys.stderr)
            raise SystemExit(1)
        if not args.quiet:
            print(f"Exported to {args.output}")
    else:
        print(text)
