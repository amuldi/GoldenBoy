"""Regressions for the v1.2.0 execution-layer fixes: the routed model is the
one actually called, output budgets are usable, spend never escalates past
the caller's budget, and no retired model is registered."""
import pytest

from goldenboy.adapters.base import GenerationResult, ProviderAdapter
from goldenboy.core.audit import AuditStore
from goldenboy.core.budget import Budget, UsageConfidence
from goldenboy.core.model_registry import ModelRegistry, ModelSpec
from goldenboy.core.spending import SpendingStore
from goldenboy.goldenboy import GoldenBoy, GoldenBoyRunError


class RecordingAdapter(ProviderAdapter):
    provider_name = "anthropic"
    model = "adapter-default-model"

    def __init__(self, input_tokens=5, output_tokens=8, truncated=False):
        self.calls = []
        self.usage = (input_tokens, output_tokens)
        self.truncated = truncated

    def get_available_budget(self):
        return Budget(remaining_percentage=100.0, source="fake", confidence=UsageConfidence.EXACT)

    def generate(self, prompt, *, max_output_tokens, reasoning_effort=None, model=None):
        self.calls.append((model, max_output_tokens))
        return GenerationResult(
            text="no marker", input_tokens=self.usage[0], output_tokens=self.usage[1],
            stop_reason="max_tokens" if self.truncated else "end_turn", truncated=self.truncated,
            latency_ms=0.0, model=model or self.model, provider=self.provider_name,
        )


def _gb(adapter, tmp_path, **kwargs):
    state = str(tmp_path / ".goldenboy")
    return GoldenBoy(
        {"anthropic": adapter}, audit_store=AuditStore(history_dir=state),
        spending_store=SpendingStore(history_dir=state), **kwargs,
    )


def test_routed_model_is_the_model_actually_called(tmp_path):
    adapter = RecordingAdapter()
    result = _gb(adapter, tmp_path).run("Fix a typo", available_budget_usd=5.0, required_fields=["zzz"])
    assert len(result.attempts) >= 2
    assert [model for model, _ in adapter.calls] == [a.plan.model for a in result.attempts]
    assert adapter.calls[0][0] != adapter.calls[1][0]


def test_adapter_without_model_parameter_is_rejected(tmp_path):
    class Legacy(RecordingAdapter):
        def generate(self, prompt, *, max_output_tokens, reasoning_effort=None):
            raise AssertionError("never called")

    with pytest.raises(GoldenBoyRunError, match="model"):
        _gb(Legacy(), tmp_path)


def test_short_prompt_still_gets_a_usable_output_budget(tmp_path):
    adapter = RecordingAdapter()
    _gb(adapter, tmp_path).run("Fix a typo", available_budget_usd=5.0)
    assert adapter.calls[0][1] >= 4096


def test_caller_can_set_output_budget(tmp_path):
    adapter = RecordingAdapter()
    _gb(adapter, tmp_path).run("Fix a typo", available_budget_usd=5.0, max_output_tokens=500)
    assert adapter.calls[0][1] == 500


def test_escalation_never_starts_a_call_the_budget_cannot_cover(tmp_path):
    adapter = RecordingAdapter(input_tokens=5, output_tokens=4096)
    result = _gb(adapter, tmp_path).run("Fix a typo", available_budget_usd=0.003, required_fields=["zzz"])
    assert result.total_cost_usd <= 0.003
    assert result.stopped_reason == "STOP_BUDGET_EXHAUSTED"


def test_truncation_escalation_stays_within_non_streaming_cap(tmp_path):
    adapter = RecordingAdapter(truncated=True)
    _gb(adapter, tmp_path).run("Fix a typo", available_budget_usd=50.0)
    assert max(tokens for _, tokens in adapter.calls) <= 16000
    assert adapter.calls[1][1] > adapter.calls[0][1]


def test_default_registry_has_no_retired_anthropic_models():
    registered = {s.model for s in ModelRegistry().all().values()}
    assert not registered & {"claude-opus-4-1", "claude-sonnet-4-5"}


def test_long_context_pricing_tier_applies_above_threshold():
    spec = ModelSpec(
        provider="p", model="m", context_window=10, max_output_tokens=10, input_cost_per_1k=1.0,
        output_cost_per_1k=2.0, supports_reasoning_effort=False, supports_tools=False,
        supports_vision=False, supports_structured_output=False, quality_class="fast",
        latency_class="low", long_context_threshold_tokens=1000, long_input_cost_per_1k=5.0,
        long_output_cost_per_1k=10.0,
    )
    assert spec.estimate_cost(1000, 1000) == pytest.approx(3.0)
    assert spec.estimate_cost(2000, 1000) == pytest.approx(20.0)
