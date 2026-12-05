from datetime import date

from goldenboy.core.model_lifecycle import RETIREMENT_NOT_BEFORE, models_needing_review
from goldenboy.core.model_registry import ModelRegistry


def test_every_registered_anthropic_model_has_a_date():
    registered = {k for k, s in ModelRegistry().all().items() if s.provider == "anthropic"}
    assert registered <= set(RETIREMENT_NOT_BEFORE)


def test_flags_models_inside_the_warning_window():
    assert models_needing_review(ModelRegistry(), date(2026, 12, 5)) == []
    flagged = [key for key, _ in models_needing_review(ModelRegistry(), date(2027, 9, 1))]
    assert "anthropic:claude-opus-5-5" in flagged
