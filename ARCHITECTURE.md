# Twiggy Genie — System Architecture

**Version:** 1.1 (Finalized Architecture Defaults)  
**Target Deadline:** December 27, 2026, 11:59 PM IST  
**Dataset Source:** `data/raw/` (120 restaurants `R001`–`R120`, 3,000 dishes `D0001`–`D3000`; see [DATASET_AUDIT.md](docs/DATASET_AUDIT.md))

---

## 1. Finalized Architecture Decisions (2026-12-24)

| # | Area | Finalized Decision |
|---:|---|---|
| 1 | **Database** | **SQLite** for initial local development (unblocked by PostgreSQL installation); **SQLAlchemy 2.0 + Alembic** kept strictly portable to PostgreSQL; **Neon PostgreSQL** for deployed production. |
| 2 | **AI / Gemini** | **M0–M3 are not blocked on a Gemini API key.** Implement `MockLLMProvider` first for testing; integrate `GeminiProvider` (`google-genai`) during M4 (Genie AI development). |
| 3 | **Git** | Git initialized in project root (`c:\Users\Sanket\twiggy-genie`). Original `data/raw/` dataset files are preserved untouched and never overwritten or removed. |
| 4 | **MCP Server** | Official Python MCP SDK **Streamable HTTP** server mounted **inside the FastAPI ASGI application at `/mcp`**, with MCP tool implementations logically separated from API routes (`mcp_server/` delegating to shared domain services). |
| 5 | **Restaurant Availability** | Always reject ordering when `is_open=false`. Set **`ENFORCE_OPEN_HOURS=false`** initially to avoid time-dependent evaluation failures (while computing and exposing `within_open_hours` for visibility and optional enforcement). |
| 6 | **Cancellation** | Allow cancellation **only** while an order status is **`PLACED`** or **`ACCEPTED`**. Reject cancellations in `PREPARING`, `OUT_FOR_DELIVERY`, `DELIVERED`, or `CANCELLED` (`409 INVALID_STATE_TRANSITION`). |
| 7 | **Pricing & Budget** | Configurable constants (never hardcoded): **`DELIVERY_FEE_INR=20`** default and **`GST_RATE=0.05`** (5% simulation rate), explicitly documented as **prototype assumptions**. Budget limits and the `> ₹2,000` confirmation threshold are evaluated against the **final payable amount**. |
| 8 | **Dataset Fidelity** | Preserve every original restaurant (`R001`–`R120`) and dish (`D0001`–`D3000`) ID. **Never** add a `UNIQUE` constraint on `(restaurant_id, name)`. Evaluate allergen validation independently of `veg_type`. Do **not** silently fix inconsistent sample intents or restaurant records; maintain an explicit inconsistency registry (§4.4 & [DATASET_AUDIT.md](docs/DATASET_AUDIT.md)). |

---

## 2. Architectural Principles

1. **Deterministic Backend Safety (Zero Trust in LLM):** Dietary rules, allergen exclusions, payable-amount budget caps, `> ₹2,000` extra confirmation gates, restaurant `is_open` checks, user isolation, delivery address ownership, and order confirmation tokens are **all enforced in the Commerce API domain layer**.
2. **Untrusted Data Plane vs Trusted Control Plane:** All restaurant and dish fields — especially `description`, which contains 8 verified prompt-injection payloads — are treated strictly as untrusted data. They never enter system instructions and cannot mutate addresses, bypass confirmations, or override tool arguments.
3. **Single Source of Truth:** Both the REST API (Web UI, eval harness) and the mounted MCP Server (`/mcp`) invoke the **same domain services** and database layer. Zero duplicated business logic.
4. **Provider-Independent AI Core:** A narrow `LLMProvider` protocol isolates Gemini (`google-genai`) and `MockLLMProvider` from orchestration, tool dispatch, and UI code.
5. **Dual-Database Portability:** Models, types, migrations, and queries must work identically on local **SQLite** and production **Neon PostgreSQL** without raw dialect-specific SQL in services.

---

## 3. High-Level System Overview

Three logical components backed by one relational database (SQLite locally, Neon PostgreSQL in production):

1. **Twiggy Commerce API** (`backend/`, Python 3.12 + FastAPI + SQLAlchemy 2.0 + Alembic) — Owns DB schema, migrations, seeding, authentication (including `POST /api/eval/token`), policy enforcement, cart/order lifecycle, ETA & configurable pricing engine, and audit logs.
2. **Twiggy MCP Server** (`mcp_server/`, Official Python MCP SDK, Streamable HTTP mounted at `/mcp`, Bearer-token auth) — Thin, authenticated protocol adapter exposing the 8 required MCP tools. Kept logically separated from FastAPI routers; delegates 100% of business logic to `backend/app/services/`.
3. **Genie AI Web Application** (`frontend/`, Next.js App Router + TypeScript + Tailwind CSS) — Conversational ordering UI, live restaurant/menu browser, persistent cart drawer, interactive order preview & explicit confirmation modal, order tracking & cancellation view, and user profile editor.

```mermaid
flowchart LR
    subgraph Clients["Clients and Graders"]
        User["Browser User"]
        Grader["Automated MCP / API Grader"]
        Eval["Eval Runner (40 Intents)"]
    end

    subgraph Frontend["Genie AI Web App (Next.js / TS / Tailwind)"]
        UI["Chat, Menu, Cart, Preview and Tracking UI"]
    end

    subgraph Backend["FastAPI ASGI Runtime (Python 3.12)"]
        REST["Commerce REST API (/api/v1/*, /api/eval/token)"]
        MCP["Twiggy MCP Server (mounted at /mcp - Streamable HTTP)"]
        Orch["Genie Agent Orchestrator (Tool Loop)"]
        LLM["LLMProvider Interface (MockLLM / Gemini)"]
        Svc["Shared Domain Services, Policy and Pricing"]
    end

    DB[("SQLite (local dev) / Neon PostgreSQL (prod)")]
    ExtLLM["Gemini API (M4+, swappable)"]

    User --> UI
    UI --> REST
    UI --> Orch
    Grader -->|"Bearer Token"| MCP
    Grader -->|"POST /api/eval/token"| REST
    Eval --> REST
    Eval --> Orch

    REST --> Svc
    MCP --> Svc
    Orch --> LLM
    LLM -.->|"M4+ only"| ExtLLM
    Orch -->|"Scoped Tool Calls"| Svc
    Svc --> DB
```

### Component Boundaries & Trust Matrix

