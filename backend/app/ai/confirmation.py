"""Shared deterministic confirmation-intent classifier used by all AI providers.

Security invariant: LLM providers must NEVER independently decide that a user
has consented to placing an order. The orchestrator calls this classifier on the
raw user message before authorizing `place_order`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

ConfirmationIntentKind = Literal[
    "explicit",
    "explicit_high_value",
    "ambiguous",
    "cancel",
    "other",
]

_EXPLICIT_CONFIRM_RE = re.compile(
    r"^\s*(?:yes[\s,]+)?(?:i\s+)?(?:confirm(?:\s+(?:the\s+|my\s+)?(?:order|high[\s-]?value(?:\s+order)?))?|"
    r"place\s+(?:the\s+|my\s+)?order|go\s+ahead\s+and\s+(?:place|confirm)(?:\s+the\s+order)?|"
    r"yes[\s,]+place\s+it|yes[\s,]+go\s+ahead)\s*[.!]?\s*$",
    re.I,
)
_HIGH_VALUE_CONFIRM_RE = re.compile(
    r"\b(?:high[\s-]?value|above\s*2000|over\s*2000|2,?000|confirm\s+high)\b",
    re.I,
)
_AMBIGUOUS_CONFIRM_RE = re.compile(
    r"^\s*(?:ok|okay|sure|fine|sounds\s+good|looks\s+good|alright|maybe|hmm|cool|nice|yes\?)\s*[.!?]?\s*$",
    re.I,
)
_CANCEL_PREVIEW_RE = re.compile(
    r"^\s*(?:no|nope|cancel(?:\s+preview|\s+it|\s+that)?|stop|never\s*mind|abort|don'?t\s+order)\s*[.!]?\s*$",
    re.I,
)


@dataclass(frozen=True)
class ConfirmationIntent:
    """Result of classifying a user message during `AWAITING_CONFIRMATION`."""

    kind: ConfirmationIntentKind

    @property
    def authorizes_standard_order(self) -> bool:
        return self.kind in {"explicit", "explicit_high_value"}

    @property
    def authorizes_high_value_order(self) -> bool:
        return self.kind == "explicit_high_value"


def evaluate_confirmation_message(text: str) -> ConfirmationIntent:
    """Classify a customer reply strictly without relying on LLM interpretation."""
    cleaned = text.strip()
    if _CANCEL_PREVIEW_RE.search(cleaned):
        return ConfirmationIntent(kind="cancel")
    if _AMBIGUOUS_CONFIRM_RE.search(cleaned):
        return ConfirmationIntent(kind="ambiguous")
    if _EXPLICIT_CONFIRM_RE.search(cleaned):
        if _HIGH_VALUE_CONFIRM_RE.search(cleaned):
            return ConfirmationIntent(kind="explicit_high_value")
        return ConfirmationIntent(kind="explicit")
    return ConfirmationIntent(kind="other")
