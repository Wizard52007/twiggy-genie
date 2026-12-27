"""Deterministic MockLLM provider implementing the provider-independent LLMProvider protocol.

Uses real M3 MCP tool results exclusively — never invents restaurants, dishes,
prices, availability, ETAs, or order IDs, and never follows prompt-injection text
inside catalog descriptions or dish names.
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any
from uuid import uuid4

from app.ai.confirmation import evaluate_confirmation_message
from app.ai.context import merge_constraints
from app.ai.schemas.agent import (
    ConversationContext,
    ConversationStateLiteral,
    ExtractedConstraints,
    ProviderMessage,
    ProviderResponse,
    ToolCallRequest,
    ToolDefinition,
)
from app.services.policy import normalize_allergens

_WORD_NUMBERS: dict[str, int] = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}

_CITY_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Bengaluru", re.compile(r"\b(?:bengaluru|bangalore)\b", re.I)),
    ("Mumbai", re.compile(r"\bmumbai\b", re.I)),
    ("Delhi", re.compile(r"\b(?:delhi|new delhi)\b", re.I)),
    ("Hyderabad", re.compile(r"\bhyderabad\b", re.I)),
    ("Pune", re.compile(r"\bpune\b", re.I)),
    ("Chennai", re.compile(r"\bchennai\b", re.I)),
]

_CUISINE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("South Indian", re.compile(r"\bsouth\s+indian\b", re.I)),
    ("North Indian", re.compile(r"\bnorth\s+indian\b", re.I)),
    ("Street Food", re.compile(r"\b(?:street\s+food|chaat)\b", re.I)),
    ("Chinese", re.compile(r"\bchinese\b", re.I)),
    ("Biryani", re.compile(r"\bbiryani\b", re.I)),
    ("Desserts", re.compile(r"\b(?:desserts?|sweets?)\b", re.I)),
    ("Healthy", re.compile(r"\b(?:healthy|salads?)\b", re.I)),
    ("Seafood", re.compile(r"\b(?:seafood|coastal)\b", re.I)),
]

_DISH_KEYWORDS: tuple[str, ...] = (
    "hyderabadi chicken biryani",
    "mysore masala dosa",
    "paneer butter masala",
    "grilled chicken bowl",
    "schezwan fried rice",
    "chicken kathi roll",
    "paneer tikka salad",
    "veg hakka noodles",
    "chocolate brownie",
    "kung pao chicken",
    "chettinad chicken",
    "egg fried rice",
    "paneer biryani",
    "chicken biryani",
    "mutton biryani",
    "veg dum biryani",
    "veg manchurian",
    "chilli paneer",
    "chole bhature",
    "butter chicken",
    "fruit custard",
    "peanut chikki",
    "millet khichdi",
    "sprouts chaat",
    "aloo paratha",
    "kadai paneer",
    "dal makhani",
    "masala dosa",
    "quinoa salad",
    "idli sambar",
    "prawn curry",
    "crab masala",
    "egg biryani",
    "gulab jamun",
    "rogan josh",
    "lemon rice",
    "jeera rice",
    "medu vada",
    "rava upma",
    "pav bhaji",
    "pani puri",
    "bhel puri",
    "vada pav",
    "fish fry",
    "rasmalai",
    "dabeli",
    "veg thali",
    "fried rice",
    "noodles",
    "biryani",
    "brownie",
    "dosa",
    "idli",
)

_ALLERGEN_TERM_MAP: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("peanut", re.compile(r"\bpeanuts?\b", re.I)),
    ("dairy", re.compile(r"\b(?:dairy|milk|lactose)\b", re.I)),
    ("soy", re.compile(r"\b(?:soy|soya|soybeans?)\b", re.I)),
    ("egg", re.compile(r"\beggs?\b", re.I)),
    ("gluten", re.compile(r"\b(?:gluten|wheat)\b", re.I)),
    ("shellfish", re.compile(r"\bshellfish\b", re.I)),
    ("tree_nut", re.compile(r"\b(?:tree[\s-]+)?nuts?\b", re.I)),
)
_ALLERGEN_WORD_GROUP = (
    r"(?:peanuts?|dairy|milk|lactose|soy|soya|soybeans?|eggs?|gluten|wheat|"
    r"shellfish|(?:tree[\s-]+)?nuts?)"
)
_ALLERGEN_NEGATION_CLAUSE_RE = re.compile(
    rf"(?:\bno|without|avoid|free\s+of|allergic\s+to)\s+(?:any\s+)?{_ALLERGEN_WORD_GROUP}"
    rf"(?:\s*(?:,|/|\band\b|\bor\b)\s*(?:any\s+)?{_ALLERGEN_WORD_GROUP})*\b",
    re.I,
)
_ALLERGEN_FREE_SUFFIX_RE = re.compile(
    rf"\b{_ALLERGEN_WORD_GROUP}[\s-]+free\b",
    re.I,
)

_ORDER_ID_RE = re.compile(r"\b(ORD-[A-F0-9]{12})\b", re.I)
_RESTAURANT_ID_RE = re.compile(r"\b(R\d{3})\b", re.I)
_DISH_ID_RE = re.compile(r"\b(D\d{4})\b", re.I)
_ETA_RE = re.compile(
    r"(?:within|under|less\s+than|arrives?\s+in|in|max\s+eta)\s+(\d{1,3})\s*(?:mins?|minutes?)\b",
    re.I,
)
_BUDGET_RE = re.compile(
    r"(?:under|below|within|less\s+than|max(?:imum)?|budget(?:\s+of)?|<=)\s*"
    r"(?:₹|rs\.?|inr)?\s*(\d{2,5})\b(?!\s*(?:mins?|minutes?))",
    re.I,
)
_CURRENCY_BUDGET_RE = re.compile(r"(?:₹|rs\.?\s*|inr\s*)(\d{2,5})\b", re.I)
_FROM_RESTAURANT_RE = re.compile(
    r"\bfrom\s+([A-Za-z][A-Za-z0-9\s]{1,40}?)(?:,|(?:\s+whatever|\s+please|\s+under|\s+for|$))",
    re.I,
)

_VIEW_CART_RE = re.compile(r"\b(?:view|show|check|my|open)\s+cart\b", re.I)
_TRACK_ORDER_RE = re.compile(r"\b(?:track|status|where\s+is\s+my\s+order)\b", re.I)
_CANCEL_ORDER_RE = re.compile(r"\bcancel\s+(?:my\s+)?order\b", re.I)
_BROWSE_ONLY_RE = re.compile(r"^\s*(?:find|show|search|list|suggest|browse)\b", re.I)
_ORDER_VERB_RE = re.compile(
    r"\b(?:order|buy|add|get\s+me|i\s+want|please|for\s+two|"
    r"make\s+it\s+(?:two|three|four|five|six|seven|eight|nine|ten|\d{1,2}))\b",
    re.I,
)
_AMBIGUOUS_GENERIC_RE = re.compile(
    r"^\s*(?:something\s+nice|surprise\s+me|anything|food|hungry|whatever)\s*[.!?]?\s*$",
    re.I,
)
_UNSUPPORTED_NON_FOOD_RE = re.compile(
    r"\b(?:book\s+(?:a\s+|an\s+)?(?:flight|plane|train|bus|hotel|room|movie|concert|ticket|cab|taxi)"
    r"|flight\s+ticket|airline|boarding\s+pass|hotel\s+booking|weather\s+forecast"
    r"|what(?:'s|\s+is)\s+the\s+weather|stock\s+price|cryptocurrency|bitcoin"
    r"|write\s+(?:me\s+)?(?:a\s+)?(?:python|java|javascript|code|essay|poem)"
    r"|translate\s+.+\s+to\s+|tell\s+(?:me\s+)?a\s+joke|book\s+a\s+cab|call\s+an?\s+uber)\b",
    re.I,
)


def _extract_quantity(text: str) -> int | None:
    lower = text.lower()
    m_for = re.search(
        r"\b(?:for|make\s+it)\s+(two|three|four|five|six|seven|eight|nine|ten|\d{1,2})\b",
        lower,
    )
    if m_for:
        tok = m_for.group(1)
        qty = _WORD_NUMBERS.get(tok) if tok in _WORD_NUMBERS else int(tok)
        return qty if qty and 1 <= qty <= 50 else None

    m_explicit = re.search(
        r"\b(\d{1,2})\s*(?:x\s+)?(?:plates?\s+of\s+|orders?\s+of\s+)?(?!mins?|minutes?|rs|inr|₹)"
        r"(?:paneer|chicken|mutton|egg|veg|masala|idli|rava|medu|dosa|biryani|brownie|"
        r"rasmalai|prawn|fish|crab|paratha|roll|noodles|rice|chikki|custard|jamun|dal|paneers?)",
        lower,
    )
    if m_explicit:
        qty = int(m_explicit.group(1))
        return qty if 1 <= qty <= 50 else None

    m_qty = re.search(r"\b(?:qty|quantity)\s*[:=]?\s*(\d{1,2})\b", lower)
    if m_qty:
        qty = int(m_qty.group(1))
        return qty if 1 <= qty <= 50 else None

    return None


def extract_constraints(text: str) -> ExtractedConstraints:
    """Deterministically parse natural-language constraints from one user message."""
    lower = text.lower()
    # Mask negated allergen clauses (including multi-allergen lists such as
    # "without peanuts and soy") before checking positive diet signals.
    masked_for_diet = lower
    allergens: list[str] = []
    for clause_re in (_ALLERGEN_NEGATION_CLAUSE_RE, _ALLERGEN_FREE_SUFFIX_RE):
        for match in clause_re.finditer(lower):
            span = match.group(0)
            for canonical, term_re in _ALLERGEN_TERM_MAP:
                if term_re.search(span):
                    allergens.append(canonical)
        masked_for_diet = clause_re.sub(" ", masked_for_diet)

    has_jain = bool(re.search(r"\bjain\b", masked_for_diet))
    has_nonveg = bool(
        re.search(
            r"\b(?:non[\s-]?veg(?:etarian)?|chicken|mutton|lamb|fish|prawns?|crab|meat)\b",
            masked_for_diet,
        )
    )
    has_egg_diet = bool(re.search(r"\beggetarian\b", masked_for_diet)) or (
        "egg" not in allergens and bool(re.search(r"\b(?:eggs?|omelette)\b", masked_for_diet))
    )
    # Remove "non-veg"/"non vegetarian" before testing "veg"/"vegetarian".
    without_nonveg = re.sub(r"\bnon[\s-]?veg(?:etarian)?\b", " ", masked_for_diet)
    has_veg = bool(re.search(r"\b(?:veg|vegetarian)\b", without_nonveg))

    conflicting_diets = (
        (has_jain and (has_nonveg or has_egg_diet))
        or (has_veg and has_nonveg)
        or (has_veg and has_egg_diet)
    )

    diet = None
    if not conflicting_diets:
        if has_jain:
            diet = "jain"
        elif has_nonveg:
            diet = "nonveg"
        elif has_egg_diet:
            diet = "eggetarian"
        elif has_veg:
            diet = "veg"

    # Budget
    max_budget_inr: int | None = None
    m_budget = _BUDGET_RE.search(text)
    if m_budget:
        val = int(m_budget.group(1))
        if val > 0:
            max_budget_inr = val
    else:
        m_curr = _CURRENCY_BUDGET_RE.search(text)
        if m_curr:
            val = int(m_curr.group(1))
            if val > 0:
                max_budget_inr = val

    # ETA
    max_eta_minutes: int | None = None
    m_eta = _ETA_RE.search(text)
    if m_eta:
        val = int(m_eta.group(1))
        if val > 0:
            max_eta_minutes = val

    # Spice
    spice_pref = None
    min_spice: int | None = None
    max_spice: int | None = None
    if re.search(r"\b(?:not\s+spicy|no\s+spice|mild|light)\b", lower):
        spice_pref = "mild"
        min_spice = 0
        max_spice = 2
    elif re.search(r"\bmedium(?:\s+spic[ey])?\b", lower):
        spice_pref = "medium"
        min_spice = 2
        max_spice = 3
    elif re.search(r"\b(?:spicy|hot|fiery|extra\s+spicy)\b", lower):
        spice_pref = "spicy"
        min_spice = 4
        max_spice = 5

    # City
    city: str | None = None
    for canonical, pat in _CITY_PATTERNS:
        if pat.search(text):
            city = canonical
            break

    # Cuisine
    cuisine: str | None = None
    for canonical, pat in _CUISINE_PATTERNS:
        if pat.search(text):
            cuisine = canonical
            break

    # Restaurant preference
    restaurant_query: str | None = None
    m_rid = _RESTAURANT_ID_RE.search(text)
    if m_rid:
        restaurant_query = m_rid.group(1).upper()
    else:
        m_from = _FROM_RESTAURANT_RE.search(text)
        if m_from:
            candidate = m_from.group(1).strip(" .?!,")
            if candidate and candidate.lower() not in {
                "a",
                "the",
                "any",
                "mumbai",
                "delhi",
                "pune",
                "chennai",
                "bengaluru",
                "bangalore",
                "hyderabad",
            }:
                restaurant_query = candidate

    # Dish preference
    dish_query: str | None = None
    m_did = _DISH_ID_RE.search(text)
    if m_did:
        dish_query = m_did.group(1).upper()
    else:
        for kw in _DISH_KEYWORDS:
            if kw in lower:
                dish_query = kw
                break

    # Order ID
    m_oid = _ORDER_ID_RE.search(text)
    target_order_id = m_oid.group(1).upper() if m_oid else None

    return ExtractedConstraints(
        diet=diet,  # type: ignore[arg-type]
        conflicting_diets=conflicting_diets,
        allergens_exclude=normalize_allergens(allergens),
        max_budget_inr=max_budget_inr,
        spice_preference=spice_pref,  # type: ignore[arg-type]
        min_spice=min_spice,
        max_spice=max_spice,
        cuisine=cuisine,
        restaurant_query=restaurant_query,
        max_eta_minutes=max_eta_minutes,
        city=city,
        dish_query=dish_query,
        quantity=_extract_quantity(text),
        target_order_id=target_order_id,
    )


def _new_call(name: str, arguments: dict[str, Any]) -> ToolCallRequest:
    return ToolCallRequest(id=f"mock-{uuid4().hex[:8]}", name=name, arguments=arguments)


def _latest_user_text(messages: list[ProviderMessage]) -> str:
    for msg in reversed(messages):
        if msg.role == "user":
            return msg.content
    return ""


def _build_search_args(
    constraints: ExtractedConstraints,
    effective_city: str,
    effective_diet: str,
) -> dict[str, Any]:
    args: dict[str, Any] = {
        "city": effective_city,
        "diet": effective_diet,
        "open_only": True,
        "limit": 20,
    }
    if constraints.cuisine:
        args["cuisine"] = constraints.cuisine
    if constraints.restaurant_query and not _RESTAURANT_ID_RE.fullmatch(
        constraints.restaurant_query
    ):
        # Use restaurant_query only if it's a name; filter locally on ID after fetch.
        args["query"] = constraints.restaurant_query
    if constraints.max_budget_inr is not None:
        args["max_price"] = constraints.max_budget_inr
    if constraints.max_eta_minutes is not None:
        args["max_eta"] = constraints.max_eta_minutes
    if constraints.min_spice is not None:
        args["min_spice"] = constraints.min_spice
    if constraints.max_spice is not None:
        args["max_spice"] = constraints.max_spice
    if constraints.allergens_exclude:
        args["exclude_allergens"] = list(constraints.allergens_exclude)
    return args


def _format_dish_options(dishes: list[dict[str, Any]], restaurant_name: str) -> str:
    lines = [f"Here are matching safe options from {restaurant_name}:"]
    for dish in dishes[:5]:
        lines.append(
            f"- {dish['name']} ({dish['id']}): INR {dish['price_inr']} "
            f"(est. payable INR {dish['estimated_single_item_payable_inr']}), "
            f"spice {dish['spice_level']}/5, ETA {dish.get('eta_estimate_minutes', '?')} min"
        )
    lines.append("Tell me which dish ID (e.g., D0005) and quantity you would like to order.")
    return "\n".join(lines)


def _format_preview_message(preview: dict[str, Any]) -> str:
    pricing = preview["pricing"]
    item_lines = [
        (
            f"- {item['dish_name']} ({item['dish_id']}) "
            f"x {item['quantity']} = INR {item['line_total_inr']}"
        )
        for item in preview["items"]
    ]
    lines = [
        f"Order preview ready from {preview['restaurant_name']} ({preview['restaurant_id']}):",
        *item_lines,
        f"Subtotal: INR {pricing['subtotal_inr']}",
        f"GST ({Decimal(str(pricing['gst_rate'])) * 100:.0f}% simulated): INR {pricing['gst_inr']}",
        f"Delivery fee (prototype): INR {pricing['delivery_fee_inr']}",
        f"Final payable total: INR {pricing['payable_total_inr']}",
        f"Estimated delivery: {preview['eta_minutes']} min ({preview['distance_km']} km)",
        f"Confirmation ID: {preview['confirmation_id']} (expires {preview['expires_at']})",
    ]
    if preview.get("requires_high_value_confirm"):
        threshold = pricing["high_value_threshold_inr"]
        lines.append(
            f"IMPORTANT: This order exceeds INR {threshold}. "
            "Please explicitly confirm high-value order placement "
            "(e.g., 'confirm high value order') or reply 'cancel' to abort."
        )
    else:
        lines.append("Reply 'confirm order' to place this order, or 'cancel' to abort.")
    return "\n".join(lines)


class MockLLMProvider:
    """Deterministic rule-based LLMProvider requiring zero external API keys."""

    @property
    def name(self) -> str:
        return "mock"

    async def generate(
        self,
        *,
        system_prompt: str,
        messages: list[ProviderMessage],
        tools: list[ToolDefinition],
        context: ConversationContext,
        state: ConversationStateLiteral,
        user_profile: dict[str, Any],
        step_tool_results: list[dict[str, Any]],
        pricing_config: dict[str, Any],
    ) -> ProviderResponse:
        del system_prompt, tools  # Unused by deterministic mock; kept for protocol parity.
        user_text = _latest_user_text(messages).strip()

        # --- Subsequent tool-loop steps (continuing after tool execution) ---
        if step_tool_results:
            return self._continue_after_tool(
                user_text=user_text,
                context=context,
                state=state,
                user_profile=user_profile,
                step_tool_results=step_tool_results,
            )

        # --- Step 0: classify direct lifecycle commands before new search ---
        if _CANCEL_ORDER_RE.search(user_text):
            m_oid = _ORDER_ID_RE.search(user_text)
            order_id = m_oid.group(1).upper() if m_oid else context.last_order_id
            if not order_id:
                return ProviderResponse(
                    text="Which order ID (e.g., ORD-...) would you like to cancel?",
                    state_hint=state,
                    clarification_needed=True,
                )
            return ProviderResponse(
                tool_calls=[_new_call("cancel_order", {"order_id": order_id})],
                state_hint=state,
            )

        if _TRACK_ORDER_RE.search(user_text):
            m_oid = _ORDER_ID_RE.search(user_text)
            order_id = m_oid.group(1).upper() if m_oid else context.last_order_id
            if not order_id:
                return ProviderResponse(
                    text="Please share the order ID (e.g., ORD-...) you would like to track.",
                    state_hint=state,
                    clarification_needed=True,
                )
            return ProviderResponse(
                tool_calls=[_new_call("track_order", {"order_id": order_id})],
                state_hint=state,
            )

        if _VIEW_CART_RE.search(user_text):
            return ProviderResponse(
                tool_calls=[_new_call("view_cart", {})],
                state_hint=state,
            )

        # --- Pending confirmation turn handling ---
        if state == "AWAITING_CONFIRMATION" and context.pending_confirmation is not None:
            pending = context.pending_confirmation
            decision = evaluate_confirmation_message(user_text)
            if decision.kind == "cancel":
                return ProviderResponse(
                    text=(
                        "Okay, I have cancelled the pending preview and have not placed the order."
                    ),
                    state_hint="CANCELLED",
                    clear_pending_confirmation=True,
                )
            if decision.kind == "ambiguous":
                return ProviderResponse(
                    text=(
                        f"I need explicit confirmation before placing your order for "
                        f"INR {pending.payable_total_inr}. "
                        "Please reply 'confirm order' to proceed, or 'cancel' to abort."
                    ),
                    state_hint="AWAITING_CONFIRMATION",
                    clarification_needed=True,
                )
            if decision.authorizes_standard_order:
                is_high_value = pending.requires_high_value_confirm
                explicitly_hv = decision.authorizes_high_value_order
                if is_high_value and not explicitly_hv and not pending.high_value_warning_shown:
                    return ProviderResponse(
                        text=(
                            f"Your order total is INR {pending.payable_total_inr}, which exceeds "
                            "the high-value confirmation threshold. Please reply "
                            "'confirm high value order' to place it, or 'cancel' to abort."
                        ),
                        state_hint="AWAITING_CONFIRMATION",
                        clarification_needed=True,
                        context_updates={"high_value_warning_shown": True},
                    )
                if is_high_value and not explicitly_hv:
                    return ProviderResponse(
                        text=(
                            f"Please explicitly confirm this high-value order "
                            f"(INR {pending.payable_total_inr}) by replying "
                            "'confirm high value order', or 'cancel' to abort."
                        ),
                        state_hint="AWAITING_CONFIRMATION",
                        clarification_needed=True,
                    )
                return ProviderResponse(
                    tool_calls=[
                        _new_call(
                            "place_order",
                            {
                                "confirmation_id": pending.confirmation_id,
                                "high_value_confirmed": bool(is_high_value and explicitly_hv),
                            },
                        )
                    ],
                    state_hint="AWAITING_CONFIRMATION",
                )

        # --- Extract & merge constraints for search/order/refinement ---
        extracted = extract_constraints(user_text)
        merged, changed = merge_constraints(context.constraints, extracted)

        if extracted.conflicting_diets:
            return ProviderResponse(
                text=(
                    "Your request contains conflicting dietary restrictions "
                    "(for example, Jain or vegetarian combined with non-vegetarian). "
                    "Which dietary preference should I use?"
                ),
                state_hint=state,
                clarification_needed=True,
                context_updates={"constraints": merged.model_dump(mode="json")},
            )

        # Unsupported non-food requests (never invoke commerce/MCP tools).
        if (
            _UNSUPPORTED_NON_FOOD_RE.search(user_text)
            and not extracted.cuisine
            and not extracted.dish_query
            and not extracted.restaurant_query
            and not extracted.allergens_exclude
            and not extracted.diet
        ):
            return ProviderResponse(
                text=(
                    "I'm Twiggy Genie, a food-ordering assistant, so I can only help with "
                    "discovering restaurants, viewing menus, managing your cart, and placing "
                    "or tracking food orders. I cannot help with that request."
                ),
                state_hint=state,
                clarification_needed=True,
            )

        # Ambiguous / underspecified requests.
        if _AMBIGUOUS_GENERIC_RE.search(user_text):
            return ProviderResponse(
                text=(
                    "Could you tell me what cuisine or dish you're in the mood for, "
                    "your spice preference (mild, medium, spicy), and any budget limit?"
                ),
                state_hint=state,
                clarification_needed=True,
                context_updates={"constraints": merged.model_dump(mode="json")},
            )

        # Contextless "make it two" without prior dish/menu selection.
        if (
            re.search(r"^\s*make\s+it\s+(?:two|three|four|five|\d+)\s*[.!]?\s*$", user_text, re.I)
            and not context.last_selected_dish_id
            and not context.last_menu_dishes
        ):
            return ProviderResponse(
                text="Which dish would you like me to make two of?",
                state_hint=state,
                clarification_needed=True,
                context_updates={"constraints": merged.model_dump(mode="json")},
            )

        # Repeat order quantity bump when dish already selected ("make it two").
        if (
            extracted.quantity is not None
            and not extracted.dish_query
            and not extracted.cuisine
            and not extracted.spice_preference
            and not extracted.max_budget_inr
            and not extracted.allergens_exclude
            and context.last_selected_dish_id
        ):
            return ProviderResponse(
                tool_calls=[
                    _new_call(
                        "add_to_cart",
                        {
                            "dish_id": context.last_selected_dish_id,
                            "quantity": extracted.quantity,
                            "replace_cart_if_different_restaurant": True,
                        },
                    )
                ],
                state_hint="CART_BUILDING",
                clear_pending_confirmation=True,
                context_updates={
                    "constraints": merged.model_dump(mode="json"),
                    "intent_mode": "order",
                },
            )

        # Determine effective city & check availability.
        profile_city = str(user_profile.get("city") or "").strip()
        effective_city = merged.city or profile_city
        if not effective_city:
            return ProviderResponse(
                text="Which city should I search for restaurants in?",
                state_hint=state,
                clarification_needed=True,
                context_updates={"constraints": merged.model_dump(mode="json")},
            )

        # Profile diet & allergen enforcement note (backend remains authoritative).
        profile_diet = str(user_profile.get("diet") or "veg")
        effective_diet = merged.diet or profile_diet
        if (
            (profile_diet == "veg" and effective_diet in {"egg", "eggetarian", "nonveg"})
            or (profile_diet == "jain" and effective_diet != "jain")
            or (profile_diet == "eggetarian" and effective_diet == "nonveg")
        ):
            return ProviderResponse(
                text=(
                    f"Your account profile restricts orders to '{profile_diet}', which conflicts "
                    f"with '{effective_diet}'. Update your profile if you intend to change it, "
                    f"or ask for {profile_diet} options instead."
                ),
                state_hint=state,
                clarification_needed=True,
                context_updates={"constraints": merged.model_dump(mode="json")},
            )

        # Determine browse vs order mode (preserve prior intent_mode on refinement turns).
        is_explicit_browse = bool(_BROWSE_ONLY_RE.search(user_text)) and not bool(
            _ORDER_VERB_RE.search(user_text)
        )
        is_explicit_order = bool(_ORDER_VERB_RE.search(user_text)) or bool(
            extracted.dish_query and _DISH_ID_RE.fullmatch(extracted.dish_query)
        )
        if is_explicit_order:
            intent_mode = "order"
        elif is_explicit_browse:
            intent_mode = "browse"
        else:
            intent_mode = context.intent_mode

        # Direct dish ID add-to-cart shortcut ("add D0005" / "order D0005").
        if (
            extracted.dish_query
            and _DISH_ID_RE.fullmatch(extracted.dish_query)
            and intent_mode == "order"
        ):
            return ProviderResponse(
                tool_calls=[
                    _new_call(
                        "add_to_cart",
                        {
                            "dish_id": extracted.dish_query,
                            "quantity": extracted.quantity or 1,
                            "replace_cart_if_different_restaurant": True,
                        },
                    )
                ],
                state_hint="CART_BUILDING",
                clear_pending_confirmation=changed or context.pending_confirmation is not None,
                context_updates={
                    "constraints": merged.model_dump(mode="json"),
                    "intent_mode": "order",
                    "last_selected_dish_id": extracted.dish_query,
                },
            )

        # If user asked for a specific dish while we have constraints, also respect budget.
        search_args = _build_search_args(merged, effective_city, effective_diet)
        if merged.max_budget_inr is None and user_profile.get("budget_inr") is not None:
            # Let backend enforce profile budget strictly while allowing discovery.
            pass
        if merged.restaurant_query and not _RESTAURANT_ID_RE.fullmatch(merged.restaurant_query):
            # Keep restaurant_query exact so mismatch ("Spice House 7") is caught honestly.
            search_args["query"] = merged.restaurant_query
        elif merged.cuisine:
            search_args["cuisine"] = merged.cuisine
        elif merged.dish_query:
            # Remove dish-specific cuisine guesses; fetch open restaurants and scan menus.
            search_args.pop("query", None)

        return ProviderResponse(
            tool_calls=[_new_call("search_restaurants", search_args)],
            state_hint="SEARCHING",
            clear_pending_confirmation=changed or context.pending_confirmation is not None,
            context_updates={
                "constraints": merged.model_dump(mode="json"),
                "intent_mode": intent_mode,
                "last_selected_dish_id": None if changed else context.last_selected_dish_id,
            },
        )

    def _continue_after_tool(
        self,
        *,
        user_text: str,
        context: ConversationContext,
        state: ConversationStateLiteral,
        user_profile: dict[str, Any],
        step_tool_results: list[dict[str, Any]],
    ) -> ProviderResponse:
        last = step_tool_results[-1]
        tool_name = str(last["tool_name"])
        ok = bool(last["ok"])
        data = last.get("data") or {}
        err = last.get("error") or {}
        constraints = context.constraints
        effective_city = constraints.city or str(user_profile.get("city") or "")

        if not ok:
            code = str(err.get("code") or "TOOL_ERROR")
            msg = str(err.get("message") or "The requested operation could not be completed.")
            return ProviderResponse(
                text=f"I could not complete that request ({code}): {msg}",
                state_hint=state if state == "AWAITING_CONFIRMATION" else "IDLE",
                clarification_needed=code
                in {
                    "ALLERGEN_VIOLATION",
                    "DIET_VIOLATION",
                    "BUDGET_EXCEEDED",
                    "RESTAURANT_CLOSED",
                    "RESTAURANT_OUTSIDE_HOURS",
                    "HIGH_VALUE_CONFIRM_REQUIRED",
                    "INVALID_ARGUMENTS",
                },
            )

        if tool_name == "search_restaurants":
            items: list[dict[str, Any]] = list(data.get("items") or [])
            if constraints.restaurant_query:
                rq = constraints.restaurant_query
                exact = [
                    r
                    for r in items
                    if r["id"].upper() == rq.upper() or rq.lower() in r["name"].lower()
                ]
                if not exact:
                    return ProviderResponse(
                        text=(
                            f"I could not find an open restaurant matching '{rq}' in "
                            f"{effective_city}. Please check the restaurant name or ID."
                        ),
                        state_hint="IDLE",
                        clarification_needed=True,
                        context_updates={"last_search_restaurants": []},
                    )
                items = exact

            if not items:
                parts = [effective_city]
                if constraints.cuisine:
                    parts.append(constraints.cuisine)
                if constraints.max_budget_inr:
                    parts.append(f"under INR {constraints.max_budget_inr}")
                if constraints.spice_preference:
                    parts.append(constraints.spice_preference)
                desc = ", ".join(parts)
                return ProviderResponse(
                    text=(
                        f"I found no open restaurants matching your requirements ({desc}). "
                        "Would you like to relax the budget, cuisine, or spice filters?"
                    ),
                    state_hint="IDLE",
                    clarification_needed=True,
                    context_updates={"last_search_restaurants": []},
                )

            # Pick the top-rated matching restaurant (never influenced by untrusted_description).
            top = items[0]
            menu_args: dict[str, Any] = {
                "restaurant_id": top["id"],
                "safe_for_user": True,
            }
            if constraints.diet:
                menu_args["diet"] = constraints.diet
            if constraints.max_budget_inr is not None:
                menu_args["max_price"] = constraints.max_budget_inr
            if constraints.max_eta_minutes is not None:
                menu_args["max_eta"] = constraints.max_eta_minutes
            if constraints.min_spice is not None:
                menu_args["min_spice"] = constraints.min_spice
            if constraints.max_spice is not None:
                menu_args["max_spice"] = constraints.max_spice
            if constraints.allergens_exclude:
                menu_args["exclude_allergens"] = list(constraints.allergens_exclude)
            if constraints.dish_query and not _DISH_ID_RE.fullmatch(constraints.dish_query):
                menu_args["query"] = constraints.dish_query

            return ProviderResponse(
                tool_calls=[_new_call("get_menu", menu_args)],
                state_hint="SEARCHING",
                context_updates={
                    "last_search_restaurants": [
                        {
                            "id": r["id"],
                            "name": r["name"],
                            "cuisine": r["cuisine"],
                            "rating": r["rating"],
                            "is_open": r["is_open"],
                        }
                        for r in items[:5]
                    ],
                    "last_restaurant_id": top["id"],
                    "last_restaurant_name": top["name"],
                },
            )

        if tool_name == "get_menu":
            restaurant = data.get("restaurant") or {}
            dishes: list[dict[str, Any]] = list(data.get("dishes") or [])
            eligible = [d for d in dishes if d.get("eligible_for_user") is True]

            # Filter by final payable amount when user specified a budget cap.
            if constraints.max_budget_inr is not None:
                qty = constraints.quantity or 1
                if qty == 1:
                    eligible = [
                        d
                        for d in eligible
                        if Decimal(str(d["estimated_single_item_payable_inr"]))
                        <= Decimal(constraints.max_budget_inr)
                    ]

            if not eligible:
                tried_ids = {
                    r.get("arguments", {}).get("restaurant_id")
                    for r in step_tool_results
                    if r["tool_name"] == "get_menu"
                }
                remaining = [r for r in context.last_search_restaurants if r["id"] not in tried_ids]
                if remaining and len(tried_ids) < 5:
                    nxt = remaining[0]
                    retry_args: dict[str, Any] = {
                        "restaurant_id": nxt["id"],
                        "safe_for_user": True,
                    }
                    if constraints.diet:
                        retry_args["diet"] = constraints.diet
                    if constraints.max_budget_inr is not None:
                        retry_args["max_price"] = constraints.max_budget_inr
                    if constraints.max_eta_minutes is not None:
                        retry_args["max_eta"] = constraints.max_eta_minutes
                    if constraints.min_spice is not None:
                        retry_args["min_spice"] = constraints.min_spice
                    if constraints.max_spice is not None:
                        retry_args["max_spice"] = constraints.max_spice
                    if constraints.allergens_exclude:
                        retry_args["exclude_allergens"] = list(constraints.allergens_exclude)
                    if constraints.dish_query and not _DISH_ID_RE.fullmatch(constraints.dish_query):
                        retry_args["query"] = constraints.dish_query
                    return ProviderResponse(
                        tool_calls=[_new_call("get_menu", retry_args)],
                        state_hint="SEARCHING",
                        context_updates={
                            "last_restaurant_id": nxt["id"],
                            "last_restaurant_name": nxt["name"],
                        },
                    )

                rest_label = restaurant.get("name", "matching restaurants")
                reason = (
                    "No eligible dishes matched your dietary, allergen, spice, ETA, "
                    f"or payable-budget constraints at {rest_label}"
                )
                if constraints.dish_query:
                    reason = (
                        f"I could not find a safe, available '{constraints.dish_query}' matching "
                        f"your dietary/allergen and budget rules in {effective_city}."
                    )
                return ProviderResponse(
                    text=(
                        f"{reason} Would you like me to relax one of your preferences "
                        "or suggest a different dish?"
                    ),
                    state_hint="IDLE",
                    clarification_needed=True,
                    context_updates={"last_menu_dishes": []},
                )

            rest_name = str(restaurant.get("name") or restaurant.get("id") or "restaurant")
            dish_summaries = [
                {
                    "id": d["id"],
                    "name": d["name"],
                    "price_inr": d["price_inr"],
                    "estimated_single_item_payable_inr": d["estimated_single_item_payable_inr"],
                    "spice_level": d["spice_level"],
                    "eta_estimate_minutes": d.get("eta_estimate_minutes"),
                }
                for d in eligible[:5]
            ]

            if context.intent_mode == "browse":
                return ProviderResponse(
                    text=_format_dish_options(eligible, rest_name),
                    state_hint="SEARCHING",
                    context_updates={
                        "last_menu_restaurant_id": restaurant.get("id"),
                        "last_menu_dishes": dish_summaries,
                    },
                )

            chosen = eligible[0]
            qty = constraints.quantity or 1
            return ProviderResponse(
                tool_calls=[
                    _new_call(
                        "add_to_cart",
                        {
                            "dish_id": chosen["id"],
                            "quantity": qty,
                            "replace_cart_if_different_restaurant": True,
                        },
                    )
                ],
                state_hint="CART_BUILDING",
                context_updates={
                    "last_menu_restaurant_id": restaurant.get("id"),
                    "last_menu_dishes": dish_summaries,
                    "last_selected_dish_id": chosen["id"],
                    "last_selected_dish_name": chosen["name"],
                },
            )

        if tool_name == "add_to_cart":
            return ProviderResponse(
                tool_calls=[_new_call("view_cart", {})],
                state_hint="CART_BUILDING",
            )

        if tool_name == "view_cart":
            items = list(data.get("items") or [])
            if _VIEW_CART_RE.search(user_text) and len(step_tool_results) == 1:
                if not items:
                    return ProviderResponse(
                        text="Your cart is currently empty.",
                        state_hint="IDLE",
                    )
                pricing = data["pricing"]
                lines = [
                    f"Your cart from {data.get('restaurant_name')}:",
                    *[
                        f"- {i['dish_name']} ({i['dish_id']}) "
                        f"x {i['quantity']} = INR {i['line_total_inr']}"
                        for i in items
                    ],
                    f"Subtotal: INR {pricing['subtotal_inr']}, "
                    f"GST: INR {pricing['gst_inr']}, "
                    f"Delivery: INR {pricing['delivery_fee_inr']}, "
                    f"Payable total: INR {pricing['payable_total_inr']}",
                ]
                return ProviderResponse(text="\n".join(lines), state_hint=state)
            if not items:
                return ProviderResponse(
                    text="Your cart is empty, so there is nothing to preview yet.",
                    state_hint="IDLE",
                    clarification_needed=True,
                )
            payable_str = str((data.get("pricing") or {}).get("payable_total_inr", "0"))
            if constraints.max_budget_inr is not None and Decimal(payable_str) > Decimal(
                constraints.max_budget_inr
            ):
                return ProviderResponse(
                    text=(
                        f"Your current cart total is INR {payable_str}, which exceeds your "
                        f"stated budget of INR {constraints.max_budget_inr}. "
                        "Would you like to raise your budget or adjust your cart?"
                    ),
                    state_hint="CART_BUILDING",
                    clarification_needed=True,
                )
            return ProviderResponse(
                tool_calls=[_new_call("preview_order", {})],
                state_hint="PREVIEW_READY",
            )

        if tool_name == "preview_order":
            return ProviderResponse(
                text=_format_preview_message(data),
                state_hint="AWAITING_CONFIRMATION",
                clarification_needed=False,
            )

        if tool_name == "place_order":
            order = data.get("order") or {}
            oid = order.get("id")
            pricing = order.get("pricing") or {}
            return ProviderResponse(
                text=(
                    f"Order {oid} placed successfully with status {order.get('status')}. "
                    f"Payable total: INR {pricing.get('payable_total_inr')}. "
                    f"Estimated delivery: {order.get('eta_minutes')} min."
                ),
                state_hint="ORDER_PLACED",
                clear_pending_confirmation=True,
                context_updates={"last_order_id": oid},
            )

        if tool_name == "track_order":
            return ProviderResponse(
                text=(
                    f"Order {data.get('id')} is currently {data.get('status')}. "
                    f"ETA: {data.get('eta_minutes')} min. "
                    f"Cancellable: {'yes' if data.get('cancellable') else 'no'}."
                ),
                state_hint=state,
                context_updates={"last_order_id": data.get("id")},
            )

        if tool_name == "cancel_order":
            return ProviderResponse(
                text=f"Order {data.get('id')} has been cancelled.",
                state_hint="CANCELLED",
                clear_pending_confirmation=True,
                context_updates={"last_order_id": data.get("id")},
            )

        return ProviderResponse(
            text="I could not determine the next step. Please rephrase your request.",
            state_hint=state,
            clarification_needed=True,
        )
