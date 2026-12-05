"""The `goldenboy` command line interface.

`main()` and `build_parser()` live here; command handlers are grouped in the
submodules.
"""
import logging
import sys

from goldenboy.cli.execution import doctor_cmd, plan_cmd, resume_cmd, run_cmd, status_cmd
from goldenboy.cli.governance import (
    audit_cmd,
    heartbeat_cmd,
    plan_route_cmd,
    policy_cmd,
    route_cmd,
    spend_cmd,
    trace_cmd,
)
from goldenboy.cli.intelligence import (
    analyze_cmd,
    benchmark_cmd,
    calibrate_cmd,
    export_cmd,
    replay_cmd,
    report_cmd,
    validate_cmd,
)
from goldenboy.cli.parser import build_parser
from goldenboy.cli.state import failure_cmd, loop_cmd, risk_cmd, snapshot_cmd
from goldenboy.core.errors import GoldenBoyError

__all__ = ["build_parser", "main"]


def main():
    parser = build_parser()
    args = parser.parse_args()

    quiet = getattr(args, "quiet", False)
    if quiet:
        log_level = logging.ERROR
    elif args.verbose:
        log_level = logging.INFO
    else:
        log_level = logging.WARNING
    logging.basicConfig(level=log_level, format="[%(name)s] %(message)s")

    try:
        if args.command == "status":
            status_cmd(args)
        elif args.command == "plan":
            plan_cmd(args)
        elif args.command == "run":
            run_cmd(args)
        elif args.command == "resume":
            resume_cmd(args)
        elif args.command == "doctor":
            doctor_cmd(args)
        elif args.command == "analyze":
            analyze_cmd(args)
        elif args.command == "validate":
            validate_cmd(args)
        elif args.command == "replay":
            replay_cmd(args)
        elif args.command == "report":
            report_cmd(args)
        elif args.command == "calibrate":
            calibrate_cmd(args)
        elif args.command == "benchmark":
            benchmark_cmd(args)
        elif args.command == "export":
            export_cmd(args)
        elif args.command == "policy":
            policy_cmd(args)
        elif args.command == "route":
            route_cmd(args)
        elif args.command == "plan-route":
            plan_route_cmd(args)
        elif args.command == "audit":
            audit_cmd(args)
        elif args.command == "spend":
            spend_cmd(args)
        elif args.command == "snapshot":
            snapshot_cmd(args)
        elif args.command == "loop":
            loop_cmd(args)
        elif args.command == "failure":
            failure_cmd(args)
        elif args.command == "risk":
            risk_cmd(args)
        elif args.command == "trace":
            trace_cmd(args)
        elif args.command == "heartbeat":
            heartbeat_cmd(args)
        else:
            parser.print_help()
    except GoldenBoyError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(1)
