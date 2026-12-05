"""Budget status, planning, the demo run/resume loop, and `doctor`."""
import importlib.util
import json as json_module
import os
import sys

from goldenboy.adapters.mock import MockProvider
from goldenboy.cli.common import _display_task, _print_budget, _require_nonblank_task
from goldenboy.core.checkpoint import CheckpointManager
from goldenboy.core.config import GoldenBoyConfig
from goldenboy.core.errors import GoldenBoyError
from goldenboy.core.estimator import Estimator
from goldenboy.core.executor import AdaptiveExecutor
from goldenboy.core.priorities import ExecutionUnit, Priority
from goldenboy.core.risk import RiskEngine


def create_example_plan():
    """An illustrative plan used by the CLI demo commands.

    Golden Boy does not (yet) decompose an arbitrary natural-language task
    into concrete ExecutionUnits automatically — that requires an agent's
    own reasoning (see skills/goldenboy/SKILL.md for the prompt-level
    approach, or define ExecutionUnits yourself via the Python API for a
    real plan). This fixed example exists only to demonstrate how a plan
    is *adapted* once a risk mode is known; the units below don't come
    from whatever task string you pass to `plan`/`run`.
    """
    return [
        ExecutionUnit("1", "Core feature implementation", Priority.P0, estimated_cost=10.0),
        ExecutionUnit("2", "Critical integration tests", Priority.P1, estimated_cost=8.0),
        ExecutionUnit("3", "Secondary cleanup", Priority.P2, estimated_cost=5.0),
        ExecutionUnit("4", "Animations / visual polish", Priority.P3, estimated_cost=4.0),
        ExecutionUnit("5", "Full documentation pass", Priority.P4, estimated_cost=6.0),
    ]


def status_cmd(args):
    provider = MockProvider(initial_percentage=args.budget)
    budget = provider.get_available_budget()

    if getattr(args, "json", False):
        cm = CheckpointManager()
        cp = cm.load()
        payload = {
            "remaining_percentage": budget.remaining_percentage,
            "usable_percentage": budget.usable_percentage,
            "is_exhausted": budget.is_exhausted(),
            "source": budget.source,
            "confidence": budget.confidence.value,
            "checkpoint": (
                {
                    "task_name": cp["task_name"],
                    "mode": cp["mode"],
                    "deferred_units": len([u for u in cp["plan"] if u.status == "deferred"]),
                }
                if cp
                else None
            ),
        }
        print(json_module.dumps(payload, indent=2))
        return

    print("--- Golden Boy Status ---")
    _print_budget(budget)
    if budget.is_exhausted():
        print("State: EXHAUSTED (Below safety margin)")
    else:
        print(f"Usable Budget:    {budget.usable_percentage:.2f}%")

    cm = CheckpointManager()
    cp = cm.load()
    if cp:
        print(f"\nCheckpoint found for task: '{cp['task_name']}' (mode: {cp['mode']})")
        if cp.get("created_at"):
            print(f"  Saved at: {cp['created_at']}")
        deferred = [u for u in cp["plan"] if u.status == "deferred"]
        print(f"  Deferred units: {len(deferred)}")
        if cp.get("next_recommended_action"):
            print(f"  Next: {cp['next_recommended_action']}")


def plan_cmd(args):
    _require_nonblank_task(args.task, "plan")
    provider = MockProvider(initial_percentage=args.budget)
    budget = provider.get_available_budget()

    # Real, task-text-driven estimate (this is the number that changes
    # with what you actually typed — the example plan below does not).
    estimator = Estimator()
    task_estimate = estimator.estimate_task(args.task)

    plan = create_example_plan()
    risk_engine = RiskEngine()
    mode = risk_engine.assess(budget, task_estimate)

    print(f"--- Execution Plan: '{_display_task(args.task)}' ---")
    _print_budget(budget)
    print(
        f"Estimated Cost (heuristic, based on prompt + relevant repo context + expected output): "
        f"{task_estimate.estimated_percentage:.2f}% (confidence: {task_estimate.confidence:.2f})"
    )
    print(f"Risk Assessment: {mode.name}\n")

    print("Example unit breakdown (illustrative, not derived from the task above):")
    for unit in plan:
        print(f"  [{unit.priority.name}] {unit.description} (Cost: {unit.estimated_cost}%)")


