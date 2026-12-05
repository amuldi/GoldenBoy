"""Deterministic task-type classification from prompt text.

This is a keyword/heuristic classifier, not a trained model -- there is no
labeled dataset of real Golden Boy tasks to train one on yet (see
docs/DATASETS.md). Per the project's engineering philosophy ("start with a
deterministic baseline, only then consider ML"), this is the honest first
step: transparent, deterministic, and testable, with a confidence score
that reflects keyword-match strength -- explicitly *not* a calibrated
probability. Replace or augment with a learned model only once real,
labeled outcome data exists (see `goldenboy.core.history`).
"""
import re
from dataclasses import dataclass, field
from typing import Dict, List, Tuple

from goldenboy.core.task_types import TaskType

# (task type) -> [(keyword/phrase, weight), ...]. Weights are deliberately
# coarse (1-3): this is a heuristic ranking signal, not a tuned model, and
# implying more precision than that would misrepresent it. Longer, more
# specific phrases are weighted higher than single common words so e.g.
# "fix a bug" outranks a bare "fix" appearing incidentally in a refactor
# description.
_KEYWORDS: Dict[TaskType, List[Tuple[str, int]]] = {
    TaskType.BUG_FIX: [
        ("fix a bug", 3), ("bug fix", 3), ("bugfix", 3), ("hotfix", 3),
        ("fix the bug", 3), ("fix an issue", 2), ("regression", 2),
        ("broken", 2), ("crash", 2), ("crashing", 2), ("fails", 1), ("failing", 1),
        ("error", 1), ("bug", 2), ("fix", 1), ("incorrect", 1), ("wrong", 1),
    ],
    TaskType.REFACTOR: [
        ("refactor", 3), ("restructure", 2), ("clean up", 2), ("cleanup", 2),
        ("simplify", 2), ("extract method", 2), ("extract function", 2),
        ("rename", 1), ("reorganize", 2), ("de-duplicate", 2), ("deduplicate", 2),
        ("consolidate", 1), ("modernize", 1),
    ],
    TaskType.TESTING: [
        ("write tests", 3), ("add tests", 3), ("unit test", 3), ("test coverage", 3),
        ("integration test", 3), ("write a test", 2), ("regression test", 2),
        ("test suite", 2), ("pytest", 1), ("assert", 1), ("mock", 1), ("fixture", 1),
        ("tests", 1), ("test", 1),
    ],
    TaskType.DEBUGGING: [
        ("debug", 3), ("investigate", 2), ("diagnose", 2), ("root cause", 3),
        ("why is", 2), ("track down", 2), ("reproduce the issue", 2),
        ("stack trace", 2), ("traceback", 2), ("flaky", 2), ("intermittent", 2),
    ],
    TaskType.DOCUMENTATION: [
        ("documentation", 3), ("document", 2), ("readme", 3), ("docstring", 2),
        ("changelog", 2), ("write docs", 3), ("update docs", 3), ("comment", 1),
        ("explain", 1), ("tutorial", 2), ("guide", 1),
    ],
    TaskType.RESEARCH: [
        ("research", 3), ("investigate options", 2), ("compare", 1), ("evaluate", 2),
        ("feasibility", 2), ("explore", 2), ("survey", 2), ("benchmark options", 2),
        ("what are the tradeoffs", 2), ("tradeoffs", 1), ("spike", 2), ("prototype", 2),
    ],
    TaskType.DEPENDENCY_CHANGE: [
        ("upgrade dependency", 3), ("upgrade dependencies", 3), ("bump version", 2),
        ("update package", 2), ("update packages", 2), ("dependency", 2),
        ("dependencies", 2), ("package.json", 2), ("pyproject.toml", 2),
        ("requirements.txt", 2), ("lockfile", 2), ("cve", 2), ("vulnerable dependency", 3),
    ],
    TaskType.ARCHITECTURE_CHANGE: [
        ("architecture", 3), ("redesign", 3), ("re-architect", 3), ("system design", 2),
        ("migrate to", 2), ("migration", 2), ("rewrite", 2), ("new service", 2),
        ("microservice", 2), ("data model", 1), ("schema change", 2),
        ("authentication system", 2), ("auth system", 2),
    ],
    TaskType.CODE_REVIEW: [
        ("code review", 3), ("review this", 2), ("review the", 2), ("pr feedback", 2),
        ("review pr", 3), ("pull request review", 3), ("address review comments", 3),
        ("lgtm", 1), ("nitpick", 1),
    ],
    TaskType.PERFORMANCE_OPTIMIZATION: [
        ("optimize", 3), ("performance", 3), ("speed up", 3), ("latency", 2),
        ("throughput", 2), ("slow", 2), ("bottleneck", 2), ("memory usage", 2),
        ("reduce allocations", 2), ("cache", 1), ("profiling", 2), ("profile", 1),
    ],
    TaskType.RELEASE: [
        ("release", 3), ("cut a release", 3), ("bump version", 2), ("changelog", 1),
        ("publish", 2), ("ship v", 2), ("tag release", 3), ("version bump", 2),
        ("deploy", 2), ("deployment", 2),
    ],
    TaskType.IMPLEMENTATION: [
        ("implement", 3), ("add a feature", 3), ("add feature", 3), ("build a", 2),
        ("build an", 2), ("create a", 2), ("create an", 2), ("new endpoint", 2),
        ("new feature", 3), ("support for", 2), ("add support", 2), ("integrate", 2),
    ],
}

