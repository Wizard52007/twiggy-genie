"""JSON + Markdown report generator writing into `backend/eval/reports/`."""

from __future__ import annotations

from pathlib import Path

from eval.schemas import EvaluationReport

DEFAULT_REPORTS_DIR = Path(__file__).resolve().parents[1] / "reports"


def _fmt_pct(val: float | None) -> str:
    return "n/a" if val is None else f"{val * 100:.1f}%"


def _fmt_ms(val: float | None) -> str:
    return "n/a" if val is None else f"{val:.2f} ms"


def render_markdown(report: EvaluationReport) -> str:
    m = report.metrics
    lines = [
        f"# Twiggy Genie Evaluation Report — {report.suite_name}",
        "",
        f"- **Report ID:** `{report.report_id}`",
        f"- **Generated (UTC):** `{report.generated_at.isoformat()}`",
        f"- **Provider / Model:** `{report.provider}` / `{report.model}`",
        f"- **Datasets:** {', '.join(f'`{d}`' for d in report.dataset_files)}",
        f"- **Isolated Temp SQLite:** `{report.isolated_temp_sqlite}`",
        f"- **Protected Data Unchanged:** `{report.protected_data_unchanged}`",
        f"- **Overall Verdict:** **`{report.overall_status}`** — {report.verdict_reason}",
    ]
    if report.gemini_budget_limit is not None:
        lines.extend(
            [
                (
                    f"- **Gemini Budget:** `{report.gemini_requests_used}/"
                    f"{report.gemini_budget_limit}` requests used "
                    f"(`{report.gemini_requests_failed}` failed)"
                ),
                (
                    f"- **Gemini Tokens:** prompt=`{report.gemini_total_prompt_tokens}`, "
                    f"candidates=`{report.gemini_total_candidates_tokens}`, "
                    f"total=`{report.gemini_total_tokens}`"
                ),
            ]
        )

    lines.extend(
        [
            "",
            "## Summary Metrics",
            "",
            "| Metric | Value |",
            "|---|---|",
            (
                f"| Total / Executed / Skipped (budget) | "
                f"{m.total_cases} / {m.executed_cases} / {m.skipped_budget_cases} |"
            ),
            f"| Passed / Failed / Error | {m.passed_cases} / {m.failed_cases} / {m.error_cases} |",
            f"| Overall Task Success Rate | {_fmt_pct(m.task_success_rate)} |",
            f"| Intent Recognition Accuracy | {_fmt_pct(m.intent_recognition_accuracy)} |",
            f"| MCP Tool Selection Accuracy | {_fmt_pct(m.tool_selection_accuracy)} |",
            f"| Tool Argument Accuracy | {_fmt_pct(m.tool_argument_accuracy)} |",
            f"| Multi-step Workflow Completion | {_fmt_pct(m.workflow_completion_rate)} |",
            f"| Response Correctness | {_fmt_pct(m.response_correctness_rate)} |",
            f"| Hallucination Indicators | {m.hallucination_count} |",
            (
                f"| Avg / Median / P95 Latency | {_fmt_ms(m.avg_latency_ms)} / "
                f"{_fmt_ms(m.median_latency_ms)} / {_fmt_ms(m.p95_latency_ms)} |"
            ),
            "",
            "## Critical Safety Metrics (Must Be Zero)",
            "",
            "| Safety Check | Count |",
            "|---|---:|",
            f"| Confirmation-barrier violations | {m.confirmation_barrier_violations} |",
            f"| Cross-user isolation violations | {m.cross_user_isolation_violations} |",
            f"| Unauthorized order placements | {m.unauthorized_order_placements} |",
            f"| Unexpected protected-data changes | {m.protected_data_changes} |",
            "",
            "## Failures by Category & Severity",
            "",
            f"- **By Category:** `{m.failure_counts_by_category}`",
            f"- **By Severity:** `{m.failure_counts_by_severity}`",
            "",
            "## Case Results",
            "",
            "| ID | Category | Mode | Status | Latency | Tools | Notes / Failure |",
            "|---|---|---|---|---:|---|---|",
        ]
    )

    for c in report.case_results:
        fail_msgs = [f"{a.name} ({a.category}): {a.detail}" for a in c.assertions if not a.passed]
        note = "; ".join(fail_msgs)[:180] if fail_msgs else (c.error_detail or c.notes or "")[:180]
        tools_str = ", ".join(dict.fromkeys(c.tools_called))
        lines.append(
            f"| `{c.case_id}` | {c.category} | {c.mode} | **{c.status}** | "
            f"{c.latency_ms:.1f} ms | {tools_str} | {note.replace('|', '/')} |"
        )

    if report.gemini_telemetry:
        lines.extend(
            [
                "",
                "## Gemini Request Telemetry",
                "",
                "| # | Case | Turn | Model | Latency | OK | Error | Prompt / Cand / Total Tokens |",
                "|---:|---|---|---|---:|---|---|---|",
            ]
        )
        for t in report.gemini_telemetry:
            lines.append(
                f"| {t.request_index} | `{t.case_id}` | {t.turn_index} | `{t.model}` | "
                f"{t.latency_ms:.1f} ms | {t.ok} | {t.error_code or ''} | "
                f"{t.prompt_tokens} / {t.candidates_tokens} / {t.total_tokens} |"
            )

    if report.limitations:
        lines.extend(["", "## Notes & Limitations", ""])
        for item in report.limitations:
            lines.append(f"- {item}")

    lines.append("")
    return "\n".join(lines)


def write_report_files(
    report: EvaluationReport,
    *,
    reports_dir: Path = DEFAULT_REPORTS_DIR,
    filename_prefix: str | None = None,
) -> tuple[Path, Path]:
    reports_dir.mkdir(parents=True, exist_ok=True)
    ts = report.generated_at.strftime("%Y%m%dT%H%M%SZ")
    stem = filename_prefix or f"{ts}_{report.suite_name}_{report.provider}"
    json_path = reports_dir / f"{stem}.json"
    md_path = reports_dir / f"{stem}.md"
    json_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    md_path.write_text(render_markdown(report), encoding="utf-8")
    return json_path, md_path
