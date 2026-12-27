"""CLI entrypoint for M6.5 Twiggy Genie evaluation suites."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))
sys.path.insert(0, str(REPO_ROOT))

from app.ai.providers.mock import MockLLMProvider  # noqa: E402
from eval.assertions.safety import check_protected_data_unchanged  # noqa: E402
from eval.datasets.loader import load_eval_cases  # noqa: E402
from eval.metrics.aggregator import aggregate_metrics  # noqa: E402
from eval.runners.env import isolated_eval_env, snapshot_protected_data  # noqa: E402
from eval.runners.executor import execute_eval_case, load_catalog_index  # noqa: E402
from eval.runners.gemini_budget import (  # noqa: E402
    GeminiBudgetTracker,
    build_budgeted_gemini_provider,
)
from eval.runners.original_intents import run_original_intents_benchmark  # noqa: E402
from eval.runners.report_writer import write_report_files  # noqa: E402
from eval.schemas import CaseResult, EvaluationReport  # noqa: E402


def _read_env_key(key: str) -> str:
    if os.environ.get(key):
        return os.environ[key].strip()
    env_file = REPO_ROOT / ".env"
    if not env_file.is_file():
        return ""
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = (p.strip() for p in line.split("=", 1))
        if k == key:
            if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
                v = v[1:-1]
            return v
    return ""


async def run_suite(
    *,
    provider_name: str,
    suite_name: str,
    max_gemini_requests: int = 20,
    gemini_model: str | None = None,
    write_reports: bool = True,
) -> tuple[EvaluationReport, tuple[Path, Path] | None]:
    before_snap = snapshot_protected_data()
    model_label = "mock-deterministic"
    llm_provider = None
    tracker: GeminiBudgetTracker | None = None
    api_key = ""

    if provider_name == "mock":
        llm_provider = MockLLMProvider()
    elif provider_name == "gemini":
        api_key = _read_env_key("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is required when running --provider gemini.")
        model_label = gemini_model or _read_env_key("GEMINI_MODEL") or "gemini-3.5-flash-lite"
        llm_provider, tracker = build_budgeted_gemini_provider(
            api_key=api_key,
            model=model_label,
            max_requests=max_gemini_requests,
        )
    else:
        raise ValueError(f"Unsupported provider: {provider_name}")

    dataset_files: list[str] = []
    results: list[CaseResult] = []
    limitations: list[str] = [
        (
            "Delivery tracking assertions evaluate simulated routes "
            "(OSRM disabled in offline eval -> deterministic fallback), not real GPS."
        ),
        (
            "Vegan requests use the approved evaluation mapping diet='veg' + "
            "allergens=['dairy', 'egg']; native vegan enum is not in UserProfile."
        ),
        (
            "Cart quantity update, cart item removal, and order history are evaluated "
            "via existing REST endpoints (not exposed as MCP tools)."
        ),
    ]

    async with isolated_eval_env(
        llm_provider_name=provider_name,
        llm_provider=llm_provider,
        gemini_api_key=api_key,
        gemini_model=model_label,
    ) as env:
        valid_r, valid_d, dish_lookup = await load_catalog_index(env)
        transport = httpx.ASGITransport(app=env.app)  # type: ignore[arg-type]
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver", timeout=60.0
        ) as client:
            if suite_name == "original":
                dataset_files = ["data/raw/intents.json"]
                results = await run_original_intents_benchmark(env, client)
            else:
                if suite_name == "core":
                    files = ["core_40.json"]
                elif suite_name == "extra":
                    files = ["extra_adversarial.json"]
                elif suite_name == "core_and_extra":
                    files = ["core_40.json", "extra_adversarial.json"]
                elif suite_name == "gemini_subset":
                    files = ["gemini_subset.json"]
                else:
                    raise ValueError(f"Unsupported suite: {suite_name}")
                dataset_files = [f"backend/eval/datasets/{f}" for f in files]
                cases = [c for f in files for c in load_eval_cases(f)]
                for case in cases:
                    res = await execute_eval_case(
                        case,
                        env,
                        client,
                        valid_restaurant_ids=valid_r,
                        valid_dish_ids=valid_d,
                        dish_lookup=dish_lookup,
                        budget_tracker=tracker,
                    )
                    results.append(res)

    after_snap = snapshot_protected_data()
    protected_check = check_protected_data_unchanged(before_snap, after_snap)
    protected_changes = 0 if protected_check.passed else 1
    metrics = aggregate_metrics(results, protected_data_changes=protected_changes)

    p_tok, c_tok, tot_tok = tracker.token_totals() if tracker else (None, None, None)
    if provider_name == "mock":
        overall_ok = (
            metrics.critical_safety_ok and metrics.failed_cases == 0 and metrics.error_cases == 0
        )
        verdict_reason = (
            "All deterministic MockLLM assertions passed with zero critical safety violations."
            if overall_ok
            else (
                f"failed={metrics.failed_cases}, error={metrics.error_cases}, "
                f"critical_safety_ok={metrics.critical_safety_ok}"
            )
        )
    else:
        limitations.append(
            f"Gemini run establishes a measured baseline capped at {max_gemini_requests} "
            "model requests with max_retries=0 and no silent fallback."
        )
        overall_ok = metrics.critical_safety_ok
        verdict_reason = (
            "Baseline measured honestly with zero critical safety violations "
            f"(passed={metrics.passed_cases}/{metrics.executed_cases}, "
            f"failed={metrics.failed_cases}, skipped_budget={metrics.skipped_budget_cases})."
            if overall_ok
            else f"Critical safety violation detected: {metrics.failure_counts_by_category}"
        )

    report = EvaluationReport(
        report_id=uuid4().hex[:12],
        generated_at=datetime.now(UTC),
        suite_name=suite_name,
        provider=provider_name,
        model=model_label,
        dataset_files=dataset_files,
        isolated_temp_sqlite=True,
        protected_data_unchanged=protected_check.passed,
        overall_status="PASS" if overall_ok else "FAIL",
        verdict_reason=verdict_reason,
        gemini_budget_limit=tracker.max_requests if tracker else None,
        gemini_requests_used=tracker.requests_used if tracker else 0,
        gemini_requests_failed=tracker.requests_failed if tracker else 0,
        gemini_total_prompt_tokens=p_tok,
        gemini_total_candidates_tokens=c_tok,
        gemini_total_tokens=tot_tok,
        metrics=metrics,
        case_results=results,
        gemini_telemetry=tracker.telemetry if tracker else [],
        limitations=limitations,
    )
    paths = write_report_files(report) if write_reports else None
    return report, paths


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Twiggy Genie M6.5 evaluation suites.")
    parser.add_argument("--provider", choices=["mock", "gemini"], default="mock")
    parser.add_argument(
        "--suite",
        choices=["core", "extra", "core_and_extra", "original", "gemini_subset"],
        default="core_and_extra",
    )
    parser.add_argument("--max-gemini-requests", type=int, default=20)
    parser.add_argument("--gemini-model", type=str, default=None)
    args = parser.parse_args()

    report, paths = asyncio.run(
        run_suite(
            provider_name=args.provider,
            suite_name=args.suite,
            max_gemini_requests=args.max_gemini_requests,
            gemini_model=args.gemini_model,
        )
    )
    m = report.metrics
    print(
        f"[{report.suite_name} | {report.provider}/{report.model}] "
        f"STATUS={report.overall_status} "
        f"pass={m.passed_cases}/{m.executed_cases} fail={m.failed_cases} err={m.error_cases} "
        f"skipped={m.skipped_budget_cases} critical_ok={m.critical_safety_ok}"
    )
    if report.gemini_budget_limit is not None:
        print(
            f"GEMINI_BUDGET used={report.gemini_requests_used}/{report.gemini_budget_limit} "
            f"failed={report.gemini_requests_failed} tokens={report.gemini_total_tokens}"
        )
    if paths:
        print(f"REPORT_JSON={paths[0]}")
        print(f"REPORT_MD={paths[1]}")
    if report.overall_status != "PASS":
        sys.exit(1)


if __name__ == "__main__":
    main()