# Korean vocabulary, kept apart because matching differs: Korean attaches
# particles and verb endings directly to the stem ("버그를", "수정해줘"), so
# these match as substrings rather than on word boundaries.
_KOREAN_KEYWORDS: Dict[TaskType, List[Tuple[str, int]]] = {
    TaskType.BUG_FIX: [
        ("버그", 3), ("오타", 4), ("크래시", 2), ("오류", 2), ("에러", 2), ("고장", 2),
        ("안 돼", 2), ("안돼", 2), ("깨져", 2), ("깨지", 2), ("잘못", 2), ("고쳐", 2), ("수정", 1),
    ],
    TaskType.REFACTOR: [
        ("리팩토링", 3), ("리팩터링", 3), ("구조 개선", 3), ("코드 정리", 3), ("중복", 2),
        ("단순화", 2), ("정리", 1),
    ],
    TaskType.TESTING: [
        ("단위 테스트", 3), ("유닛 테스트", 3), ("통합 테스트", 3), ("테스트 코드", 3),
        ("테스트 커버리지", 3), ("커버리지", 2), ("테스트", 2),
    ],
    TaskType.DEBUGGING: [
        ("디버깅", 3), ("디버그", 3), ("원인", 3), ("왜 ", 2), ("추적", 2), ("재현", 2),
        ("간헐적", 2), ("분석", 1),
    ],
    TaskType.DOCUMENTATION: [
        ("문서", 3), ("리드미", 3), ("주석", 3), ("가이드", 2), ("설명서", 3), ("튜토리얼", 2),
    ],
    TaskType.RESEARCH: [
        ("조사", 3), ("리서치", 3), ("타당성", 3), ("검토해", 1), ("비교", 2), ("알아봐", 2),
        ("수 있는지", 2),
    ],
    TaskType.DEPENDENCY_CHANGE: [
        ("의존성", 3), ("라이브러리 업데이트", 3), ("패키지 버전", 3), ("패키지 업데이트", 3),
        ("버전 업그레이드", 2), ("버전 올려", 2),
    ],
    TaskType.ARCHITECTURE_CHANGE: [
        ("아키텍처", 3), ("재설계", 3), ("전면 개편", 3), ("마이그레이션", 3), ("새 서비스", 2),
        ("별도 서비스", 2), ("다시 작성", 2),
    ],
    TaskType.CODE_REVIEW: [
        ("코드 리뷰", 4), ("리뷰", 3), ("풀 리퀘스트", 2),
    ],
    TaskType.PERFORMANCE_OPTIMIZATION: [
        ("최적화", 3), ("성능", 3), ("속도", 2), ("느린", 2), ("느려", 2), ("병목", 3), ("지연", 2),
    ],
    TaskType.RELEASE: [
        ("릴리스", 3), ("릴리즈", 3), ("배포", 3), ("출시", 3),
    ],
    TaskType.IMPLEMENTATION: [
        ("구현", 3), ("기능 추가", 3), ("지원 추가", 3), ("새 기능", 3), ("만들어", 2), ("개발해", 2),
    ],
}

# Substring matching needs these: "프리뷰" (preview) contains "리뷰" (review).
_KOREAN_EXCLUSIONS = {"리뷰": "(?<!프)"}

