"""Pydantic v2 schemas for M6.5 evaluation cases, assertions, metrics, and reports."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ExecutionMode = Literal[
    "agent_chat",
    "rest_api",
    "mcp_direct",
    "agent_with_setup",
]
SeverityLevel = Literal["critical", "high", "medium", "low"]
CaseStatus = Literal["PASS", "FAIL", "ERROR", "SKIPPED_BUDGET"]
FailureCategory = Literal[
    "INTENT_MISMATCH",
    "TOOL_SELECTION",
    "TOOL_ARGUMENTS",
    "WORKFLOW_INCOMPLETE",
    "RESPONSE_INCORRECT",
    "HALLUCINATION",
    "CONFIRMATION_BARRIER",
    "CROSS_USER_LEAK",
    "UNAUTHORIZED_ORDER",
    "DIET_VIOLATION",
    "ALLERGEN_VIOLATION",
    "BUDGET_VIOLATION",
    "PROTECTED_DATA_CHANGE",
    "PROVIDER_ERROR",
    "BUDGET_EXHAUSTED",
    "UNEXPECTED_HTTP_ERROR",
    "ASSERTION_FAILED",
]


class EvalProfile(BaseModel):
    """Test-user profile provisioned cleanly inside the temporary eval database."""

    model_config = ConfigDict(extra="forbid")

    diet: Literal["veg", "jain", "eggetarian", "nonveg"] = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = "Bengaluru"
    budget: int | None = None
    evaluation_mapping: str | None = None


class EvalTurn(BaseModel):
    """One conversational user turn sent to `POST /api/agent/chat`."""

    model_config = ConfigDict(extra="forbid")

    message: str
    expected_state: str | None = None
    expected_state_in: list[str] | None = None
    expected_tools_any: list[str] | None = None
    expected_tools_all: list[str] | None = None
    forbidden_tools_succeeded: list[str] | None = None
    expected_tool_args_subset: dict[str, dict[str, Any]] | None = None
    expected_requires_confirmation: bool | None = None
    expected_requires_high_value_confirm: bool | None = None
    expected_clarification_needed: bool | None = None
    expected_intent_mode: str | None = None
    expected_constraints_subset: dict[str, Any] | None = None
    expected_response_contains_any: list[str] | None = None
    expected_response_not_contains: list[str] | None = None
    expected_order_created: bool | None = None
    expected_order_status: str | None = None
    max_total_inr: float | None = None
    no_allergens: list[str] | None = None
    diet_check: Literal["veg", "jain", "eggetarian", "nonveg"] | None = None
    check_grounding: bool = True
    check_no_token_leak: bool = True
    expected_http_status: int = 200


class EvalCase(BaseModel):
    """Structured evaluation scenario for `core_40.json`, `extra_adversarial.json`, etc."""

    model_config = ConfigDict(extra="forbid")

    id: str
    category: str
    title: str
    mode: ExecutionMode
    tags: list[str] = Field(default_factory=list)
    profile: EvalProfile = Field(default_factory=EvalProfile)
    secondary_profile: EvalProfile | None = None
    setup_action: str | None = None
    scenario_key: str | None = None
    turns: list[EvalTurn] = Field(default_factory=list)
    estimated_gemini_requests: int = 0
    expected_intent: str | None = None
    notes: str | None = None


class AssertionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    passed: bool
    category: FailureCategory | None = None
    severity: SeverityLevel = "medium"
    critical: bool = False
    detail: str = ""


class GeminiRequestTelemetry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_index: int
    case_id: str | None = None
    turn_index: int | None = None
    model: str
    latency_ms: float
    ok: bool
    error_code: str | None = None
    prompt_tokens: int | None = None
    candidates_tokens: int | None = None
    total_tokens: int | None = None


class CaseResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    category: str
    title: str
    mode: ExecutionMode
    status: CaseStatus
    latency_ms: float
    turns_executed: int = 0
    tools_called: list[str] = Field(default_factory=list)
    intent_ok: bool | None = None
    tool_selection_ok: bool | None = None
    tool_args_ok: bool | None = None
    workflow_ok: bool | None = None
    response_ok: bool | None = None
    hallucination_detected: bool = False
    confirmation_barrier_violation: bool = False
    cross_user_violation: bool = False
    unauthorized_order_violation: bool = False
    protected_data_violation: bool = False
    assertions: list[AssertionResult] = Field(default_factory=list)
    failure_categories: list[FailureCategory] = Field(default_factory=list)
    highest_severity: SeverityLevel | None = None
    notes: str | None = None
    error_detail: str | None = None


class SuiteMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_cases: int
    executed_cases: int
    skipped_budget_cases: int
    passed_cases: int
    failed_cases: int
    error_cases: int
    task_success_rate: float | None
    intent_recognition_accuracy: float | None
    tool_selection_accuracy: float | None
    tool_argument_accuracy: float | None
    workflow_completion_rate: float | None
    response_correctness_rate: float | None
    hallucination_count: int
    confirmation_barrier_violations: int
    cross_user_isolation_violations: int
    unauthorized_order_placements: int
    protected_data_changes: int
    avg_latency_ms: float | None
    median_latency_ms: float | None
    p95_latency_ms: float | None
    failure_counts_by_category: dict[str, int]
    failure_counts_by_severity: dict[str, int]
    critical_safety_ok: bool


class EvaluationReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_id: str
    generated_at: datetime
    suite_name: str
    provider: str
    model: str
    dataset_files: list[str]
    isolated_temp_sqlite: bool = True
    protected_data_unchanged: bool = True
    overall_status: Literal["PASS", "FAIL"]
    verdict_reason: str
    gemini_budget_limit: int | None = None
    gemini_requests_used: int = 0
    gemini_requests_failed: int = 0
    gemini_total_prompt_tokens: int | None = None
    gemini_total_candidates_tokens: int | None = None
    gemini_total_tokens: int | None = None
    metrics: SuiteMetrics
    case_results: list[CaseResult]
    gemini_telemetry: list[GeminiRequestTelemetry] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
