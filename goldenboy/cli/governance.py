"""Policy, routing, audit/trace, spending and heartbeat commands."""
import json as json_module
import sys
from dataclasses import asdict, replace

from goldenboy.adapters.mock import MockProvider
from goldenboy.cli.common import _display_task, _require_nonblank_task
from goldenboy.core.adaptive_router import (
    AdaptiveModelRouter,
    AdaptiveRouterConfig,
    CapabilityRequirements,
)
from goldenboy.core.audit import AuditStore
from goldenboy.core.budget import Budget
from goldenboy.core.decision_engine import DecisionEngine, _complexity_label
from goldenboy.core.errors import GoldenBoyError
from goldenboy.core.estimator import Estimator
from goldenboy.core.governance import ActionRequest, PolicyConfig, PolicyEngine, PolicyVerdict
from goldenboy.core.heartbeat import check as heartbeat_check
from goldenboy.core.risk import ExecutionMode
from goldenboy.core.router import ModelRouter, RouterConfig
from goldenboy.core.spending import (
    SessionMarker,
    SpendEntry,
    SpendingStore,
    filter_since,
    filter_today,
    summarize,
)
from goldenboy.core.task_classifier import TaskClassifier


def policy_cmd(args):
    try:
        config = PolicyConfig.load(args.policy_file) if args.policy_file else PolicyConfig.load()
    except GoldenBoyError as e:
        print(f"error: {e}", file=sys.stderr)
        raise SystemExit(1)

    audit_store = AuditStore() if args.audit else None
    engine = PolicyEngine(config=config, audit_store=audit_store)
    request = ActionRequest(
        tool=args.tool,
        command=args.shell_command,
        file_paths=args.paths,
        estimated_cost_percentage=args.estimated_cost_percentage,
        session_calls_for_tool=args.session_calls,
        session_spent_percentage=args.session_spent_percentage,
        day_spent_percentage=args.day_spent_percentage,
    )
    result = engine.evaluate(request, task_id=args.task_id)

    if args.json:
        payload = {
            "verdict": result.verdict.value,
            "check": result.check,
            "reason_code": result.reason_code,
            "reason": result.reason,
            "matched_rule": result.matched_rule,
        }
        print(json_module.dumps(payload, indent=2))
    else:
        print(f"Verdict: {result.verdict.value.upper()}")
        print(f"Check:   {result.check}")
        print(f"Reason:  {result.reason} ({result.reason_code})")
        if result.matched_rule:
            print(f"Matched: {result.matched_rule}")

    if result.verdict == PolicyVerdict.DENY:
        raise SystemExit(1)
    if result.verdict == PolicyVerdict.REQUIRE_APPROVAL:
        raise SystemExit(2)


def route_cmd(args):
    _require_nonblank_task(args.task, "route")
    provider = MockProvider(initial_percentage=args.budget)
    engine = DecisionEngine()
    decision = engine.decide(args.task, provider)

    try:
        router_config = RouterConfig.load(args.router_file) if args.router_file else RouterConfig.load()
    except GoldenBoyError as e:
        print(f"error: {e}", file=sys.stderr)
        raise SystemExit(1)
    router = ModelRouter(config=router_config)
    routing = router.route(decision.task.complexity_label, ExecutionMode(decision.risk.mode))

    if args.json:
        print(json_module.dumps(routing.to_dict(), indent=2))
        return

    if not args.quiet:
        print(f"--- Golden Boy Model Router: '{_display_task(args.task)}' ---")
    print(f"Complexity:   {routing.complexity_label} -> tier '{routing.complexity_tier.value}'")
    print(f"Budget risk:  {routing.execution_mode} -> cap '{routing.budget_cap_tier.value}'")
    print(f"Routed tier:  {routing.tier.value.upper()}")
    model_note = routing.model_name or (
        "(unconfigured — map tiers to real model names in .goldenboy/router.json)"
    )
    print(f"Model:        {model_note}")
    print(f"Reason:       {routing.reason}")


