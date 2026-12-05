"""v1.2.0 accuracy: Korean tasks, scope-sensitive estimates, labeled sets."""
import importlib.util
import json
from pathlib import Path

import pytest

from goldenboy.core.complexity import estimate_task_complexity
from goldenboy.core.estimator import Estimator, estimate_tokens_without_tokenizer
from goldenboy.core.task_classifier import TaskClassifier

ROOT = Path(__file__).resolve().parent.parent


def _rows(name):
    path = ROOT / "tests" / "data" / f"labeled_tasks_{name}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


@pytest.mark.parametrize("row", _rows("dev"), ids=lambda r: r["task"])
def test_dev_set_classification(row):
    assert TaskClassifier().classify(row["task"]).task_type.value == row["expected"]


def test_holdout_accuracy_floor():
    rows = _rows("holdout")
    correct = sum(TaskClassifier().classify(r["task"]).task_type.value == r["expected"] for r in rows)
    assert correct / len(rows) >= 0.8


def test_korean_complexity_signals():
    result = estimate_task_complexity("인증 시스템 전체를 재설계하고 데이터베이스를 마이그레이션해줘")
    assert result.score >= 0.5


def test_hangul_is_not_undercounted_without_a_tokenizer():
    assert estimate_tokens_without_tokenizer("로그인오류") == 5
    assert estimate_tokens_without_tokenizer("abcdefgh") == 2


@pytest.mark.parametrize("small,large", [
    ("Fix a typo", "Redesign the architecture and migrate the database across all services"),
    ("오타 고쳐줘", "시스템 전체 아키텍처를 재설계하고 마이그레이션해줘"),
])
def test_wide_scope_costs_more_than_a_typo(small, large, tmp_path):
    estimator = Estimator()
    cheap = estimator.estimate_task(small, directory=str(tmp_path)).estimated_percentage
    costly = estimator.estimate_task(large, directory=str(tmp_path)).estimated_percentage
    assert costly >= cheap * 3


def test_the_word_tests_does_not_pull_in_the_whole_test_tree(tmp_path):
    (tmp_path / "tests").mkdir()
    for i in range(5):
        (tmp_path / "tests" / f"test_{i}.py").write_text("x = 1\n" * 50)
    estimate = Estimator().estimate_task("run the tests", directory=str(tmp_path))
    assert estimate.relevant_file_count == 0


def test_hook_does_not_skip_short_korean_tasks():
    spec = importlib.util.spec_from_file_location("gb_hook", ROOT / "hooks" / "goldenboy_hook.py")
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    assert hook.effective_length("로그인 페이지에서 크래시 나는 버그 고쳐줘") >= hook.MIN_PROMPT_CHARS
    assert hook.effective_length("안녕") < hook.MIN_PROMPT_CHARS
