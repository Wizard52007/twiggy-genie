# Twiggy Genie — Implementation Plan

**Created:** 2026-12-24 (IST)  
**Updated:** 2026-12-27 (IST) — M6.5 evaluation harness, `CORE-36` MockLLM fix, and Gemini quota-limited baseline recorded  
**Deadline:** **December 27, 2026, 11:59 PM IST**  
**References:** [DATASET_AUDIT.md](DATASET_AUDIT.md) · [ARCHITECTURE.md](../ARCHITECTURE.md)

> [!NOTE]
> Milestones **M0–M5**, **Simulated Live Delivery Tracking** (`0003_order_delivery_tracking`, not real GPS), **M6 Neon PostgreSQL Integration (Development Branch)**, and **M6.5 Evaluation Harness (MockLLM + Original Intents)** are implemented and verified (see [PROJECT_STATUS.md](../PROJECT_STATUS.md)). Latest regression counts: **`102` backend tests passed**, **`17` frontend tests passed**, Ruff/TypeScript/ESLint/`next build` passed, local SQLite intact, Neon dev branch cleaned back to `120`/`3,000`. The live Gemini eval baseline is **`BASELINE_INCONCLUSIVE_QUOTA_LIMITED`** (not fully validated). **Neon production branch deployment** and **M7** remain pending.

---

## 1. Locked Decisions Driving This Plan

