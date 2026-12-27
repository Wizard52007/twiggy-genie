"""Multi-turn conversation context merging and serialization helpers."""

from __future__ import annotations

from typing import Any

from app.ai.schemas.agent import ConversationContext, ExtractedConstraints


def load_context(raw: dict[str, Any] | None) -> ConversationContext:
    """Safely deserialize persisted `Conversation.context_json`."""
    if not raw:
        return ConversationContext()
    return ConversationContext.model_validate(raw)


def merge_constraints(
    existing: ExtractedConstraints,
    incoming: ExtractedConstraints,
) -> tuple[ExtractedConstraints, bool]:
    """Merge newly extracted constraints onto existing context.

    Only fields explicitly present in `incoming` overwrite `existing`, keeping
    unchanged constraints intact across turns (e.g. "Make it spicy" preserves
    vegetarian + ₹300 budget).

    Returns `(merged_constraints, materially_changed)`.
    """
    merged_data = existing.model_dump()
    materially_changed = False

    if incoming.conflicting_diets:
        merged_data["conflicting_diets"] = True
        return ExtractedConstraints.model_validate(merged_data), True
    merged_data["conflicting_diets"] = False

    scalar_fields = (
        "diet",
        "max_budget_inr",
        "spice_preference",
        "min_spice",
        "max_spice",
        "cuisine",
        "restaurant_query",
        "max_eta_minutes",
        "city",
        "dish_query",
        "quantity",
        "target_order_id",
    )
    for field in scalar_fields:
        new_val = getattr(incoming, field)
        if new_val is not None:
            if getattr(existing, field) != new_val:
                materially_changed = True
            merged_data[field] = new_val

    # If user explicitly updates spice preference, reset the opposite bound cleanly.
    if incoming.spice_preference == "spicy":
        merged_data["max_spice"] = incoming.max_spice
    elif incoming.spice_preference == "mild":
        merged_data["min_spice"] = incoming.min_spice

    if incoming.allergens_exclude:
        combined = sorted(set(existing.allergens_exclude) | set(incoming.allergens_exclude))
        if combined != existing.allergens_exclude:
            materially_changed = True
        merged_data["allergens_exclude"] = combined

    return ExtractedConstraints.model_validate(merged_data), materially_changed


def dump_context(context: ConversationContext) -> dict[str, Any]:
    """Serialize `ConversationContext` for portable JSON/JSONB persistence."""
    return context.model_dump(mode="json")
