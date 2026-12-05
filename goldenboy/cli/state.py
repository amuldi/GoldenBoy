"""Commands over persisted state: snapshots, loops, failures, risk budget."""
import json as json_module
import sys
from dataclasses import asdict

from goldenboy.core.errors import GoldenBoyError
from goldenboy.core.failure_memory import FailureCategory, FailureMemoryStore
from goldenboy.core.governance import PolicyVerdict
from goldenboy.core.loop_detection import LoopDetector
from goldenboy.core.risk_budget import RiskBudgetConfig, RiskBudgetEngine, RiskBudgetError
from goldenboy.core.snapshot import SnapshotError, SnapshotManager


def _backup_note(mgr: SnapshotManager) -> str:
    if not mgr.last_backup_sha:
        return ""
    return f" Overwritten changes saved; recover with: git checkout {mgr.last_backup_sha[:12]} -- ."


def snapshot_cmd(args):
    mgr = SnapshotManager(repo_dir=args.repo_dir)

    if args.action == "create":
        try:
            snap = mgr.create(label=args.label)
        except SnapshotError as e:
            print(f"error: {e}", file=sys.stderr)
            raise SystemExit(1)
        if args.json:
            print(json_module.dumps(snap.to_dict(), indent=2))
        else:
            state = "clean tree" if snap.clean else "dirty tree captured"
            print(f"Snapshot {snap.id} created ({state}) at HEAD {snap.head_sha[:12]}.")
        return

    if args.action == "list":
        snaps = mgr.list()
        if args.json:
            print(json_module.dumps([s.to_dict() for s in snaps], indent=2))
            return
        if not snaps:
            print("No snapshots recorded yet.")
            return
        for s in snaps:
            print(f"{s.id}  {s.created_at}  {'clean' if s.clean else 'dirty'}  {s.label}")
        return

    if args.action == "verify":
        if not args.checks:
            print("error: 'snapshot verify' requires at least one --check", file=sys.stderr)
            raise SystemExit(1)
        result = mgr.verify(args.checks)
        if args.json:
            print(json_module.dumps(asdict(result), indent=2))
        else:
            print(result.render())

        if not result.passed:
            if args.rollback_on_fail:
                try:
                    target = mgr.rollback()
                    print(f"Rolled back to snapshot {target.id}.{_backup_note(mgr)}")
                except SnapshotError as e:
                    print(f"error: rollback failed: {e}", file=sys.stderr)
            raise SystemExit(1)
        return

    if args.action == "rollback":
        target = None
        if args.snapshot_id:
            target = mgr.get(args.snapshot_id)
            if target is None:
                print(f"error: no snapshot with id '{args.snapshot_id}'", file=sys.stderr)
                raise SystemExit(1)
        try:
            restored = mgr.rollback(target)
        except SnapshotError as e:
            print(f"error: {e}", file=sys.stderr)
            raise SystemExit(1)
        if args.json:
            payload = {**restored.to_dict(), "backup_sha": mgr.last_backup_sha}
            print(json_module.dumps(payload, indent=2))
        else:
            print(f"Rolled back to snapshot {restored.id} ({restored.label}).{_backup_note(mgr)}")


def loop_cmd(args):
    detector = LoopDetector(threshold=args.threshold)

    if args.action == "reset":
        detector.reset()
        if args.json:
            print(json_module.dumps({"reset": True}, indent=2))
        else:
            print("Loop-detection state cleared.")
        return

    if args.action == "status":
        entries = detector.status()
        if args.json:
            print(json_module.dumps({sig: asdict(e) for sig, e in entries.items()}, indent=2))
            return
        if not entries:
            print("No tracked signatures.")
            return
        for e in entries.values():
            print(
                f"{e.tool}: count={e.count} "
                f"(signature={e.signature}, first={e.first_seen}, last={e.last_seen})"
            )
        return

    if args.action == "record":
        if not args.tool:
            print("error: 'loop record' requires --tool", file=sys.stderr)
            raise SystemExit(1)
        result = detector.record(args.tool, args.args_summary, args.error_summary)
        if args.json:
            print(json_module.dumps(asdict(result), indent=2))
        else:
            print(f"Signature {result.signature} ({result.tool}): {result.count}/{result.threshold}")
            print(result.recommendation)
        if result.should_stop:
            raise SystemExit(1)