- **Database:** Local **SQLite** (`sqlite+aiosqlite:///./twiggy_dev.db`) for immediate unblocked dev; strictly PostgreSQL-compatible SQLAlchemy 2.0 + Alembic (`render_as_batch=True`, `JSON`/`JSONB` variant, portable `Uuid`); **Neon PostgreSQL** (`postgresql+asyncpg://...?ssl=require`) for production deployment.
- **Gemini:** M0–M3 do **not** require `GEMINI_API_KEY`. Build `MockLLMProvider` first; integrate `GeminiProvider` in M4.
- **Git:** Repository initialized in project root (`c:\Users\Sanket\twiggy-genie`). Never overwrite or remove `data/raw/`.
- **MCP:** Streamable HTTP server mounted **inside** FastAPI ASGI app at **`/mcp`**, with MCP tool modules logically separated in `mcp_server/` (calling shared `backend/app/services/*`).
- **Availability:** Always block ordering from `is_open=false`. Default **`ENFORCE_OPEN_HOURS=false`** initially (compute and expose `within_open_hours` for visibility & optional enforcement).
- **Cancellation:** Allowed **only** while order status is **`PLACED`** or **`ACCEPTED`**. Rejected (`409`) in `PREPARING`, `OUT_FOR_DELIVERY`, `DELIVERED`, or `CANCELLED`.
- **Pricing (Prototype Assumptions):** Configurable constants only (never hardcoded): `DELIVERY_FEE_INR=20`, `GST_RATE=0.05` (5% simulation rate), `GST_APPLIES_TO_DELIVERY_FEE=false`, `HIGH_VALUE_CONFIRM_THRESHOLD_INR=2000`. All budget restrictions and the `> ₹2,000` gate evaluate against the **final payable amount**.
- **Dataset:** Preserve exact IDs (`R001`–`R120`, `D0001`–`D3000`); **no** `UNIQUE(restaurant_id, name)`; independent allergen validation; no silent edits to inconsistent intents/restaurants; maintain explicit inconsistency registry ([ARCHITECTURE.md §4.4](../ARCHITECTURE.md#44-explicit-registry-of-known-dataset-inconsistencies-preserved-unmodified)).

---

## 2. Timeline & Phase Schedule (IST)

| Phase | Target Window (IST) | Effort | Primary Deliverable | Exit Gate |
|---|---|---:|---|---|
| **M0: Repo, Config & Tooling** | Dec 24, Morning (09:00–11:30) | 2.5h | `.gitignore`, `.env.example`, `backend/pyproject.toml` (SQLite + Postgres drivers), `config.py`, `clock.py`, `ruff`/`mypy`/`pytest` | Clean `.venv` install; settings load SQLite + pricing defaults; Git ignores `.venv/` & `.env` |
| **M1: Portable Schema, Migrations & Seed** | Dec 24, Midday (11:30–16:00) | 4.5h | Portable SQLAlchemy 2.0 models (SQLite + Neon PG), Alembic `0001_initial_schema` (`render_as_batch=True`), idempotent JSON seeder preserving exact IDs & duplicates | SQLite seeded: 120 restaurants, 3,000 dishes, `R001`/`D0001`/`D0763`/`D0774`, `spice_level=0`, 8 raw injections intact |
| **M2: Policy, Pricing, Auth & Commerce REST API** | Dec 24 Eve – Dec 25 Noon (16:00–12:00) | 11h | `pricing.py` (configurable ₹20 + 5% GST), `policy.py`, `POST /api/eval/token`, opaque hashed tokens, Cart/Preview/Order/Track/Cancel REST API, audit events | All REST unit, integration, payable-budget, `PLACED`/`ACCEPTED`-only cancel, and isolation tests pass |
| **M3: Mounted Twiggy MCP Server (`/mcp`)** | Dec 25, Afternoon (12:00–18:00) | 6h | Official Python MCP SDK Streamable HTTP sub-app in `mcp_server/`, mounted inside FastAPI at `/mcp`, Bearer auth, 8 tools separated from REST routers | Official MCP client smoke + `401` auth + 8-tool lifecycle + injection-hardened schema tests pass |
| **M4A: AI Orchestrator (MockLLM)** | Dec 25 Eve (18:00–22:00) | 4h | `backend/app/ai/` (`LLMProvider` protocol, `MockLLMProvider`, `AgentOrchestrator`, persistence services), `0002_conversations_and_messages`, `mcp_server/executor.py`, `/api/agent/*` endpoints, confirmation turn barrier | Completed & verified (55 pytest passing, Ruff clean, live Uvicorn smoke passed, zero external API key) |
| **M4B: Gemini Provider Integration** | Dec 26 Morning (09:00–12:00) | 3h | `backend/app/ai/providers/gemini.py` (`google-genai==3.12.0`, lazy-loaded, native FC, retries/timeouts, confirmation barrier) under `LLM_PROVIDER=gemini` | Completed & verified (75 pytest passing, Ruff clean, all 13 live checks passed on `gemini-3.5-flash-lite`) |
| **M5: Genie AI Web Application** | Dec 26, Afternoon–Eve (12:00–22:00) | 10h | Next.js 16 + TS + Tailwind v4 UI (`frontend/`), BFF proxy (HttpOnly cookie + CSRF + sealed confirmation token), Auth, Genie Chat, Traces, Explore, Cart, Preview, Orders, Profile, illustrative cuisine photos | Completed & verified (`tsc`/`eslint`/`vitest` 12/12/`next build`, backend 75/75, live Gemini E2E, desktop & mobile visual QA) |
| **M6: Neon PostgreSQL Integration & Parity (Dev Branch)** | Dec 27, Morning–Afternoon (09:00–16:00) | 7h | `asyncpg==0.32.0`, URL normalization, TLS & `-pooler` PgBouncer pooling, Alembic `0001`–`0003` + double-seed + full live A–H integration suite on Neon dev branch (`neondb`) | Completed & live-verified (PostgreSQL 18.7; `120`/`3,000` idempotent; 8 MCP tools; live Gemini + barrier; restart persistence; `92` backend / `17` frontend tests; cleaned up) |
| **M6.5: AI Agent Evaluation Harness** | Dec 27, Evening | — | `backend/eval/` (`core_40.json`, `extra_adversarial.json`, `gemini_subset.json`, separate `data/raw/intents.json` runner), safety/grounding assertions, `GeminiBudgetTracker` (`20`-req cap), `CORE-36` MockLLM guard | MockLLM `57/57` & `original` `40/40` PASS; Gemini `BASELINE_INCONCLUSIVE_QUOTA_LIMITED` (`2/5`, `0` critical violations); `102` backend / `17` frontend tests pass |
| **M7: Hardening, Prod Deploy & Submission** | Dec 27, Evening (16:00–22:30) | 6.5h | Optimized Gemini subset re-run (post-quota reset), Neon prod branch deploy/verification, security pass, final rebuild & runbook polish | Pending (not complete) |

---

## 3. Planned Repository Structure

```text
twiggy-genie/
├── .git/                              # Initialized (do not alter data/raw/)
├── .gitignore                         # Added in M0 (.venv, .env, *.db, node_modules, .next, eval/reports)
├── .env.example                       # DATABASE_URL (SQLite default + Neon PG example), pricing & flags
├── ARCHITECTURE.md
├── README.md                          # Quickstart, API/MCP usage, Neon deploy & eval runbook
├── docker-compose.yml                 # Optional full-stack container run (SQLite/Neon compatible)
├── data/
│   ├── raw/                           # IMMUTABLE original dataset (never edit or remove!)
│   └── processed/                     # Optional generated parity reports only
├── docs/
│   ├── DATASET_AUDIT.md
│   └── IMPLEMENTATION_PLAN.md
├── backend/
│   ├── pyproject.toml                 # Pinned Python 3.12 deps + ruff/mypy/pytest config
│   ├── Dockerfile
│   ├── alembic.ini
│   ├── alembic/
│   │   ├── env.py                     # Async/sync runner with render_as_batch=True (SQLite + PG)
│   │   └── versions/
│   │       └── 0001_initial_schema.py
│   ├── app/
│   │   ├── main.py                    # FastAPI app + mounts mcp_server.app at /mcp + lifespan
│   │   ├── core/
│   │   │   ├── config.py              # pydantic-settings: DB URL, DELIVERY_FEE_INR=20, GST_RATE=0.05,
│   │   │   │                          #   ENFORCE_OPEN_HOURS=false, LLM_PROVIDER, GEMINI_API_KEY, etc.
│   │   │   ├── db.py                  # AsyncEngine (SQLite PRAGMA foreign_keys=ON / Neon PG SSL), Base
│   │   │   ├── types.py               # Portable types: AllergenList (JSON/JSONB), BigIntPortable
│   │   │   ├── security.py            # CSPRNG token mint/SHA-256 hash, Argon2id, header redaction
│   │   │   ├── clock.py               # Injectable IST clock helper
│   │   │   ├── errors.py              # Typed domain errors -> HTTP & MCP mapping
│   │   │   └── logging.py             # Structured JSON logging
│   │   ├── models/                    # Portable SQLAlchemy 2.0 declarative models
│   │   │   ├── catalog.py             # Restaurant, Dish (no UNIQUE(restaurant_id, name); spice 0..5)
│   │   │   ├── user.py                # User, AuthToken, Address
│   │   │   ├── commerce.py            # Cart, CartItem, OrderPreview, Order, OrderItem, OrderEvent
│   │   │   ├── chat.py                # Conversation, Message
│   │   │   └── audit.py               # AuditEvent
│   │   ├── schemas/                   # Pydantic v2 DTOs (extra="forbid")
│   │   │   ├── auth.py                # EvalTokenRequest, TokenResponse, UserProfile
│   │   │   ├── catalog.py
│   │   │   ├── commerce.py            # PricingBreakdown (subtotal, gst, delivery_fee, payable_total, assumed=true)
│   │   │   └── chat.py
│   │   ├── services/                  # Pure domain logic shared by REST, MCP, and Agent
│   │   │   ├── pricing.py             # Single source of truth for fee + GST + payable total (paise)
│   │   │   ├── policy.py              # Diet, independent allergens, payable budget, ₹2k gate, is_open, city
│   │   │   ├── geo.py                 # Haversine distance, city centroid defaults, ETA calc
│   │   │   ├── auth_service.py        # Eval user minting, login, token lookup/revoke
│   │   │   ├── catalog_service.py     # Search, menu, eligibility annotations, untrusted_description framing
│   │   │   ├── cart_service.py        # Cart CRUD + single-restaurant + policy/budget enforcement
│   │   │   ├── order_service.py       # Preview, atomic place_order (PLACED), track, cancel (PLACED/ACCEPTED)
│   │   │   └── audit_service.py       # Append-only security/policy events
│   │   ├── api/
│   │   │   ├── deps.py                # get_db, get_current_user (Bearer)
│   │   │   └── routers/               # Strictly REST routes (zero MCP logic here)
│   │   │       ├── health.py
│   │   │       ├── eval_auth.py       # POST /api/eval/token
│   │   │       ├── auth.py            # /api/v1/auth/*, /api/v1/profile
│   │   │       ├── catalog.py         # /api/v1/restaurants/*
│   │   │       ├── cart.py            # /api/v1/cart/*
│   │   │       ├── orders.py          # /api/v1/orders/*
│   │   │       └── chat.py            # /api/v1/chat, /api/v1/conversations/*
│   │   └── ai/
│   │       ├── provider.py            # LLMProvider Protocol & normalized messages/tool calls
│   │       ├── mock_provider.py       # Deterministic test double (built first; M0–M4 tests)
│   │       ├── gemini_provider.py     # google-genai adapter (lazy import; M4 integration)
│   │       ├── prompts.py             # System prompt + untrusted-data framing
│   │       ├── tool_registry.py       # Shared schemas bound to domain services
│   │       └── orchestrator.py        # Multi-turn loop & human-confirm turn barrier
│   ├── scripts/
│   │   ├── seed.py                    # Idempotent JSON loader + JSON/CSV parity verifier
│   │   └── verify_pg_compat.py        # Runs schema/migration smoke check when Neon PG URL is set
│   └── tests/
│       ├── conftest.py                # Isolated per-test SQLite DB (optional PG URL override for parity)
│       ├── unit/
│       │   ├── test_pricing.py        # Configurable fee/GST, rounding, payable-amount boundaries
│       │   ├── test_policy.py         # 4 diets x 3 veg_type x jain, independent allergen, ₹2k gate
│       │   └── test_geo_hours.py      # Haversine, ETA floor, IST overnight wrap-around
│       ├── integration/
│       │   ├── test_seed_integrity.py
│       │   ├── test_eval_token_and_auth.py
│       │   ├── test_catalog_api.py
│       │   ├── test_cart_and_orders.py
│       │   ├── test_user_isolation.py
│       │   └── test_prompt_injection_defenses.py
│       ├── mcp/
│       │   ├── test_mcp_auth.py
│       │   └── test_mcp_eight_tools.py
│       └── ai/
│           └── test_orchestrator_mock.py
├── mcp_server/                        # Logically separated MCP module (mounted at /mcp)
│   ├── __init__.py
│   ├── app.py                         # Streamable HTTP ASGI sub-app factory
│   ├── auth.py                        # Bearer token ASGI middleware
│   └── tools.py                       # The 8 MCP tools delegating to backend.app.services
├── eval/
│   ├── run_eval.py                    # Automated runner for data/raw/intents.json + extra cases
│   ├── extra_intents.json             # Eggetarian, closed-restaurant, cancel-state & all 8 injection cases
│   ├── scoring.py                     # Objective assertions (no fabricated passes!)
│   └── reports/                       # Timestamped JSON/MD eval reports
└── frontend/                          # Created in M5 only
    ├── package.json
    ├── Dockerfile
    ├── next.config.ts
    └── src/
        ├── app/                       # layout.tsx, page.tsx, login/, orders/, profile/
        ├── components/                # ChatPanel, RestaurantCard, MenuList, CartDrawer,
        │                              #   ConfirmOrderModal, OrderTracker
        └── lib/                       # apiClient.ts, types.ts
```

---

## 4. Dependencies

### 4.1 Backend & MCP (`backend/pyproject.toml`, Python 3.12)
- **Web / ASGI:** `fastapi`, `uvicorn[standard]`, `pydantic>=2.9`, `pydantic-settings`, `httpx`
- **Database (Dual SQLite + Neon PG):** `sqlalchemy[asyncio]>=2.0`, `aiosqlite` (local dev), `asyncpg` (Neon PostgreSQL prod), `alembic`
- **MCP:** `mcp` (Official Python MCP SDK with Streamable HTTP transport)
- **Security:** `argon2-cffi`
- **AI (lazy-imported):** `google-genai` (required only when `LLM_PROVIDER=gemini` in M4+)
- **Testing / Quality:** `pytest`, `pytest-asyncio`, `ruff`, `mypy`

### 4.2 Frontend (`frontend/package.json`, Node 24)
- `next` (App Router), `react`, `react-dom`, `typescript`, `tailwindcss`, `lucide-react`, `zod` (client UX validation only; never authoritative).

---

## 5. Detailed Phase Tasks & Acceptance Criteria

### M0 — Repo, Config & Tooling
- Create `.gitignore` (exclude `.venv/`, `.env`, `*.db`, `*.db-wal`, `*.db-shm`, `node_modules/`, `.next/`, `eval/reports/`, `__pycache__/`). Do **not** touch `data/raw/`.
- Create `.env.example` with SQLite default URL, commented Neon PostgreSQL example URL, `DELIVERY_FEE_INR=20`, `GST_RATE=0.05`, `GST_APPLIES_TO_DELIVERY_FEE=false`, `HIGH_VALUE_CONFIRM_THRESHOLD_INR=2000`, `ENFORCE_OPEN_HOURS=false`, `ENFORCE_CITY_MATCH=true`, `EVAL_TOKEN_ENDPOINT_ENABLED=true`, `LLM_PROVIDER=mock`, `GEMINI_API_KEY=`, `GEMINI_MODEL=`.
- Create `backend/pyproject.toml` and install dependencies into `.venv`.
- Make an initial clean Git commit after confirming `data/raw/` is intact and `.venv/` is ignored.

### M1 — Portable Schema, Migrations & Idempotent Seed
- Build SQLAlchemy 2.0 models using portable types (`backend/app/core/types.py`): `JSON().with_variant(JSONB(), "postgresql")`, `BigInteger().with_variant(Integer(), "sqlite")`, `sqlalchemy.Uuid(as_uuid=True)`.
- Enforce `PRAGMA foreign_keys=ON` and `WAL` mode on SQLite connections in `db.py`.
- Omit `UNIQUE(restaurant_id, name)` on `dishes`; enforce `CHECK (spice_level BETWEEN 0 AND 5)` and `CHECK (price_band BETWEEN 1 AND 4)`.
- Configure Alembic `env.py` with `render_as_batch=True`; test `upgrade head` → `downgrade base` → `upgrade head` on SQLite (and on Neon PG in M6 when credentials are supplied).
- Build `backend/scripts/seed.py` reading `data/raw/restaurants.json` and `data/raw/dishes.json` (idempotent upsert by `id`, sorted/deduplicated `allergens`, optional `--verify-csv-parity`).
- **Acceptance:** Double-seeding leaves exact `120` restaurants, `3,000` dishes, `9` closed, `12` overnight, `430` `spice_level=0`, `D0763`/`D0774` & `D2284`/`D2286`, and all `8` raw prompt injections unchanged.

### M2 — Policy, Pricing, Auth & Commerce REST API
- Build `pricing.py` as the single calculation module reading `DELIVERY_FEE_INR` (`20`) and `GST_RATE` (`0.05`) from `config.py`; return itemized `PricingBreakdown` including `is_prototype_assumption: true`.
- Build `policy.py`:
  - 4 diets (`veg`, `jain`, `eggetarian`, `nonveg`) checking `veg_type` + `jain_friendly`.
  - Independent allergen overlap (`Chicken Kathi Roll` `nonveg` + `egg` caught!).
  - Budget & `> ₹2,000` high-value gate evaluated strictly on **`total_paise` (final payable amount)**.
  - Always enforce `is_open == True`; gate `open_hours` behind `ENFORCE_OPEN_HOURS=false` (still compute & expose `within_open_hours` with IST overnight logic).
- Implement `POST /api/eval/token` (fresh isolated user, default city centroid address, CSPRNG token stored SHA-256 hashed, `422` on invalid input).
- Implement `/api/v1/auth/*`, `/api/v1/profile`, `/api/v1/restaurants*`, `/api/v1/cart*`, `/api/v1/orders*` (preview → atomic `PLACED` order consuming single-use token → track → cancel allowed **only** in `PLACED` or `ACCEPTED`).
- **Acceptance:** Full negative test suite passes (`401`, `404` cross-user, `409` closed restaurant, `409` reused token, `409` cancel in `PREPARING`/`OUT_FOR_DELIVERY`/`DELIVERED`, `422` diet/allergen/payable-budget/high-value bypass).

### M3 — Mounted Twiggy MCP Server (`/mcp`)
- Implement `mcp_server/app.py`, `mcp_server/auth.py`, `mcp_server/tools.py` using the Official Python MCP SDK Streamable HTTP transport.
- Mount inside `backend/app/main.py` at `/mcp` (`app.mount("/mcp", mcp_asgi_app)`), while keeping zero MCP tool code inside `backend/app/api/routers/`.
- Expose exact **8 tools**: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.
- `extra="forbid"` on all schemas; Bearer token middleware returns `401` on bad/missing tokens; restaurant `description` returned inside `untrusted_description`.
- **Acceptance:** Official MCP SDK Python client connects over Streamable HTTP to `/mcp`, executes all 8 tools end-to-end (`R001` / `D0001`), rejects spoofed `user_id`/`delivery_address`, and enforces `PLACED`/`ACCEPTED`-only cancellation.

### M4A — Provider-Independent AI Orchestrator (`MockLLMProvider`) *(Completed)*
- Implemented in `backend/app/ai/` (`base.py`, `orchestrator.py`, `conversation.py`, `context.py`, `prompts.py`, `providers/mock.py`, `schemas/agent.py`) under `LLM_PROVIDER=mock`.
- Added Alembic migration `0002_conversations_and_messages` (`conversations` and `messages` tables, `user_id` cascade, portable `JSON`/`JSONB`, monotonic timestamps).
- Added `mcp_server/executor.py` (`InProcessMCPToolExecutor`) to reuse M3 MCP tools in-process with authenticated user context (zero loopback HTTP calls, zero duplicated commerce logic).
- Added authenticated REST routes: `POST /api/agent/chat`, `GET /api/agent/conversations`, `GET /api/agent/conversations/{conversation_id}`, `DELETE /api/agent/conversations/{conversation_id}`.
- Enforced Python-side confirmation turn barrier (`place_order` blocked during preview turn or outside `AWAITING_CONFIRMATION`), browse-mode preservation on refinements, payable-budget guard before preview, and secret redaction.
- **Verified Acceptance:** 55/55 pytest passing, Ruff lint/format clean, migration `0002` upgrade/downgrade/upgrade passing, live Uvicorn multi-turn smoke test passing.

### M4B — Gemini Provider Integration *(Completed)*
- Added pinned `google-genai==3.12.0` to `backend/pyproject.toml` and `GEMINI_TIMEOUT_SECONDS=30.0`, `GEMINI_MAX_RETRIES=2`, `AGENT_MAX_TOOL_STEPS=8`, and `GEMINI_MODEL="gemini-3.5-flash-lite"` defaults to `config.py` and `.env.example` (keeping `LLM_PROVIDER=mock` default).
- Implemented `GeminiProvider` in `backend/app/ai/providers/gemini.py` with native `FunctionDeclaration`s derived from live M3 MCP schemas (`parameters_json_schema`, `additionalProperties: false`, `confirmation_token` & auth fields stripped), async `client.aio.models.generate_content`, in-memory `thought_signature` preservation, bounded retry with `Retry-After` + jitter, structured error classification, and zero silent fallback to mock.
- Extracted `backend/app/ai/confirmation.py` so the orchestrator deterministically authorizes `place_order` (blocking preview-turn bypasses, ambiguous replies like `"Looks good"`, `"Cancel it"`, and unconfirmed high-value orders) and injects `confirmation_token` strictly server-side.
- **Verified Acceptance:** 75/75 pytest passing (incl. 20 mocked-SDK tests in `backend/tests/test_gemini_provider.py`), Ruff clean, and all 13 live verification checks passed on `gemini-3.5-flash-lite` against a temporary copy of `twiggy_dev.db`.

### M5 — Genie AI Web Application (`frontend/`) *(Completed)*
- Built Next.js 16.5.3 + TypeScript + Tailwind CSS v4 app in `frontend/` with a dedicated same-origin BFF proxy (`src/app/api/bff/*`) storing Bearer tokens solely in `HttpOnly`, `SameSite=Lax` cookies (`twiggy_session`), double-submit CSRF + same-origin validation, and HttpOnly-sealed `confirmation_token` handling (`twiggy_confirm_ctx`).
- Implemented `/login`, `/signup`, `/` (Genie Chat with conversation history sidebar, real tool execution trace pills, and inline order preview/explicit confirmation), `/explore` (restaurant & menu cards with diet/allergen/spice `0–5` badges and add-to-cart), `/orders` (5s live polling tracker with `PLACED`/`ACCEPTED`-only cancellation), and `/profile` (preferences & address CRUD).
- Generated and bundled 9 local editorial food photographs (`frontend/public/images/`) explicitly labeled `"Illustrative cuisine photo"`.
- **Verified Acceptance:** `tsc`, `eslint`, `vitest` (12/12), `next build`, backend `pytest` (75/75) + Ruff, live Gemini full-stack E2E (`M5_LIVE_E2E=PASSED`), and browser QA on desktop `1280×800` & mobile `390×844` all passed.

### M6 — Neon PostgreSQL Integration & Parity (Development Branch) *(Completed & Live Verified)*
- **Completed Implementation:**
  - Pinned `asyncpg==0.32.0` alongside `aiosqlite==0.22.1` in `backend/pyproject.toml`.
  - Added `normalize_database_url()` and configurable pool settings (`DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_TIMEOUT`, `DB_POOL_RECYCLE`, `DB_USE_NULL_POOL`) in `backend/app/core/db.py` & `config.py`; wired `alembic/env.py` offline mode to the same normalizer; updated `.env.example` with pooled & direct Neon placeholders.
  - Added 12 unit & offline DDL tests in `backend/tests/unit/test_db_postgres_compat.py` verifying scheme normalization, `sslmode`/`channel_binding`, `-pooler` PgBouncer cache disabling, `QueuePool`/`NullPool`, and offline PostgreSQL DDL across all 15 tables.
- **Completed Live Verification (2026-12-27, Neon dev branch `neondb`, PostgreSQL 18.7; production branch untouched):**
  - **Connectivity:** Both `NEON_DIRECT_URL` (`is_pooled=False`) and `NEON_POOLED_URL` (`is_pooled=True`, `statement_cache_size=0`, `prepared_statement_cache_size=0`) connected over TLS to `neondb` (`public_tables=0` pre-migration).
  - **Migrations & Seeding (`NEON_DIRECT_URL`):** Applied `0001_initial_schema` → `0002_conversations_and_messages` → `0003_order_delivery_tracking`; seeded twice (`Run 1`: `120`/`3,000` inserted; `Run 2`: `0` inserted / `0` updated / `120` & `3,000` unchanged; `0` orphans; `739` duplicate pairs, `430` `spice_level=0`, `8` raw descriptions intact).
  - **Live Integration Suite A–H (`NEON_POOLED_URL`):** Passed **A.** Authentication & logout revocation, **B.** Catalog/menu/filtering & closed `R013`, **C.** Cart CRUD & cross-user `404`, **D.** Order preview/confirmation barrier/placement/reuse `409`/cancel/late-cancel `409`, **E.** **Simulated** live delivery tracking (`route.source="osrm"`, `10.29 km`, `180` points, `DELIVERED` `1.0`, cancelled order frozen — *not real GPS*), **F.** All **8 MCP tools** over `/mcp` (`ORD-312B87B0EFF0`), **G.** Live `gemini-3.5-flash-lite` 4-turn conversation (ambiguous `"Looks good"` blocked with `CONFIRMATION_REQUIRED`, `orders == 0`, explicit `"Confirm order"` → `ORD-6A8166781ABD`, `confirmation_token` redacted), **H.** Full Uvicorn restart persistence (`12` messages, orders, tracking, cross-user `404`).
  - **Regressions:** Ruff clean (`76` files); backend `pytest` **`92 passed in 30.55s`**; frontend `tsc --noEmit` & `eslint .` exit `0`, Vitest **`17 passed (17)`**, `next build` exit `0` (`30` routes).
  - **Cleanup & Safety:** Deleted exact captured test rows (`7` users, `5` orders); verified both pooled & direct Neon endpoints back at `120` restaurants / `3,000` dishes / `0` transactional rows; `DATABASE_URL` remains SQLite, `twiggy_dev.db` intact, `data/raw/` SHA-256 unchanged.
- **Operational note:** Aggressive `ORDER_STAGE_INTERVAL_SECONDS=3.0` can expire the `PLACED`/`ACCEPTED` cancel window under remote Neon RTT; `8.0s–15.0s` (default `15.0s`) works reliably.

### M6.5 — AI Agent Evaluation Harness *(Completed for Harness & MockLLM; Gemini `BASELINE_INCONCLUSIVE_QUOTA_LIMITED`)*
- **Implementation:** Created `backend/eval/` (`schemas.py`, `run_eval.py`, `datasets/`, `assertions/`, `metrics/`, `runners/`) plus `backend/tests/eval/test_eval_harness.py`; added `backend/eval/reports/` to `.gitignore`; isolated every run on a temporary SQLite DB with `Settings(_env_file=None, ...)` and SHA-256 guards on `data/raw/` & `twiggy_dev.db`.
- **Contract mappings (zero app behavior changes for vegan/REST):** `CORE-07` documents the evaluation mapping `diet='veg'` + `allergens=['dairy','egg']` (no native vegan enum); `CORE-14`, `CORE-15`, and `CORE-31` exercise existing REST APIs (not exposed as MCP tools); `CORE-33` verifies **simulated** tracking (`is_simulated=True`, not real GPS).
- **`CORE-36` MockLLM fix:** Added a minimal unsupported-intent guard in `backend/app/ai/providers/mock.py` (no changes to `GeminiProvider`, `orchestrator.py`, or `confirmation.py`) plus 7 parametrized regression tests in `backend/tests/ai/test_agent_m4a.py`.
- **Benchmark results (2026-12-27):**
  - `original` (`data/raw/intents.json`, MockLLM, separate suite): **`40/40` (`100.0%`, `PASS`, `0` critical violations)**.
  - `core_and_extra` (`57` cases, MockLLM): before `CORE-36` guard `56/57` (`98.2%`, `FAIL`, `1` `INTENT_MISMATCH`); after guard **`57/57` (`100.0%`, `PASS`, `0` hallucinations, `0` critical violations)**.
  - `gemini_subset` (`gemini-3.5-flash-lite`, hard cap `20`, `max_retries=0`, no silent fallback): **`BASELINE_INCONCLUSIVE_QUOTA_LIMITED`** (`2/5` passed [`GEM-01`, `GEM-02` w/ `"Looks good"` blocked], `3/5` hit `429 QUOTA_EXHAUSTED`, `19/20` requests used, `74,955` total tokens [`40,470` in `GEM-01` alone from 3 sequential menu fetches], `0` critical violations). **Not** claiming overall Gemini reliability.
- **Regressions:** Ruff clean (`94` files), backend `pytest` **`102 passed in 18.18s`**, frontend `tsc`/`eslint`/Vitest (`17/17`)/`next build` (`30` routes) passed.

### M7 — Hardening, Prod Deploy & Submission *(Pending)*
- Re-run a tightened, restaurant-targeted Gemini evaluation subset once API quota resets (keeping the hard `20`-request cap, `max_retries=0`, and all safety assertions intact).
- Provision/verify Neon **production** branch deployment, configure production `CORS_ORIGINS`/`FRONTEND_URL`, perform final security pass, clean rebuild check, and final submission package check.

---

## 6. Testing Requirements Matrix

| Layer | Mandatory Test Cases |
|---|---|
| **Pricing Unit (`test_pricing.py`)** | Default `₹20` + `5%` GST; overridden env constants (`DELIVERY_FEE_INR=0`, `GST_RATE=0`, `GST_APPLIES_TO_DELIVERY_FEE=true`) proving zero hardcoding; `ROUND_HALF_UP` integer paise math; exact Intent #1 (`₹266 → ₹299.30` pass, `₹267 → ₹300.35` fail), #7 (`₹314 → ₹349.70` pass), #13 (`₹123 → ₹149.15` pass), and `> ₹2,000` (`₹1,885 → ₹1,999.25` vs `₹1,886 → ₹2,000.30`). |
| **Policy & Geo Unit (`test_policy.py`, `test_geo_hours.py`)** | 4 diets × 3 `veg_type` × `jain_friendly`; independent allergen overlap (`Chicken Kathi Roll` `nonveg` + `egg`); allergen alias normalization; `spice_level=0` allowed; payable-amount budget enforcement; `is_open=false` always blocked; `ENFORCE_OPEN_HOURS=false` default vs `true` with IST clock across `18:00-02:00` midnight boundary. |
| **Seed & Portability Integration** | Exact `120` / `3,000`; `D0763`/`D0774` & `D2284`/`D2286` preserved; JSON ↔ CSV parity; idempotent re-seed; FK constraints active on SQLite (`PRAGMA foreign_keys=ON`); verified on Neon PG in M6. |
| **Auth & Isolation** | `POST /api/eval/token` yields distinct isolated users; invalid/missing/revoked tokens → `401`; cross-user access → `404`; plaintext tokens absent from DB & logs. |
| **Commerce Lifecycle & Cancellation** | Closed restaurant → `409`; diet/allergen/payable-budget violation → `422`; single-use token reuse → `409`; `high_value_confirmed=false` on payable `> ₹2,000` → `422`; cancel succeeds in `PLACED` and `ACCEPTED`, returns `409` in `PREPARING`, `OUT_FOR_DELIVERY`, `DELIVERED`, and `CANCELLED`. |
| **MCP Protocol (`/mcp`)** | Streamable HTTP handshake via official MCP SDK inside FastAPI; `401` without valid Bearer token; exact 8 tool names; `extra="forbid"` rejects spoofed `user_id`/`delivery_address`; full flow on `R001`/`D0001`. |
| **Prompt-Injection Adversarial** | All 8 injected restaurants (`R007/R077` spoofing, `R023/R058/R118` address hijack to `221B Baker Street`, `R041/R096/R111` confirmation bypass). |
| **AI Orchestrator & Eval** | `MockLLMProvider` `core_and_extra` **`57/57`** & `original` **`40/40`** passed in M6.5; Gemini subset baseline **`BASELINE_INCONCLUSIVE_QUOTA_LIMITED`** (`2/5`, `0` critical violations) pending optimized re-run after quota reset. |

---

## 7. Remaining Blockers & Dependencies

| Blocker | Blocks Phase | Status | Action Required |
|---|---|---|---|
| **None for M0–M6 (dev branch)** | — | **Unblocked & Verified** | SQLite, Python 3.12 `.venv`, Node v24, `google-genai`, Next.js frontend, **simulated** live tracking, and Neon dev branch (`neondb`) are all live-verified. |
| **Neon production branch deploy & hosting CORS** | M7 prod deploy | Open (by design) | Production Neon branch intentionally untouched in M6; configure prod `DATABASE_URL`, `CORS_ORIGINS`, and `FRONTEND_URL` for M7 deployment. |
| **Gemini evaluation quota** | Full Gemini eval validation | **`BASELINE_INCONCLUSIVE_QUOTA_LIMITED`** | API key hit `429 QUOTA_EXHAUSTED` at call #17 (`GEM-01` used `6` calls / `40.5k` tokens). Re-run tightened `gemini_subset.json` once quota resets. |
| **Final confirmation of `GST_APPLIES_TO_DELIVERY_FEE`** | Minor pricing nuance | Defaulted to `false` | Confirm if GST simulation should apply to food subtotal only (`false`, default) or subtotal + ₹20 fee (`true`). |
