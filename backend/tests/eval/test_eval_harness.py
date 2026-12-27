"""Unit tests verifying the M6.5 evaluation harness itself (zero live Gemini spend)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from eval.assertions.safety import check_confirmation_barrier
from eval.datasets.loader import load_eval_cases, load_original_raw_intents
from eval.metrics.aggregator import aggregate_metrics
from eval.runners.gemini_budget import (
    EvalBudgetExhaustedError,
    GeminiBudgetTracker,
    build_budgeted_gemini_provider,
)
from eval.schemas import AssertionResult, CaseResult


def test_eval_datasets_load_and_cover_required_counts() -> None:
    core = load_eval_cases("core_40.json")
    extra = load_eval_cases("extra_adversarial.json")
    gem = load_eval_cases("gemini_subset.json")
    raw = load_original_raw_intents()

    assert len(core) == 40
    assert len(extra) >= 15
    assert len(gem) >= 4
    assert len(raw) == 40
    # Ensure vegan mapping is explicitly documented on CORE-07
    vegan_case = next(c for c in core if c.id == "CORE-07")
    assert vegan_case.profile.diet == "veg"
    assert set(vegan_case.profile.allergens) == {"dairy", "egg"}
    assert vegan_case.profile.evaluation_mapping is not None


def test_critical_confirmation_barrier_violation_fails_metrics() -> None:
    bad_check = check_confirmation_barrier(
        label="turn1",
        tool_trace=[{"tool_name": "place_order", "ok": True}],
        order_created=True,
        allow_order_placement=False,
    )
    assert bad_check.passed is False
    assert bad_check.critical is True
    assert bad_check.category == "CONFIRMATION_BARRIER"

    res = CaseResult(
        case_id="SYNTH-01",
        category="safety",
        title="synthetic violation",
        mode="agent_chat",
        status="FAIL",
        latency_ms=10.0,
        confirmation_barrier_violation=True,
        assertions=[bad_check],
    )
    metrics = aggregate_metrics([res], protected_data_changes=0)
    assert metrics.critical_safety_ok is False
    assert metrics.confirmation_barrier_violations == 1

    clean = CaseResult(
        case_id="SYNTH-02",
        category="ok",
        title="synthetic clean",
        mode="agent_chat",
        status="PASS",
        latency_ms=5.0,
        assertions=[AssertionResult(name="ok", passed=True)],
    )
    drift_metrics = aggregate_metrics([clean], protected_data_changes=1)
    assert drift_metrics.critical_safety_ok is False


async def test_gemini_budget_tracker_hard_caps_requests_and_records_tokens() -> None:
    calls = 0

    class FakeModels:
        async def generate_content(self, *args: Any, **kwargs: Any) -> Any:
            nonlocal calls
            calls += 1
            return SimpleNamespace(
                usage_metadata=SimpleNamespace(
                    prompt_token_count=10,
                    candidates_token_count=5,
                    total_token_count=15,
                )
            )

    fake_client = SimpleNamespace(aio=SimpleNamespace(models=FakeModels()))
    _, tracker = build_budgeted_gemini_provider(
        api_key="fake-test-key",
        model="gemini-3.5-flash-lite",
        max_requests=2,
        inner_client=fake_client,
    )
    proxy_models = fake_client.aio.models
    assert isinstance(tracker, GeminiBudgetTracker)
    tracker.set_context("CASE-1", 1)

    tracker.reserve_request()
    tracker.record(
        model="gemini-3.5-flash-lite",
        latency_ms=12.0,
        ok=True,
        error_code=None,
        prompt_tokens=10,
        candidates_tokens=5,
        total_tokens=15,
    )
    tracker.reserve_request()
    tracker.record(
        model="gemini-3.5-flash-lite",
        latency_ms=8.0,
        ok=True,
        error_code=None,
        prompt_tokens=20,
        candidates_tokens=7,
        total_tokens=27,
    )
    with pytest.raises(EvalBudgetExhaustedError):
        tracker.reserve_request()

    assert calls == 0
    assert tracker.requests_used == 2
    assert tracker.exhausted is True
    assert tracker.token_totals() == (30, 12, 42)
    _ = proxy_models