def failure_cmd(args):
    store = FailureMemoryStore()

    if args.action == "record":
        if not args.cause:
            print("error: 'failure record' requires --cause", file=sys.stderr)
            raise SystemExit(1)
        category = None
        if args.category:
            try:
                category = FailureCategory(args.category)
            except ValueError:
                valid = ", ".join(c.value for c in FailureCategory)
                print(f"error: --category must be one of: {valid}", file=sys.stderr)
                raise SystemExit(1)
        record = store.record(args.cause, task_type=args.task_type, category=category)
        if args.json:
            print(json_module.dumps(record.to_dict(), indent=2))
        else:
            print(
                f"Recorded (signature={record.signature}, attempt_count={record.attempt_count}, "
                f"category={record.category})."
            )
        return

    if args.action == "resolve":
        if not args.signature or not args.resolution:
            print("error: 'failure resolve' requires --signature and --resolution", file=sys.stderr)
            raise SystemExit(1)
        record = store.resolve(args.signature, args.resolution)
        if record is None:
            print(f"error: no failure record with signature '{args.signature}'", file=sys.stderr)
            raise SystemExit(1)
        if args.json:
            print(json_module.dumps(record.to_dict(), indent=2))
        else:
            print(f"Marked resolved (signature={record.signature}).")
        return

    if args.action == "list":
        records = store.load_all()
        if args.json:
            print(json_module.dumps([r.to_dict() for r in records], indent=2))
            return
        if not records:
            print("No failure records yet.")
            return
        for r in records:
            status = "resolved" if r.resolved else "open"
            print(f"{r.signature}  attempts={r.attempt_count}  [{status}]  ({r.category})  {r.cause_summary}")
        return

    if args.action == "similar":
        if not args.cause:
            print("error: 'failure similar' requires --cause", file=sys.stderr)
            raise SystemExit(1)
        similar = store.find_similar(args.cause, min_similarity=args.min_similarity)
        if args.json:
            payload = [{"similarity": s.similarity, "record": s.record.to_dict()} for s in similar]
            print(json_module.dumps(payload, indent=2))
            return
        if not similar:
            print("No similar past failures found.")
            return
        for s in similar:
            print(
                f"[{s.similarity:.2f}] {s.record.signature}  "
                f"attempts={s.record.attempt_count}  {s.record.cause_summary}"
            )


def risk_cmd(args):
    try:
        config = RiskBudgetConfig.load(args.config_file) if args.config_file else RiskBudgetConfig.load()
    except GoldenBoyError as e:
        print(f"error: {e}", file=sys.stderr)
        raise SystemExit(1)
    engine = RiskBudgetEngine(config=config)

    if args.action == "reset":
        engine.reset()
        if args.json:
            print(json_module.dumps({"reset": True}, indent=2))
        else:
            print("Risk budget reset to initial value.")
        return

    if args.action == "status":
        state = engine.status()
        if args.json:
            print(json_module.dumps(state.to_dict(), indent=2))
            return
        print(f"Remaining risk budget: {state.remaining:.1f} (of {config.initial_budget:.1f})")
        print(f"Operations recorded:   {state.operations_recorded}")
        print(f"Total deducted:        {state.total_deducted:.1f}")
        if state.last_operation:
            print(f"Last operation:        {state.last_operation} (at {state.last_updated})")
        return

    if args.action == "record":
        if not args.operation:
            print("error: 'risk record' requires --operation", file=sys.stderr)
            raise SystemExit(1)
        try:
            result = engine.record(args.operation, repeat_count=args.repeat_count)
        except (ValueError, RiskBudgetError) as e:
            print(f"error: {e}", file=sys.stderr)
            raise SystemExit(1)

        if args.json:
            print(json_module.dumps(result.to_dict(), indent=2))
        else:
            print(f"Verdict:  {result.verdict.value.upper()}")
            print(f"Weight:   -{result.weight_applied:.1f} (operation: {result.operation})")
            print(f"Remaining: {result.remaining:.1f}")
            print(f"Reason:   {result.reason}")

        if result.verdict == PolicyVerdict.DENY:
            raise SystemExit(1)
        if result.verdict == PolicyVerdict.REQUIRE_APPROVAL:
            raise SystemExit(2)