def run_cmd(args):
    _require_nonblank_task(args.task, "run")
    provider = MockProvider(initial_percentage=args.budget)
    executor = AdaptiveExecutor(provider)

    plan = create_example_plan()

    print(f"Starting Task: '{_display_task(args.task)}'")
    print(
        "Note: this uses the illustrative example plan (see 'goldenboy plan --help'); "
        "it does not decompose the task text above into real units."
    )
    result_msg, final_plan = executor.execute(args.task, plan)

    print("\n--- Result ---")
    print(result_msg)
    print("\nDeferred Work:")
    deferred = [u for u in final_plan if u.status == "deferred"]
    if not deferred:
        print("  None.")
    for d in deferred:
        print(f"  - [{d.priority.name}] {d.description}")


def resume_cmd(args):
    provider = MockProvider(initial_percentage=args.budget)
    executor = AdaptiveExecutor(provider)

    cm = CheckpointManager()
    state = cm.load()

    if not state:
        print("No checkpoint found.")
        return

    task_name = state["task_name"]
    plan = state["plan"]

    if not any(u.status == "deferred" for u in plan):
        print(f"Checkpoint for '{task_name}' has no deferred units — nothing to resume.")
        return

    # Reset deferred tasks to pending for resume
    for unit in plan:
        if unit.status == "deferred":
            unit.status = "pending"

    print(f"Resuming Task: '{task_name}'")
    result_msg, final_plan = executor.execute(task_name, plan)

    print("\n--- Resume Result ---")
    print(result_msg)


def doctor_cmd(args):
    """Real, verifiable diagnostics only — no invented health score. Each
    line reports something actually checked; nothing here is simulated."""
    as_json = getattr(args, "json", False)
    if not as_json:
        print("--- Golden Boy Doctor ---")
        print(f"Python: {sys.version.split()[0]}")

    # (extra name, importable module, env var to check presence of -- never
    # printed, only whether it's set)
    _providers = (
        ("tiktoken", "tiktoken", None, None),
        ("anthropic", "anthropic", "ANTHROPIC_API_KEY", "Anthropic"),
        ("openai", "openai", "OPENAI_API_KEY", "OpenAI"),
    )
    dependencies = {}
    for extra, module_name, env_var, display_name in _providers:
        installed = importlib.util.find_spec(module_name) is not None
        entry = {"installed": installed}
        if not as_json:
            print(f"Optional dependency '{extra}': {'installed' if installed else 'not installed'}")
        if installed and env_var:
            # Presence only -- never print/export the key's value.
            configured = bool(os.getenv(env_var))
            entry["api_key_configured"] = configured
            if not as_json:
                label = "configured" if configured else f"not configured ({env_var} not set)"
                print(f"  {display_name} API key: {label}")
        dependencies[extra] = entry

    try:
        config = GoldenBoyConfig.load()
        config_ok = True
        config_detail = {
            "safety_margin": config.safety_margin, "caution_ratio": config.caution_ratio,
            "base_cost_per_unit": config.base_cost_per_unit, "max_budget_tokens": config.max_budget_tokens,
            "stale_after_seconds": config.stale_after_seconds,
        }
        if not as_json:
            print(
                "Config: OK "
                f"(safety_margin={config.safety_margin}, caution_ratio={config.caution_ratio}, "
                f"base_cost_per_unit={config.base_cost_per_unit}, "
                f"max_budget_tokens={config.max_budget_tokens}, "
                f"stale_after_seconds={config.stale_after_seconds})"
            )
    except GoldenBoyError as e:
        config_ok = False
        config_detail = str(e)
        if not as_json:
            print(f"Config: ERROR — {e}")

    cm = CheckpointManager()
    checkpoint_ok = True
    checkpoint_detail = "none present"
    if os.path.exists(cm.checkpoint_file):
        try:
            state = cm.load()
            deferred = len([u for u in state["plan"] if u.status == "deferred"])
            checkpoint_detail = f"OK — task '{state['task_name']}', {deferred} unit(s) deferred"
            if not as_json:
                print(f"Checkpoint: {checkpoint_detail}")
        except GoldenBoyError as e:
            checkpoint_ok = False
            checkpoint_detail = str(e)
            if not as_json:
                print(f"Checkpoint: ERROR — {e}")
    elif not as_json:
        print("Checkpoint: none present")

    if as_json:
        payload = {
            "python": sys.version.split()[0],
            "dependencies": dependencies,
            "config": {"ok": config_ok, "detail": config_detail},
            "checkpoint": {"ok": checkpoint_ok, "detail": checkpoint_detail},
        }
        print(json_module.dumps(payload, indent=2))