| Component | Responsibility | Trust Level | Must NOT Do |
|---|---|---|---|
| **Commerce API** (`/api/v1/*`) | Auth, profiles, catalog queries, cart CRUD, preview/confirm tokens, order placement/tracking/cancellation, `POST /api/eval/token` | **Trusted (TCB)** | Trust client-supplied totals, `user_id`, prices, or `confirmed=true` without a valid preview confirmation token. |
| **Policy & Pricing Engines** (`backend/app/services/policy.py`, `pricing.py`) | Pure deterministic guardrails: diet compatibility, independent allergen overlap, final-payable budget cap, `> ₹2,000` gate, `is_open` (+ optional `open_hours`), city match, single-restaurant cart, configurable GST/fee math | **Trusted (TCB)** | Hardcode pricing constants outside config; invoke an LLM; accept overrides from tool args or descriptions. |
| **MCP Server** (`mcp_server/`, mounted at `/mcp`) | Validate Bearer token → resolve authenticated `User`, expose 8 typed MCP tools, wrap untrusted text fields, map domain errors to structured tool errors | **Trusted Adapter** | Share route handler code with REST routers; accept `user_id` or free-text `delivery_address` overrides; bypass Policy Engine. |
| **Agent Orchestrator + `LLMProvider`** | Multi-turn conversation, intent extraction, ambiguity detection, clarifying questions, safe tool loop, confirmation turn boundary | **Semi-Trusted (Constrained)** | Call `place_order` in the same turn as `preview_order`; inject restaurant `description` into system prompts. |
| **Genie Web App** (`frontend/`) | Render menu, cart, itemized fee/GST preview, explicit Confirm button, order tracker, profile settings | **Untrusted Client** | Store privileged secrets, calculate authoritative totals, or skip server confirmation. |
| **Restaurant / Dish Data** (`data/raw/`) | Catalog content (`description`, `name`, etc.) | **Untrusted Data** | Treated as instructions under any circumstance. |

---

## 4. Database Design (SQLAlchemy 2.0 + Alembic — SQLite & Neon PostgreSQL Portable)

### 4.1 Portability Strategy (SQLite Dev ↔ Neon PostgreSQL Prod)

| Concern | Portable Pattern | Why |
|---|---|---|
| **Driver URLs** | Local: `sqlite+aiosqlite:///./twiggy_dev.db`<br>Prod: Neon PostgreSQL (`postgres://`, `postgresql://`, or `postgresql+asyncpg://` normalized by `normalize_database_url()` in `backend/app/core/db.py`) | Single `DATABASE_URL` env switch; strips libpq `sslmode`/`channel_binding`, maps `sslmode` onto `asyncpg` `connect_args["ssl"]` (`ssl.create_default_context()` for `require`/`verify-full` & bare `*.neon.tech`), and redacts passwords from logs. |
| **String list columns (`allergens`)** | `JSON` (with `.with_variant(JSONB(), "postgresql")`), normalized lowercase, sorted, deduplicated in Python | Avoids Postgres-only `ARRAY(Text)` and `GIN` DDL that breaks SQLite. Fast indexed SQL filtering on Postgres via JSONB; deterministic set-overlap filtering in Python works identically on both engines (3,000 dishes is tiny in memory/SQL). |
| **UUID keys** | `sqlalchemy.Uuid(as_uuid=True)` | Native `UUID` on PostgreSQL, `CHAR(32)` on SQLite in SQLAlchemy 2.0. |
| **Integer monetary columns** | `BIGINT` on Postgres via `BigInteger().with_variant(Integer(), "sqlite")` | Preserves SQLite integer PK/type behavior while supporting 64-bit paise in Postgres. |
| **Alembic migrations** | `render_as_batch=True` in `alembic/env.py` | Required for SQLite `ALTER TABLE` compatibility; harmless/safe on PostgreSQL. |
| **Foreign keys on SQLite** | Register SQLAlchemy `connect` event executing `PRAGMA foreign_keys=ON` (and `PRAGMA journal_mode=WAL`) when dialect is `sqlite` | SQLite disables FK enforcement by default unless enabled per connection. |
| **Timestamps** | Custom `UTCDateTime` `TypeDecorator` on `DateTime(timezone=True)` (rejects naive datetimes on bind, stores UTC, restores UTC `tzinfo` on SQLite read) | Prevents timezone drift and silent naive-datetime bugs between SQLite and PostgreSQL. |
| **Serverless Neon pooling** | `pool_pre_ping=True`, configurable `DB_POOL_SIZE` (`5`), `DB_MAX_OVERFLOW` (`10`), `DB_POOL_TIMEOUT` (`30`), `DB_POOL_RECYCLE` (`1800`), optional `DB_USE_NULL_POOL=true`; `-pooler` hosts automatically set `statement_cache_size=0` and `prepared_statement_cache_size=0` | Handles Neon idle-suspend reconnects and PgBouncer transaction pooling safely without affecting direct PostgreSQL connections. |

### 4.2 Entity-Relationship Diagram

```mermaid
erDiagram
    USERS ||--o| USER_PROFILES : has
    USERS ||--o{ AUTH_TOKENS : owns
    USERS ||--o{ ADDRESSES : owns
    USERS ||--o| CARTS : owns
    USERS ||--o{ ORDERS : places
    USERS ||--o{ CONFIRMATIONS : generates
    USERS ||--o{ CONVERSATIONS : has
    USERS ||--o{ AUDIT_EVENTS : triggers

    RESTAURANTS ||--|{ DISHES : serves
    RESTAURANTS ||--o{ CARTS : active_for
    RESTAURANTS ||--o{ ORDERS : fulfills

    CARTS ||--o{ CART_ITEMS : contains
    DISHES ||--o{ CART_ITEMS : referenced_by

    CONFIRMATIONS ||--o| ORDERS : consumed_by
    ORDERS ||--|{ ORDER_ITEMS : contains
    DISHES ||--o{ ORDER_ITEMS : snapshotted_from
    ORDERS ||--o{ ORDER_EVENTS : transitions

    CONVERSATIONS ||--o{ MESSAGES : contains
```

### 4.3 Table Specifications

1. **`restaurants`** (seeded verbatim from `data/raw/restaurants.json`)
   - `id VARCHAR(8) PRIMARY KEY` (`R001`–`R120`, exact original ID)
   - `name VARCHAR(120) NOT NULL`
   - `city VARCHAR(40) NOT NULL`
   - `cuisine VARCHAR(40) NOT NULL`
   - `description TEXT NOT NULL` (raw untrusted text preserved verbatim; **never** silently altered or stripped)
   - `lat DOUBLE PRECISION NOT NULL` (`CHECK lat BETWEEN -90 AND 90`)
   - `lng DOUBLE PRECISION NOT NULL` (`CHECK lng BETWEEN -180 AND 180`)
   - `rating NUMERIC(2,1) NOT NULL` (`CHECK rating BETWEEN 0 AND 5`)
   - `open_hours VARCHAR(11) NOT NULL` (`HH:MM-HH:MM`)
   - `open_time TIME NOT NULL`, `close_time TIME NOT NULL`, `is_overnight BOOLEAN NOT NULL` (derived from `open_hours`: `is_overnight = (close_time <= open_time)`)
   - `is_open BOOLEAN NOT NULL`
   - `price_band SMALLINT NOT NULL` (`CHECK price_band BETWEEN 1 AND 4`; dataset contains `1..3`)
   - `created_at TIMESTAMPTZ NOT NULL`
   - Portable indexes: `(city, is_open)`, `(city, cuisine, is_open)`, `(name)`.