def plan_route_cmd(args):
    """Preview an `AdaptiveModelRouter` routing plan (Stage 2 -- real
    `ModelRegistry` pricing, not the old provider-neutral `ModelTier`
    router shown by `goldenboy route`). Read-only: never calls a provider,
    never touches the Policy Engine or spending ledger."""
    _require_nonblank_task(args.task, "plan-route")

    classifier = TaskClassifier()
    classification = classifier.classify(args.task)
    task_type = args.task_type or classification.task_type.value

    estimator = Estimator()
    estimate = estimator.estimate_task(args.task)
    complexity_label = _complexity_label(estimate.complexity_score)

    try:
        router_config = (
            replace(AdaptiveRouterConfig.load(), strategy=args.strategy)
            if args.strategy
            else AdaptiveRouterConfig.load()
        )
    except GoldenBoyError as e:
        print(f"error: {e}", file=sys.stderr)
        raise SystemExit(1)

    router = AdaptiveModelRouter(config=router_config)
    capability_requirements = CapabilityRequirements(
        requires_tools=args.requires_tools,
        requires_vision=args.requires_vision,
        requires_structured_output=args.requires_structured_output,
    )
    plan = router.route(
        task_type=task_type,
        complexity_label=complexity_label,
        capability_requirements=capability_requirements,
        min_quality=args.min_quality,
        available_budget_usd=args.available_budget_usd,
        estimated_input_tokens=estimate.prompt_tokens,
        estimated_output_tokens=router_config.output_budget(estimate.estimated_output_tokens),
    )

    if args.json:
        print(json_module.dumps(plan.to_dict(), indent=2))
        return

    if not args.quiet:
        print(f"--- Golden Boy Adaptive Routing Plan: '{_display_task(args.task)}' ---")
    print(f"Task type:    {plan.task_type} (complexity: {plan.complexity})")
    print(f"Strategy:     {router_config.strategy}")
    model_note = (
        f"{plan.provider}:{plan.model}" if plan.provider and plan.model else "(none -- see Reason)"
    )
    print(f"Model:        {model_note}")
    print(f"Fits budget:  {plan.fits_budget}")
    print(f"Token budget: {plan.input_budget_tokens} input / {plan.output_budget_tokens} output")
    cost_note = f"${plan.estimated_cost:.6f}" if plan.estimated_cost is not None else "(n/a)"
    print(f"Est. cost:    {cost_note}")
    if plan.fallback_chain:
        chain = " -> ".join(f"{p}:{m}" for p, m in plan.fallback_chain)
        print(f"Fallbacks:    {chain}")
    else:
        print("Fallbacks:    (none)")
    print(f"Reason:       {plan.reasoning}")


def audit_cmd(args):
    store = AuditStore()
    result = store.load_events()
    entries = result.events[-args.limit:] if args.limit > 0 else result.events

    if args.json:
        payload = {
            "total_lines": result.total_lines,
            "corrupted_lines": result.corrupted_lines,
            "entries": [e.to_dict() for e in entries],
        }
        print(json_module.dumps(payload, indent=2))
        return

    if not entries:
        print("No audit entries recorded yet.")
        return
    for i, entry in enumerate(entries):
        if i:
            print()
        print(entry.render())


def spend_cmd(args):
    store = SpendingStore()
    marker = SessionMarker()

    if args.action == "reset-session":
        started = marker.reset()
        if args.json:
            print(json_module.dumps({"session_start": started}, indent=2))
        else:
            print(f"Session reset. New session start: {started}")
        return

    if args.action == "record":
        if args.label is None or args.estimated_tokens is None:
            print("error: 'spend record' requires --label and --estimated-tokens", file=sys.stderr)
            raise SystemExit(1)
        try:
            entry = SpendEntry.create(
                label=args.label,
                estimated_tokens=args.estimated_tokens,
                actual_tokens=args.actual_tokens,
                task_type=args.task_type,
            )
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            raise SystemExit(1)
        store.append(entry)

    result = store.load_events()
    if args.window == "session":
        entries = filter_since(result.entries, marker.get_or_create())
    elif args.window == "daily":
        entries = filter_today(result.entries)
    else:
        entries = result.entries

    ledger = summarize(entries, limit_tokens=args.budget_limit, window=args.window)

    if args.json:
        print(json_module.dumps(asdict(ledger), indent=2))
    else:
        print(ledger.render())

    if ledger.over_limit:
        raise SystemExit(1)


def trace_cmd(args):
    store = AuditStore()
    entries = store.trace(args.task_id)

    if args.json:
        payload = {"task_id": args.task_id, "entries": [e.to_dict() for e in entries]}
        print(json_module.dumps(payload, indent=2))
        return

    if not entries:
        print(f"No audit entries recorded for task_id '{args.task_id}'.")
        return
    print(f"--- Execution Trace: '{args.task_id}' ({len(entries)} event(s)) ---")
    for i, entry in enumerate(entries):
        if i:
            print()
        print(entry.render())


def heartbeat_cmd(args):
    budget_obj = None
    if args.budget is not None:
        budget_obj = Budget(remaining_percentage=args.budget, source="cli")

    result = heartbeat_check(budget=budget_obj, previous_budget_percentage=args.previous_budget)

    if args.json:
        print(json_module.dumps(asdict(result), indent=2))
        return

    print(f"Should wake: {result.should_wake}")
    for reason in result.reasons:
        print(f"  - {reason}")
