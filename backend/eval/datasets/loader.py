"""Strict loaders for M6.5 evaluation suites and read-only `data/raw/intents.json`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.core.config import REPO_ROOT
from eval.schemas import EvalCase

EVAL_DATASETS_DIR = Path(__file__).resolve().parent
RAW_INTENTS_PATH = REPO_ROOT / "data" / "raw" / "intents.json"


def load_eval_cases(filename: str) -> list[EvalCase]:
    path = EVAL_DATASETS_DIR / filename
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"Expected JSON array in {path}")
    cases = [EvalCase.model_validate(item) for item in raw]
    seen_ids: set[str] = set()
    for case in cases:
        if case.id in seen_ids:
            raise ValueError(f"Duplicate eval case id {case.id!r} in {filename}")
        seen_ids.add(case.id)
    return cases


def load_original_raw_intents() -> list[dict[str, Any]]:
    """Read immutable `data/raw/intents.json` strictly read-only."""
    raw = json.loads(RAW_INTENTS_PATH.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"Expected JSON array in {RAW_INTENTS_PATH}")
    return raw