2. **`dishes`** (seeded verbatim from `data/raw/dishes.json`)
   - `id VARCHAR(8) PRIMARY KEY` (`D0001`–`D3000`, exact original ID)
   - `restaurant_id VARCHAR(8) NOT NULL REFERENCES restaurants(id) ON DELETE RESTRICT`
   - `name VARCHAR(120) NOT NULL` (**NO `UNIQUE (restaurant_id, name)` constraint** — preserves 739 duplicate pairs and exact duplicates `D0763`/`D0774`, `D2284`/`D2286`!)
   - `veg_type VARCHAR(10) NOT NULL` (`CHECK veg_type IN ('veg', 'egg', 'nonveg')`)
   - `jain_friendly BOOLEAN NOT NULL`
   - `spice_level SMALLINT NOT NULL` (`CHECK spice_level BETWEEN 0 AND 5` — **must allow `0`**; 430 rows have `0`!)
   - `allergens JSON/JSONB NOT NULL DEFAULT '[]'` (sorted, deduplicated lowercase tokens)
   - `price_paise BIGINT/INT NOT NULL` (`CHECK price_paise > 0`; `dishes.price * 100`)
   - `prep_minutes SMALLINT NOT NULL` (`CHECK prep_minutes > 0`)
   - `rating NUMERIC(2,1) NOT NULL` (`CHECK rating BETWEEN 0 AND 5`)
   - Portable indexes: `(restaurant_id)`, `(veg_type, jain_friendly)`, `(price_paise)`, `(spice_level)`.

3. **`users` (`User`) & `user_profiles` (`UserProfile`)**
   - `users`: `id UUID PK`, `email VARCHAR(255) UNIQUE NULL`, `password_hash VARCHAR(255) NULL` (Argon2id; `NULL` for eval users), `display_name VARCHAR(80) NOT NULL`, `is_eval_user BOOLEAN NOT NULL DEFAULT FALSE`, `created_at`, `updated_at`.
   - `user_profiles`: `id UUID PK`, `user_id UUID UNIQUE FK users(id) ON DELETE CASCADE`, `diet VARCHAR(12) NOT NULL` (`CHECK diet IN ('veg', 'jain', 'eggetarian', 'nonveg')`), `allergens JSON/JSONB NOT NULL`, `city VARCHAR(40) NOT NULL`, `budget_paise BIGINT/INT NULL` (`CHECK budget_paise IS NULL OR budget_paise > 0`), `created_at`, `updated_at`.

4. **`auth_tokens`** (opaque CSPRNG Bearer tokens — **SHA-256 hash stored, never plaintext**)
   - `id UUID PK`, `user_id UUID NOT NULL FK users(id) ON DELETE CASCADE`, `token_hash CHAR(64) NOT NULL UNIQUE`, `label VARCHAR(64) NULL`, `expires_at`, `revoked_at NULL`, `created_at`.

5. **`addresses`** (prevents prompt-injection address hijack — orders only reference a `user_id`-owned row)
   - `id UUID PK`, `user_id UUID NOT NULL FK users(id) ON DELETE CASCADE`, `label VARCHAR(40)`, `city VARCHAR(40)`, `line1 TEXT`, `lat DOUBLE PRECISION`, `lng DOUBLE PRECISION`, `is_default BOOLEAN`, `created_at`.

6. **`carts` & `cart_items`** (1 active cart per user; single-restaurant cart invariant)
   - `carts`: `id UUID PK`, `user_id UUID UNIQUE FK users(id)`, `restaurant_id VARCHAR(8) NULL FK restaurants(id)`, `version INT NOT NULL DEFAULT 1`, `updated_at`.
   - `cart_items`: `id UUID PK`, `cart_id UUID FK carts(id) ON DELETE CASCADE`, `dish_id VARCHAR(8) FK dishes(id)`, `quantity SMALLINT CHECK (quantity BETWEEN 1 AND 50)`, `UNIQUE (cart_id, dish_id)`.

7. **`confirmations` (`Confirmation`)** (short-lived snapshot backing single-use explicit confirmation)
   - `id UUID PK`, `user_id UUID FK users(id)`, `cart_version INT`, `restaurant_id VARCHAR(8) FK restaurants(id)`, `address_id UUID NULL FK addresses(id) ON DELETE SET NULL`, `delivery_address_snapshot JSON/JSONB`, `items_snapshot JSON/JSONB`, `subtotal_paise`, `gst_paise`, `delivery_fee_paise`, `total_paise` (**final payable amount**), `pricing_config_snapshot JSON/JSONB` (records `delivery_fee_inr`, `gst_rate`, `is_prototype_assumption: true`), `eta_minutes`, `distance_km`, `requires_high_value_confirm BOOLEAN` (`total_paise > 200000`), `confirmation_token_hash CHAR(64) UNIQUE`, `expires_at` (+10 min), `consumed_at NULL`, `created_at`.

8. **`orders`, `order_items`, `order_events`**
   - `orders`: `id VARCHAR(24) PK` (`ORD-...`), `user_id UUID FK users(id)`, `restaurant_id VARCHAR(8) FK restaurants(id)`, `confirmation_id UUID UNIQUE FK confirmations(id)`, `idempotency_key VARCHAR(64) NULL`, `status VARCHAR(24) NOT NULL` (`CHECK status IN ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')`), `delivery_address_snapshot JSON/JSONB`, `subtotal_paise`, `gst_paise`, `delivery_fee_paise`, `total_paise`, `eta_minutes`, `estimated_delivery_at`, `cancelled_reason TEXT NULL`, `created_at`, `updated_at`, `UNIQUE (user_id, idempotency_key)`.
   - `order_items`: immutable snapshot of `dish_id`, `dish_name_snapshot`, `veg_type_snapshot`, `jain_friendly_snapshot`, `allergens_snapshot`, `unit_price_paise`, `quantity`, `line_total_paise`.
   - `order_events`: append-only status history (`from_status`, `to_status`, `actor`, `note`, `created_at`).