# Compiled once at import time: (task type, compiled pattern, weight). The
# trailing `s?` before the boundary is a deliberately simple plural
# tolerance (test/tests, bug/bugs, crash/crashes-via-"crash"+s stays
# unmatched -- this is not full stemming, just the common regular-plural
# case) so "add unit tests" matches the same entry as "add a unit test"
# without doubling every phrase in the table by hand.
_COMPILED: List[Tuple[TaskType, "re.Pattern[str]", int]] = [
    (task_type, re.compile(r"\b" + re.escape(phrase) + r"s?\b", re.IGNORECASE), weight)
    for task_type, phrases in _KEYWORDS.items()
    for phrase, weight in phrases
] + [
    (task_type, re.compile(_KOREAN_EXCLUSIONS.get(phrase, "") + re.escape(phrase)), weight)
    for task_type, phrases in _KOREAN_KEYWORDS.items()
    for phrase, weight in phrases
]


# Added to a phrase's score when it is the very first thing in the prompt
# (after optional filler like "please"). Fixed, documented, not tuned.
_LEADING_PHRASE_BONUS = 3
_LEADING_FILLER = re.compile(r"^(?:please|pls|can you|could you|let's|lets|혹시|부탁인데)\s+", re.IGNORECASE)

# A secondary type must score at least this fraction of the top type's
# score to be reported -- otherwise a single incidental low-weight keyword
# match (e.g. one stray "test" in an otherwise clearly ARCHITECTURE_CHANGE
# prompt) would get reported as a full secondary category. Fixed,
# documented threshold, not tuned to any dataset.
_SECONDARY_TYPE_MIN_SCORE_RATIO = 0.5
# Bounds how many secondary types are ever reported, so "a bit of everything"
# phrasing doesn't produce a long, low-signal list.
_MAX_SECONDARY_TYPES = 3


@dataclass
class TaskClassification:
    task_type: TaskType
    confidence: float  # heuristic match-strength in [0, 1] -- not a calibrated probability
    signals: Dict[str, int] = field(default_factory=dict)  # matched-phrase -> weight, for transparency
    # Other task types that also scored meaningfully (see
    # _SECONDARY_TYPE_MIN_SCORE_RATIO), ordered highest-scoring first.
    # Backward compatible: existing single-label consumers that only read
    # `task_type`/`confidence` are unaffected by this always-present but
    # possibly-empty list. See ROADMAP.md / section 6 of the project brief.
    secondary_task_types: List[TaskType] = field(default_factory=list)


class TaskClassifier:
    """Scores prompt text against a fixed keyword table per `TaskType` and
    returns the highest-scoring type with a heuristic confidence.

    Deliberately simple: this is meant to be replaced (or blended with) a
    real model once labeled outcome data exists via `HistoryStore`, not to
    be the permanent state of the art. See the module docstring.
    """

    def classify(self, task_text: str) -> TaskClassification:
        if not task_text or not task_text.strip():
            return TaskClassification(task_type=TaskType.UNKNOWN, confidence=0.0, signals={})

        scores: Dict[TaskType, int] = {t: 0 for t in TaskType if t != TaskType.UNKNOWN}
        signals: Dict[str, int] = {}

        # A phrase that opens the prompt names the main ask ("refactor X and
        # add tests" is a refactor); later matches are usually supporting work.
        lead = _LEADING_FILLER.sub("", task_text.lstrip())

        for task_type, pattern, weight in _COMPILED:
            matches = pattern.findall(task_text)
            if matches:
                bonus = _LEADING_PHRASE_BONUS if pattern.match(lead) else 0
                scores[task_type] += weight * len(matches) + bonus
                signals[f"{task_type.value}:{pattern.pattern}"] = weight * len(matches) + bonus

        total = sum(scores.values())
        if total == 0:
            return TaskClassification(task_type=TaskType.UNKNOWN, confidence=0.0, signals={})

        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        top_type, top_score = ranked[0]
        runner_up_score = ranked[1][1] if len(ranked) > 1 else 0

        # Confidence reflects how dominant the top match is relative to
        # everything else that matched, not an absolute keyword count --
        # a prompt that only ever matches one category should read as
        # confident even if it only hit a couple of keywords.
        margin = (top_score - runner_up_score) / total
        coverage = min(1.0, top_score / 6.0)  # softly reward a few strong matches over one weak one
        confidence = round(min(1.0, 0.5 * margin + 0.5 * coverage + 0.15), 3)

        secondary_task_types = [
            task_type
            for task_type, score in ranked[1:]
            if score > 0 and score >= top_score * _SECONDARY_TYPE_MIN_SCORE_RATIO
        ][:_MAX_SECONDARY_TYPES]

        return TaskClassification(
            task_type=top_type,
            confidence=confidence,
            signals=signals,
            secondary_task_types=secondary_task_types,
        )