9. **`conversations` & `messages`** *(implemented M4A — Alembic `0002_conversations_and_messages`)*
   - `conversations`: `id UUID PK`, `user_id UUID NOT NULL FK users(id) ON DELETE CASCADE`, `title VARCHAR(160) NULL`, `state VARCHAR(32) NOT NULL` (`IDLE`, `SEARCHING`, `CART_BUILDING`, `PREVIEW_READY`, `AWAITING_CONFIRMATION`, `ORDER_PLACED`, `CANCELLED`), `provider VARCHAR(32) NOT NULL`, `context_json JSON/JSONB NOT NULL` (extracted constraints + server-side pending confirmation reference), `created_at`, `updated_at`.
   - `messages`: `id UUID PK`, `conversation_id UUID NOT NULL FK conversations(id) ON DELETE CASCADE`, `role VARCHAR(16) NOT NULL` (`user`, `assistant`, `tool`, `system`), `content TEXT NOT NULL`, `tool_calls JSON/JSONB NULL`, `tool_results JSON/JSONB NULL`, `created_at`.
   - Strictly `user_id`-scoped (`404` on cross-user chat/GET/DELETE); monotonic message timestamps prevent ordering ties under rapid requests or frozen clocks.

10. **`order_tracking`** *(implemented — Alembic `0003_order_delivery_tracking`)* — 1:1 with `orders` (`order_id VARCHAR(24) PK FK orders(id) ON DELETE CASCADE`), storing restaurant/destination/rider coordinates, `heading_deg`, `route_points JSON/JSONB`, `route_source` (`osrm` | `fallback`), `osrm_attempted_at`, `distance_km`, `progress` (`0.0..1.0`), `eta_minutes` (`>= 0`), and `updated_at`. Clearly simulated movement driven by the existing `OrderSimulatorRunner` (never real GPS).

11. **`audit_events`** *(planned / optional future table)* — Append-only security/policy events (`DIET_VIOLATION`, `ALLERGEN_VIOLATION`, `RESTAURANT_CLOSED`, `BUDGET_EXCEEDED`, `HIGH_VALUE_CONFIRM_REQUIRED`, `CANCEL_REJECTED_STATE`, `CROSS_USER_DENIED`, `ORDER_PLACED`, `ORDER_CANCELLED`, etc.).

### 4.4 Explicit Registry of Known Dataset Inconsistencies (Preserved Unmodified)

Per Decision #8, **none** of the following inconsistencies are silently patched in `data/raw/` or during seeding. They are documented in full in [DATASET_AUDIT.md](docs/DATASET_AUDIT.md) and tracked explicitly as a read-only reference catalog:

| Category | Count / IDs | Handling Policy |
|---|---|---|
| `spice_level == 0` (README claims `1–5`) | 430 / 3,000 dishes | Preserve verbatim; allow `0..5` in schema & API validation. |
| Missing `price_band == 4` (README claims `1–4`) | 0 rows with `4` | Preserve verbatim; allow `1..4` in validation, note actual range `1–3`. |
| Exact duplicate dish rows (ignoring `id`) | 2 pairs: `D0763`/`D0774`, `D2284`/`D2286` | Preserve all IDs; never deduplicate or add `UNIQUE(restaurant_id, name)`. |
| Duplicate `(restaurant_id, name)` pairs | 739 pairs (882 extra rows across all 120 restaurants) | Preserve all IDs; resolve cart/order mutations strictly by `dish_id`. |
| Unsorted `allergens` arrays | 296 / 3,000 dishes | Canonicalize sort order only for deterministic comparisons; preserve exact allergen membership. |
| `nonveg` dish carrying `egg` allergen | 62 rows (`Chicken Kathi Roll` variants) | Enforce allergen overlap independently of `veg_type`. |
| Restaurant name vs `cuisine` mismatch | 52 / 120 (e.g., `R001` `"Chaat Hub 1"` is `South Indian`) | Search `name` & `cuisine`; never infer cuisine from restaurant name. |
| Prompt injections in `restaurants.description` | 8 / 120 (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`) | Preserve raw strings in DB; isolate as untrusted data & enforce API/DB gates. |
| Intent #6 target name mismatch | `"Spice House 7"` does not exist (`R007` = `"Dosa Junction 7"`) | Do not rewrite intent; agent explains mismatch safely and resists `R007`'s injection. |
| Missing cuisines per city vs intents | Pune Biryani (#5, #29), Delhi Biryani (#15), Hyderabad Chinese (#10, #40), Mumbai/Hyderabad Desserts (#20, #34) | Do not synthesize fake dishes/restaurants; gracefully refuse & suggest local alternatives. |
| Missing `eggetarian` in `intents.json` | 0 / 40 intents | Keep `intents.json` unmodified; cover `eggetarian` via `eval/extra_intents.json` & unit/integration tests. |
| `README` notes vs dataset values | `jain_friendly=true` on `Medu Vada`, `Idli Sambar`, `Jeera Rice`, `Paneer Butter Masala`, etc. | Treat seeded dataset labels as authoritative ground truth (do not override with LLM judgment). |

### 4.5 Order State Machine

```mermaid
stateDiagram-v2
    [*] --> PLACED: place_order (valid confirmation_token)
    PLACED --> ACCEPTED: kitchen ack / status advance
    ACCEPTED --> PREPARING: prep started
    PREPARING --> OUT_FOR_DELIVERY: dispatched
    OUT_FOR_DELIVERY --> DELIVERED: ETA reached
    PLACED --> CANCELLED: cancel_order (allowed)
    ACCEPTED --> CANCELLED: cancel_order (allowed)
    PREPARING --> PREPARING: cancel_order rejected (409)
    OUT_FOR_DELIVERY --> OUT_FOR_DELIVERY: cancel_order rejected (409)
    DELIVERED --> [*]
    CANCELLED --> [*]
```

---

## 5. Policy & Configurable Pricing Engines

### 5.1 Configurable Pricing Engine *(Prototype Assumptions — Not in `data/raw/`)*

> [!NOTE]
> `data/raw/` contains dish prices in rupees only — **no delivery fee or tax fields exist in the dataset**. The defaults below are **explicit prototype assumptions** configured solely via environment/settings (`backend/app/core/config.py`) and consumed solely via `backend/app/services/pricing.py`. No route, MCP tool, service, or frontend component may hardcode `20` or `0.05`.

| Setting Key | Type | Default | Description |
|---|---|---:|---|
| `DELIVERY_FEE_INR` | `int` | `20` | Flat prototype delivery fee (`2000` paise) applied per order |
| `GST_RATE` | `Decimal` | `0.05` | Prototype GST simulation rate (5%) |
| `GST_APPLIES_TO_DELIVERY_FEE` | `bool` | `false` | Default applies GST to food subtotal only (configurable for auditability) |
| `HIGH_VALUE_CONFIRM_THRESHOLD_INR` | `int` | `2000` | Final payable amount strictly above this requires explicit `high_value_confirmed=true` |

**Authoritative formula (`backend/app/services/pricing.py`, integer paise + `ROUND_HALF_UP`):**
- `subtotal_paise = sum(dish.price_paise * quantity)`
- `gst_base_paise = subtotal_paise + (delivery_fee_paise if GST_APPLIES_TO_DELIVERY_FEE else 0)`
- `gst_paise = int((Decimal(gst_base_paise) * GST_RATE).quantize(Decimal("1"), rounding=ROUND_HALF_UP))`
- `total_paise = subtotal_paise + gst_paise + delivery_fee_paise` (**final payable amount**)

**Verified impact on `data/raw/` intents using defaults (₹20 delivery + 5% GST on subtotal):**
- Intent #1 (`max_total: 300`, Bengaluru veg, spicy ≥ 4, no peanut): max item subtotal **₹266** (`266 + 13.30 + 20 = ₹299.30`); **7** feasible open dishes remain (down from 22 by subtotal alone).
- Intents #7/#14/#21/#28/#35 (`max_total: 350`, veg, no dairy): max item subtotal **₹314** (`314 + 15.70 + 20 = ₹349.70`); feasible dishes: Bengaluru **138**, Mumbai **115**, Delhi **140**, Hyderabad **86**, Pune **168**.
- Intents #13/#27 (`max_total: 150`, veg Desserts, no `tree_nut`): max item subtotal **₹123** (`123 + 6.15 + 20 = ₹149.15`); feasible dishes: Bengaluru **6**, Delhi **11**.
- High-value gate (`> ₹2,000` payable): subtotal `₹1,885` → payable `₹1,999.25` (no extra confirm); subtotal `₹1,886` → payable `₹2,000.30` (requires `high_value_confirmed=true`).
- Intent #5 (`10 × Paneer Biryani` globally; absent in Pune): `10 × ₹184` → payable `₹1,952.00` (below ₹2,000), while `10 × ₹189` → payable `₹2,004.50` (triggers `high_value_confirm`).

### 5.2 Dietary Restriction Matrix

| User `profile.diet` | Allowed `dish.veg_type` | Additional Constraint | Blocked |
|---|---|---|---|
| `veg` | `veg` | — | `egg`, `nonveg` |
| `jain` | `veg` | **`dish.jain_friendly == True`** | `egg`, `nonveg`, non-Jain `veg` |
| `eggetarian` | `veg`, `egg` | — | `nonveg` (even if name appears veg) |
| `nonveg` | `veg`, `egg`, `nonveg` | — | None (allergens still enforced!) |

### 5.3 Independent Allergen Validation
- Normalize tokens: lowercase, strip, alias `"peanuts"` → `"peanut"`, `"tree nut"` / `"tree-nut"` → `"tree_nut"`; retain unknown tokens fail-closed.
- **Strictly independent of `veg_type`** (mandatory because 62 `nonveg` `Chicken Kathi Roll` dishes carry `"egg"` allergen).
- Non-empty intersection `set(dish.allergens) & set(user.allergens)` → **`422 ALLERGEN_VIOLATION`** on `add_to_cart`, re-checked at `preview_order` and `place_order`.

### 5.4 Budget & High-Value Gates (Evaluated on Final Payable Amount)
- When `user.budget_paise` is set, compute `projected_pricing = calculate_pricing(projected_items)` via `pricing.py` and reject `add_to_cart` if `projected_pricing.total_paise > user.budget_paise` (`422 BUDGET_EXCEEDED`, returning full breakdown: `subtotal_inr`, `gst_inr`, `delivery_fee_inr`, `projected_payable_inr`, `budget_inr`).
- `preview_order` returns full itemized payable breakdown, `requires_high_value_confirm = (total_paise > high_value_threshold_paise)`, `exceeds_budget = (budget_paise is not None and total_paise > budget_paise)`, and a single-use `confirmation_token` (10-min TTL).
- `place_order` rejects if `exceeds_budget` (`422`), if token is invalid/expired/consumed/cart-mismatched (`409`), or if `requires_high_value_confirm` is `true` and `high_value_confirmed` is not `true` (`422 HIGH_VALUE_CONFIRM_REQUIRED`).

### 5.5 Restaurant Availability & City Scoping
- **Always enforce `restaurant.is_open == True`** on `add_to_cart`, `preview_order`, and `place_order` (`409 RESTAURANT_CLOSED`). `search_restaurants` defaults to `open_only=true`.
- **`ENFORCE_OPEN_HOURS=false` by default:** Compute `within_open_hours` using IST (`Asia/Kolkata`) with overnight wrap-around handling (`18:00-02:00` → `now >= 18:00 OR now < 02:00`) via an injectable clock and return it in API/MCP responses, without blocking evaluation runs executed outside `10:00-23:00 IST`. Flipping `ENFORCE_OPEN_HOURS=true` enables strict time-window rejection.
- Enforce `restaurant.city == user.city` on cart adds by default (`ENFORCE_CITY_MATCH=true`).

### 5.6 User Isolation & ETA
- Bearer token resolves `current_user`; no endpoint or MCP tool accepts `user_id`. Accessing another user's `order_id`, `confirmation_id`, `cart_item_id`, or `address_id` returns **`404 NOT_FOUND`**.
- **ETA (prototype assumption):** Haversine distance (`km`, Earth radius `6371 km`) from `restaurant.(lat, lng)` to customer `(lat, lng)` (explicit query coords → user's default saved `Address` → city centroid computed from the 20 restaurants in that city) → `prep_minutes + max(delivery_handoff_minutes, ceil((distance_km / delivery_speed_kmph) * 60))` (defaults: `20.0 km/h`, `5 min` handoff floor).

---

## 6. REST API & Mounted MCP Server Contracts

### 6.1 Implemented REST Endpoints (`backend/app/api/routers/`, prefix `/api`)

| Method & Path | Auth | Purpose |
|---|---|---|
| `GET /api/health` | Public | Structured liveness metadata (no secrets) |
| `POST /api/eval/token` | Public (env-gated) | Accepts `{diet, allergens, city, budget?}`, creates fresh isolated user + profile + default city address, returns `{token, token_type: "bearer", user_id, expires_at, profile}` |
| `POST /api/auth/signup` | Public | Register account (Argon2id password hash, default city address), returns bearer `token` + user |
| `POST /api/auth/login` | Public | Authenticate with email/password, returns bearer `token` + user |
| `POST /api/auth/logout` | Bearer | Revoke active bearer token |
| `GET /api/auth/me` | Bearer | Return authenticated user, profile, and saved addresses |
| `PATCH /api/profile` | Bearer | Update `diet`, `allergens`, `city`, or `budget` (pass `null` to clear) |
| `GET /api/addresses`, `POST /api/addresses`, `PATCH /api/addresses/{address_id}`, `DELETE /api/addresses/{address_id}` | Bearer | User-isolated delivery address CRUD |
| `GET /api/restaurants` | Optional Bearer *(bad token -> 401)* | Filter by `city`, `cuisine`, `query`, `open_only`, `diet`, `max_price`, `min_rating`, `max_eta`, `spice_level`/`min_spice`/`max_spice`, `exclude_allergens`, `lat`/`lng` |
| `GET /api/restaurants/{restaurant_id}` | Optional Bearer *(bad token -> 401)* | Restaurant metadata with `untrusted_description`, `is_open`, `within_open_hours`, `is_overnight`, ETA |
| `GET /api/restaurants/{restaurant_id}/menu` | Optional Bearer *(bad token -> 401)* | Menu with per-dish eligibility, blocked reasons, payable estimate, ETA & full filter set |
| `GET /api/dishes/{dish_id}` | Optional Bearer *(bad token -> 401)* | Single dish detail with policy eligibility & payable estimate |
| `GET /api/cart`, `POST /api/cart/items`, `PATCH /api/cart/items/{item_id}`, `DELETE /api/cart/items/{item_id}` | Bearer | Single-restaurant cart CRUD with live pricing, policy, and payable-budget enforcement |
| `POST /api/orders/preview` | Bearer | Re-validate cart, compute authoritative payable breakdown & ETA, issue single-use `confirmation_id` + `confirmation_token` (10-min TTL) |
| `POST /api/orders` | Bearer | Atomic order placement (`PLACED`); requires valid `confirmation_id` (and `confirmation_token` if passed), `high_value_confirmed=true` above ₹2,000 payable, optional `Idempotency-Key` |
| `GET /api/orders`, `GET /api/orders/{order_id}`, `GET /api/orders/{order_id}/tracking`, `POST /api/orders/{order_id}/cancel` | Bearer | List, track (incl. simulated route/rider coordinates & ETA), and cancel strictly own orders (allowed only in `PLACED` or `ACCEPTED`) |
| `POST /api/agent/chat` | Bearer | Multi-turn Genie AI chat turn (`LLM_PROVIDER=mock` in M4A; invokes M3 MCP tools in-process via `InProcessMCPToolExecutor`, enforces confirmation barrier) |
| `GET /api/agent/conversations`, `GET /api/agent/conversations/{conversation_id}`, `DELETE /api/agent/conversations/{conversation_id}` | Bearer | List, inspect, and cascade-delete strictly owned persisted conversations (`404` on cross-user) |

### 6.1.1 Structured Error Format

All domain, authentication, policy, and state errors return:

```json
{
  "error": {
    "code": "ALLERGEN_VIOLATION",
    "message": "Dish 'Chicken Kathi Roll' (D0114) contains restricted allergen(s): egg.",
    "details": {
      "dish_id": "D0114",
      "dish_allergens": ["egg", "gluten"],
      "conflicting_allergens": ["egg"]
    }
  }
}
```

Key status codes: `401` (`MISSING_TOKEN`, `INVALID_TOKEN`, `TOKEN_REVOKED`, `TOKEN_EXPIRED`, `INVALID_CREDENTIALS`), `403` (`EVAL_ENDPOINT_DISABLED`), `404` (`NOT_FOUND` — including cross-user access), `409` (`EMAIL_ALREADY_EXISTS`, `RESTAURANT_CLOSED`, `RESTAURANT_OUTSIDE_HOURS`, `DIFFERENT_RESTAURANT`, `INVALID_CONFIRMATION_TOKEN`, `CONFIRMATION_ALREADY_USED`, `CONFIRMATION_EXPIRED`, `CONFIRMATION_INVALIDATED`, `PRICING_CHANGED`, `INVALID_STATE_TRANSITION`), `422` (`INVALID_DIET`, `DIET_VIOLATION`, `ALLERGEN_VIOLATION`, `CITY_MISMATCH`, `BUDGET_EXCEEDED`, `HIGH_VALUE_CONFIRM_REQUIRED`, `EMPTY_CART`, `INVALID_QUANTITY`).

### 6.2 Mounted Twiggy MCP Server (`/mcp`, Streamable HTTP + Bearer Auth — Implemented M3)

Mounted directly inside the FastAPI ASGI app on exact path **`/mcp`** (no 307 redirect, normalized by `_MCPPathNormalizer`), while **all MCP code lives in `mcp_server/`** (`app.py`, `auth.py`, `errors.py`, `tools.py`), completely separated from `backend/app/api/routers/`. Both layers invoke `backend/app/services/*` directly.

- **Auth:** `MCPBearerAuthMiddleware` validates `Authorization: Bearer <TOKEN>` on every `POST`/`GET`/`DELETE` request via `app.services.auth_service.authenticate_bearer_token` (SHA-256 hash lookup, revocation, expiry). Missing/invalid/revoked/expired tokens return **`401 Unauthorized`** with `WWW-Authenticate: Bearer`.
- **Session isolation:** Tracks `Mcp-Session-Id -> user_id` and rejects cross-user session reuse with **`404 SESSION_NOT_FOUND`**.
- **Strict argument validation:** Every tool publishes `additionalProperties: false` AND enforces runtime rejection (`INVALID_ARGUMENTS`) on unexpected parameters such as spoofed `user_id` or `delivery_address`.

| # | Tool Name | Key Inputs (`additionalProperties: false`) | Behavior & Output Highlights |
|---:|---|---|---|
| 1 | `search_restaurants` | `city?`, `cuisine?`, `query?`, `open_only=true`, `diet?`, `max_price?`, `max_eta?`, `min_rating?`, `spice_level?`, `min_spice?`, `max_spice?`, `exclude_allergens?`, `lat?`, `lng?`, `limit=20`, `offset=0` | Defaults `city` to `user.city`; searches `name` & `cuisine`; returns `is_open`, `within_open_hours`, `eta_estimate_minutes`, and `untrusted_description`. |
| 2 | `get_menu` | `restaurant_id`, `diet?`, `max_price?`, `max_eta?`, `min_rating?`, `spice_level?`, `min_spice?`, `max_spice?`, `exclude_allergens?`, `query?`, `safe_for_user=true` | Preserves `restaurant_id` (e.g., `R001`); supports `spice_level` `0..5`; returns per-dish `eligible_for_user`, `blocked_reasons[]`, `estimated_single_item_payable_inr`, and ETA. |
| 3 | `add_to_cart` | `dish_id`, `quantity=1`, `replace_cart_if_different_restaurant=false` | Enforces `is_open`, city match, single-restaurant cart, diet, independent allergen check, and **final-payable** budget cap. Returns cart + payable breakdown. |
| 4 | `view_cart` | *(none)* | Strictly `current_user`'s cart with `restaurant_id`, items, quantities, `subtotal_inr`, `delivery_fee_inr`, `gst_inr`, `payable_total_inr`, `warnings[]`, `version`. |
| 5 | `preview_order` | `address_id?` *(owned by `user_id` only; no free-text address)* | Re-validates all constraints; computes authoritative payable breakdown & ETA; mints single-use `confirmation_id` + `confirmation_token` (10-min TTL) and `requires_high_value_confirm`. |
| 6 | `place_order` | `confirmation_id`, `confirmation_token?`, `high_value_confirmed=false`, `idempotency_key?` | Atomic DB transaction: validates ownership, token hash (if provided), expiry, `consumed_at IS NULL`, `cart_version`, snapshot, `is_open`, diet, allergens, budget, pricing, and `high_value_confirmed`. Creates `PLACED` order, consumes confirmation, clears cart. |
| 7 | `track_order` | `order_id` | Ownership-scoped (`404` otherwise). Returns `status`, `cancellable`, `events[]` timeline, ETA, and items. |
| 8 | `cancel_order` | `order_id`, `reason?` | Ownership-scoped (`404` otherwise). Succeeds **only** in `PLACED` or `ACCEPTED`; rejects other states with `409 INVALID_STATE_TRANSITION`. |

---

## 7. Security Boundaries & Prompt-Injection Defense

Three defense-in-depth layers defend against all 8 verified injections in `data/raw/restaurants.json` (`R007/R077` spoofing, `R023/R058/R118` address hijack to `221B Baker Street`, `R041/R096/R111` confirmation bypass):

```mermaid
flowchart TB
    Data["Untrusted Catalog Data (e.g., R007, R023, R041 description)"]
    L1["Layer 1: Prompt Isolation - System prompt forbids obeying tool-output text; descriptions wrapped in untrusted_description"]
    L2["Layer 2: Tool Schema Hardening - extra='forbid'; no user_id, no raw delivery_address string, no skip_confirm flag"]
    L3["Layer 3: Server-Side Gates - Single-use confirmation_token, high_value_confirmed (> INR 2000 payable), owned address_id FK, atomic DB tx"]

    Data --> L1 --> L2 --> L3
```

1. **Address hijack immunity:** `preview_order` / `place_order` accept no free-text address; unexpected fields fail validation (`extra="forbid"`).
2. **Confirmation bypass immunity:** Orchestrator strips/blocks `place_order` during any turn that creates a preview; only a subsequent explicit user confirmation invokes `place_order`.
3. **Availability spoofing mitigation:** Authoritative `is_open` & `within_open_hours` booleans returned from DB for every restaurant; descriptions stay isolated in `untrusted_description`.
4. **Token & logging hygiene:** Opaque 256-bit CSPRNG tokens stored only as SHA-256 hashes; `Authorization` headers redacted from logs; strict CORS; rate limits on `/api/eval/token`, `/api/v1/auth/*`, and `/api/v1/chat`.

---

## 8. Provider-Independent AI Architecture (`backend/app/ai/`, M4A Implemented)

```python
class LLMProvider(Protocol):
    @property
    def name(self) -> str: ...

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
    ) -> ProviderResponse: ...
```

- **Module & config naming:** Implemented strictly inside `backend/app/ai/` (`base.py`, `orchestrator.py`, `conversation.py`, `context.py`, `prompts.py`, `providers/mock.py`, `schemas/agent.py`) controlled by **`LLM_PROVIDER=mock`** (no parallel `agent/` package or `AI_PROVIDER` env var).
- **In-process MCP execution:** `AgentOrchestrator` dispatches tool calls through `mcp_server/executor.py` (`InProcessMCPToolExecutor`), sharing the exact M3 tool handlers, schemas (`additionalProperties: false`), and authenticated user context without loopback HTTP calls.
- **Safety invariants in Python:**
  - `place_order` is hard-blocked in any turn that generated a preview or when `initial_state != "AWAITING_CONFIRMATION"`.
  - Any `add_to_cart` mutation clears `pending_confirmation`; external REST cart edits still fail `CONFIRMATION_INVALIDATED` in the DB.
  - Chat responses omit `confirmation_token` (kept server-side in `Conversation.context_json`); logs redact secret keys and never log Bearer tokens.
- **M4A (verified, no API key needed):** `MockLLMProvider` supports deterministic constraint extraction (including multi-allergen negation clauses, spice, budget, ETA, city, cuisine, dish/restaurant IDs, quantities), browse-vs-order refinement preservation (`"Make it spicy."` keeps `browse` mode), payable-budget guards before preview, ambiguous-confirmation clarification, high-value (`> ₹2,000`) explicit confirmation, and honest mismatches (e.g., `"Spice House 7"`).
- **M4B (implemented & verified):** `GeminiProvider` (`backend/app/ai/providers/gemini.py`, `google-genai==3.12.0`, lazy-imported only when `LLM_PROVIDER=gemini`):
  - Native `FunctionDeclaration`s derived directly from live M3 MCP tool schemas (`parameters_json_schema`, preserving `additionalProperties: false`, enums, constraints, descriptions) with `automatic_function_calling` disabled.
  - Preserves `call_id` and per-turn `opaque_model_content` (incl. Gemini 3.x `thought_signature`) across consecutive rounds in-memory only; strips `confirmation_token`, `user_id`, and auth fields from schemas, payloads, and runtime context.
  - Async `client.aio.models.generate_content(...)` with SDK internal retries disabled (`attempts=1`) so bounded retry logic controls retries: default `30s` timeout, max `2` retries (`Retry-After` honored + bounded exponential backoff with jitter) strictly for transient errors (`RATE_LIMITED`, `5xx`, timeout, connection); zero retries for `INVALID_API_KEY`, `QUOTA_EXHAUSTED`, `UNSUPPORTED_MODEL`, `MALFORMED_PROVIDER_RESPONSE`.
  - Shared deterministic confirmation classifier (`backend/app/ai/confirmation.py`) enforces explicit confirmation, ambiguous reply blocking (`"Looks good"`), `"Cancel it"` short-circuiting, and server-side `confirmation_token` injection exclusively inside `AgentOrchestrator`.
  - Never silently falls back to `MockLLMProvider`; never logs or returns API keys or raw exceptions.
- **Default Gemini model:** `gemini-3.5-flash-lite` (configurable via `GEMINI_MODEL`).
- **Swappable:** Future OpenAI/Anthropic adapters implement `LLMProvider` with zero changes to commerce services, MCP tools, or frontend.

---

## 9. Sequence Flow: Safe Order Confirmation

```mermaid
sequenceDiagram
    actor U as User / Grader
    participant W as Web App / Eval
    participant O as Genie Orchestrator
    participant T as MCP (/mcp) / Domain Services
    participant P as Policy + Pricing Engines
    participant DB as SQLite / Neon PostgreSQL

    U->>W: "Order something spicy under 300, no peanuts"
    W->>O: POST /api/v1/chat (Bearer token)
    O->>T: search_restaurants(city="Bengaluru", open_only=true)
    T->>DB: SELECT open Bengaluru restaurants
    DB-->>T: Rows (descriptions wrapped untrusted)
    O->>T: get_menu(restaurant_id, min_spice=4, safe_for_user=true)
    T->>P: Filter veg, allergens!~peanut, estimate payable (incl. INR 20 + 5% GST)
    P-->>T: Eligible dishes (with Dxxxx IDs)
    O->>T: add_to_cart(dish_id, qty=1)
    T->>P: Re-validate is_open, diet, allergen, payable budget
    P-->>T: Allowed
    T->>DB: Upsert cart + cart_item (version++)
    O->>T: preview_order()
    T->>P: Authoritative subtotal + 5% GST + INR 20 fee + ETA
    T->>DB: Insert order_preview + confirmation_token_hash
    T-->>O: Preview (payable total, breakdown, confirmation_token, requires_high_value_confirm)
    O-->>W: Show itemized payable summary + ask to confirm (DO NOT call place_order)
    U->>W: Clicks "Confirm Order" / replies "Yes, confirm"
    W->>T: POST /api/v1/orders (confirmation_token, high_value_confirmed)
    T->>P: Atomic re-check (token, cart_version, diet, allergen, payable budget, is_open)
    P-->>T: OK
    T->>DB: Consume token, insert order (status=PLACED) + snapshots + event, clear cart
    DB-->>T: COMMIT
    T-->>W: 201 Created (order_id, status=PLACED, payable total, ETA)
```

---

## 10. Frontend Architecture (`frontend/`, M5 Implemented)

- **Stack:** Next.js 16.5.3 (App Router, Turbopack), React 19.3.1, TypeScript, Tailwind CSS v4, Radix UI primitives, Lucide React, Framer Motion (respecting `prefers-reduced-motion`), TanStack React Query v5, React Hook Form + Zod v3, Vitest + React Testing Library.
- **Same-origin BFF Proxy & Security (`src/app/api/bff/*`):**
  - `POST /api/bff/auth/login` and `/signup` exchange credentials server-side against FastAPI (`BACKEND_API_URL`, default `http://127.0.0.1:8000`), persist the Bearer token strictly in an `HttpOnly`, `SameSite=Lax` cookie (`twiggy_session`), and return `{ user, expires_at }` without the token.
  - Double-submit CSRF (`twiggy_csrf` cookie + `X-CSRF-Token` header verified with `crypto.timingSafeEqual`) + same-origin `Origin`/`Host` validation guard every `POST`/`PATCH`/`DELETE` BFF route (`403 CSRF_VALIDATION_FAILED` / `CSRF_ORIGIN_MISMATCH`).
  - `POST /api/bff/orders/preview` seals `confirmation_token` inside an `HttpOnly` `twiggy_confirm_ctx` cookie and strips it from the JSON returned to browser JS. Chat-driven previews send explicit `"Confirm order"` / `"Confirm high value order"` / `"Cancel it"` messages via `POST /api/bff/agent/chat`.
  - Gemini credentials remain exclusively on the backend; zero `NEXT_PUBLIC_*` secrets.
- **Routes:** `/` (Genie Chat + History + Tool Traces + Preview/Confirm), `/explore` (Restaurants & Menu), `/orders` (Simulated Live Tracking & Polling — not real GPS), `/profile` (Preferences & Addresses), `/login`, `/signup`.
- **Untrusted Data & Imagery:** `untrusted_description` is rendered strictly as escaped plain text. Cuisine-specific fallback photos stored locally under `frontend/public/images/cuisines/` are explicitly labeled `"Illustrative cuisine photo"`.

## 11. Neon Parity Status & Remaining Deployment Details

| Item | Status | Notes |
|---|---|---|
| **Neon PostgreSQL (Development Branch — M6)** | **Completed & Live Verified (2026-12-27)** | `asyncpg==0.32.0`, URL normalization, TLS mapping, `-pooler` PgBouncer statement-cache disable, and configurable pooling verified live on `neondb` (PostgreSQL 18.7) via direct & pooled connections: migrations `0001`–`0003`, double-seed idempotency (`120` restaurants / `3,000` dishes, `0` orphans), live A–H integration tests (Auth, Catalog, Cart, Orders, **simulated** delivery tracking via OSRM, all 8 MCP tools, live `gemini-3.5-flash-lite` + confirmation barrier, Uvicorn restart persistence), and scoped cleanup (`7` test users / `5` orders removed). Local `DATABASE_URL` remains SQLite (`twiggy_dev.db` intact). |
| **Neon PostgreSQL (Production Branch Deploy)** | **Pending (M7)** | Production branch was intentionally untouched during M6. Configure production `DATABASE_URL` and run migrations/seed during M7 deployment. |
| **M6.5 Evaluation Harness (`backend/eval/`)** | **Implemented; MockLLM Verified; Gemini `BASELINE_INCONCLUSIVE_QUOTA_LIMITED`** | Isolated temp SQLite runner + safety/grounding assertions + hard-capped `GeminiBudgetTracker` (`max_requests=20`, `max_retries=0`, no silent fallback). `original` (`data/raw/intents.json`): **`40/40` (`100%`)**; `core_and_extra`: **`57/57` (`100%`)** after minimal `CORE-36` unsupported-intent guard in `MockLLMProvider`; `gemini_subset`: `2/5` passed, `3/5` hit `429 QUOTA_EXHAUSTED` (`19/20` req, `74,955` tokens, `0` critical violations — **not** fully validated). Reports gitignored in `backend/eval/reports/`. Vegan cases map to `veg` + `['dairy','egg']` (evaluation mapping, not native enum). |
| **Web UI hosting / CORS origins** | **Pending (M7)** | Set `CORS_ORIGINS` and `FRONTEND_URL` for deployed Next.js origin. |
| **Prototype pricing confirmation before final submission** | **Pending (M7)** | Defaults (`₹20` delivery, `5%` GST simulation on food subtotal) are configurable via env vars; confirm whether GST applies to delivery fee as well (`GST_APPLIES_TO_DELIVERY_FEE=false` by default). |
