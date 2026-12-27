# Twiggy Genie

AI-powered food ordering platform built around three components:

1. **Twiggy Commerce API** (`backend/`, Python 3.12 + FastAPI + SQLAlchemy 2.0 + Alembic)
2. **Twiggy MCP Server** (Official Python MCP SDK, Streamable HTTP mounted inside FastAPI at `/mcp` — implemented M3)
3. **Genie AI Agent & Web Application** (Provider-independent orchestrator in `backend/app/ai/` with `MockLLMProvider` M4A & `GeminiProvider` M4B; Next.js + TypeScript + Tailwind CSS web app in `frontend/` — M5 implemented)

**Deadline:** December 27, 2026, 11:59 PM IST

## Documentation

- [ARCHITECTURE.md](ARCHITECTURE.md) — System design, finalized architecture defaults (v1.1), portable DB design, security boundaries, and API/MCP contracts.
- [docs/DATASET_AUDIT.md](docs/DATASET_AUDIT.md) — Complete inspection of `data/raw/` (120 restaurants, 3,000 dishes, 40 intents, duplicates, and 8 prompt-injection payloads).
- [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md) — Phased M0–M7 roadmap, directory structure, and testing matrix.
- [PROJECT_STATUS.md](PROJECT_STATUS.md) — Completed and pending milestones and current blockers.

## Important Notes

- **`data/raw/` is immutable.** Never edit, rename, or remove the original dataset files.
- **Database portability & live Neon parity (M6):** Local development keeps **`DATABASE_URL`** on **SQLite** (`sqlite+aiosqlite:///./twiggy_dev.db`). **Implementation** (`asyncpg==0.32.0`, URL normalization for `postgres://`/`postgresql://`/`postgresql+asyncpg://`, TLS `sslmode` mapping, `-pooler` PgBouncer statement-cache disabling, configurable pooling, and Alembic `0001`–`0003`) and **live verification on the Neon PostgreSQL development branch** (`neondb`, PostgreSQL 18.7: direct & pooled connectivity, migrations `0001`–`0003`, double-seed idempotency `120`/`3,000`, full A–H live integration tests incl. all 8 MCP tools, live Gemini explicit confirmation barrier, and Uvicorn restart persistence; test rows cleaned up afterward) are **completed**. The Neon production branch and M7 deployment remain pending.
- **Evaluation Harness (M6.5):** Located in `backend/eval/` (reports gitignored in `backend/eval/reports/`). Run `python backend/eval/run_eval.py --provider mock --suite core_and_extra` (`57/57` passed after the `CORE-36` guard) or `--suite original` (`40/40` passed on immutable `data/raw/intents.json`). The initial budgeted live Gemini run (`--provider gemini --suite gemini_subset --max-gemini-requests 20`) is classified **`BASELINE_INCONCLUSIVE_QUOTA_LIMITED`** (`2/5` passed, `3/5` hit `429 QUOTA_EXHAUSTED`, `0` critical violations) — Gemini evaluation is **not** fully validated yet. Vegan cases use an evaluation mapping (`diet='veg'` + `dairy`/`egg` allergens), not a native vegan enum.
- **Prototype pricing assumptions:** Default `DELIVERY_FEE_INR=20` and `GST_RATE=0.05` (5% GST simulation) are configurable environment constants — **not** sourced from `data/raw/`. Budget limits and the `> ₹2,000` confirmation threshold apply to the final payable amount.
- **Availability default:** Ordering from `is_open=false` restaurants is always rejected. `ENFORCE_OPEN_HOURS=false` initially to avoid time-dependent failures during evaluation.

## Local Backend Development (M0)

### 1. Environment Setup

Windows PowerShell (using the existing `.venv`):

```powershell
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m pip install -e ".\backend[dev]"
```

Linux / macOS:

```bash
cp .env.example .env
.venv/bin/python -m pip install -e "./backend[dev]"
```

### 2. Database Migrations & Dataset Seeding (M1)

Run from the repository root using the default SQLite URL (`sqlite+aiosqlite:///./twiggy_dev.db`) or set `DATABASE_URL` in `.env`:

Windows PowerShell:

```powershell
.\.venv\Scripts\alembic.exe -c backend/alembic.ini upgrade head
.\.venv\Scripts\python.exe backend/scripts/seed.py
```

Linux / macOS:

```bash
.venv/bin/alembic -c backend/alembic.ini upgrade head
.venv/bin/python backend/scripts/seed.py
```

Override target DB or dataset directory if needed:

```powershell
# Use a direct (non-`-pooler`) Neon URL for migrations; `postgresql://` and `?sslmode=require&channel_binding=require` are normalized automatically.
.\.venv\Scripts\alembic.exe -c backend/alembic.ini -x db_url="postgresql://USER:PASSWORD@ep-example.us-east-2.aws.neon.tech/neondb?sslmode=require&channel_binding=require" upgrade head
.\.venv\Scripts\python.exe backend/scripts/seed.py --data-dir data/raw --database-url "postgresql://USER:PASSWORD@ep-example.us-east-2.aws.neon.tech/neondb?sslmode=require&channel_binding=require"
# Re-run seed.py to confirm idempotency (expects 120 restaurants, 3,000 dishes, 0 duplicates).
.\.venv\Scripts\python.exe backend/scripts/seed.py --data-dir data/raw --database-url "postgresql://USER:PASSWORD@ep-example.us-east-2.aws.neon.tech/neondb?sslmode=require&channel_binding=require"
```

Neon PostgreSQL runtime options in `.env` (defaults shown; SQLite remains the local default):
- `DB_POOL_SIZE=5`, `DB_MAX_OVERFLOW=10`, `DB_POOL_TIMEOUT=30`, `DB_POOL_RECYCLE=1800`, `DB_USE_NULL_POOL=false`.
- Pooled Neon hosts containing `-pooler` automatically set `statement_cache_size=0` and `prepared_statement_cache_size=0` for PgBouncer compatibility.
- `sslmode` (`disable`, `allow`, `prefer`, `require`, `verify-ca`, `verify-full`) is mapped onto `asyncpg` `connect_args["ssl"]` (`ssl.create_default_context()` for `require` / `verify-full` and bare `*.neon.tech` hosts); libpq `channel_binding` is stripped cleanly.
- Verified live on 2026-12-27 against the Neon **development** branch (`neondb`, direct for migrations/double-seeding, pooled for runtime & restart persistence) — `92` backend tests and `17` frontend tests passing, test data cleaned up, local `twiggy_dev.db` untouched. Neon **production** branch migration/deploy (M7) and the 40-intent eval harness remain pending.

The seeder reads `data/raw/restaurants.json` and `data/raw/dishes.json` read-only, validates every record strictly (never discards invalid/orphan rows), preserves exact IDs (`R001`–`R120`, `D0001`–`D3000`), preserves duplicate dish names and raw descriptions, and is fully idempotent when re-run.

### 3. Run the FastAPI Server

Windows PowerShell:

```powershell
.\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000
```

Linux / macOS:

```bash
.venv/bin/uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000
```

### 4. API Endpoints & Authentication (M2)

Interactive OpenAPI docs are available at `http://127.0.0.1:8000/api/docs`.

**Quick health check:**

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/health
```

**Mint an isolated evaluation bearer token (`POST /api/eval/token`):**

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/eval/token `
  -ContentType "application/json" `
  -Body '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}'
```

Pass the returned `token` as `Authorization: Bearer <token>` on all protected routes.

| Group | Endpoints |
|---|---|
| Health | `GET /api/health` |
| Evaluation | `POST /api/eval/token` (fresh user + profile + token) |
| Auth & Profile | `POST /api/auth/signup`, `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`, `PATCH /api/profile` |
| Addresses | `GET /api/addresses`, `POST /api/addresses`, `PATCH /api/addresses/{address_id}`, `DELETE /api/addresses/{address_id}` |
| Catalog | `GET /api/restaurants`, `GET /api/restaurants/{restaurant_id}`, `GET /api/restaurants/{restaurant_id}/menu`, `GET /api/dishes/{dish_id}` |
| Cart | `GET /api/cart`, `POST /api/cart/items`, `PATCH /api/cart/items/{item_id}`, `DELETE /api/cart/items/{item_id}` |
| Orders | `POST /api/orders/preview`, `POST /api/orders`, `GET /api/orders`, `GET /api/orders/{order_id}`, `GET /api/orders/{order_id}/tracking`, `POST /api/orders/{order_id}/cancel` |
| Genie AI Agent (M4A) | `POST /api/agent/chat`, `GET /api/agent/conversations`, `GET /api/agent/conversations/{conversation_id}`, `DELETE /api/agent/conversations/{conversation_id}` |

All domain/policy errors return structured JSON: `{"error": {"code": "...", "message": "...", "details": {...}}}`. See [ARCHITECTURE.md §6.1.1](ARCHITECTURE.md) for the full error code catalog.

**Assumed ETA & order-simulator defaults (prototype constants in `.env`):**
- Distance via Haversine (`6371 km` Earth radius); ETA = `prep_minutes + max(DELIVERY_HANDOFF_MINUTES, ceil(distance_km / DELIVERY_SPEED_KMPH * 60))` (`20 km/h`, `5 min` floor).
- Background order simulator advances `PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED` every `ORDER_STAGE_INTERVAL_SECONDS` (default `15s`); cancellation allowed only in `PLACED` or `ACCEPTED`.
- **Simulated live delivery tracking** (`GET /api/orders/{order_id}/tracking`, Alembic `0003_order_delivery_tracking`): tracks rider coordinates along an OSRM OpenStreetMap route with automatic deterministic curved fallback (`OSRM_ENABLED=true`, `OSRM_TIMEOUT_SECONDS=4.0`). Movement is simulated along the route during `OUT_FOR_DELIVERY` and freezes on `DELIVERED`/`CANCELLED` — not real GPS telemetry.

### 5. Twiggy MCP Server (`/mcp`, Streamable HTTP — M3)

The Official Python MCP SDK (`mcp==2.4.1`) Streamable HTTP server is mounted inside FastAPI at **`http://127.0.0.1:8000/mcp`** (implemented in `mcp_server/`, sharing domain services with the REST API).

- **Authentication:** Every request (`POST`/`GET`/`DELETE`) requires `Authorization: Bearer <TOKEN>` obtained from `POST /api/eval/token`, `POST /api/auth/signup`, or `POST /api/auth/login`.
- **Exposed Tools (8, strict `additionalProperties: false`):**
  1. `search_restaurants` — filter by `city`, `cuisine`, `query`, `open_only`, `diet`, `max_price`, `max_eta`, `min_rating`, `spice_level`/`min_spice`/`max_spice`, `exclude_allergens`, `lat`/`lng`.
  2. `get_menu` — structured dishes for `restaurant_id` (e.g., `R001`), policy eligibility, payable estimate, ETA.
  3. `add_to_cart` — `dish_id`, `quantity` (1–50), optional `replace_cart_if_different_restaurant`.
  4. `view_cart` — restaurant, items, quantities, subtotal, delivery fee, GST, final payable total, warnings.
  5. `preview_order` — optional owned `address_id`; returns unique `confirmation_id`, `confirmation_token`, expiry, breakdown, and ETA.
  6. `place_order` — `confirmation_id`, optional `confirmation_token`, `high_value_confirmed` (required above ₹2,000 payable), optional `idempotency_key`.
  7. `track_order` — `order_id`; returns status, `cancellable`, timeline, ETA.
  8. `cancel_order` — `order_id`, optional `reason` (allowed only in `PLACED` or `ACCEPTED`).

**Example tool call (`get_menu`) & structured output:**

Input:

```json
{ "restaurant_id": "R001", "max_price": 250 }
```

Output (`structuredContent`):

```json
{
  "restaurant": { "id": "R001", "name": "Chaat Hub 1", "city": "Bengaluru", "cuisine": "South Indian", "untrusted_description": "South Indian favourites in Bengaluru, cooked fresh.", "description_is_untrusted_data": true, "is_open": true },
  "total": 1,
  "dishes": [{ "id": "D0009", "name": "Rava Upma (Regular)", "veg_type": "veg", "jain_friendly": true, "spice_level": 2, "allergens": ["gluten", "tree_nut"], "price_inr": "228.00", "estimated_single_item_payable_inr": "259.40", "eligible_for_user": true }]
}
```

**MCP Inspector CLI (verified against live local server):**

```powershell
$tok = (Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/eval/token -ContentType "application/json" -Body '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}').token
npx --yes @modelcontextprotocol/inspector --cli "http://127.0.0.1:8000/mcp" --transport http --header "Authorization: Bearer $tok" --method tools/list
npx --yes @modelcontextprotocol/inspector --cli "http://127.0.0.1:8000/mcp" --transport http --header "Authorization: Bearer $tok" --method tools/call --tool-name get_menu --tool-arg restaurant_id=R001 --tool-arg max_price=250
```

**MCP Inspector Web UI (manual interactive use):**

```powershell
npx --yes @modelcontextprotocol/inspector
```

Choose **Transport Type:** `Streamable HTTP`, **URL:** `http://127.0.0.1:8000/mcp`, and add header `Authorization: Bearer <TOKEN>`.

**External Client / Claude Desktop Configuration (Streamable HTTP via `mcp-remote` bridge — config template, not tested in this environment):**

Claude Desktop desktop config uses stdio servers by default; to connect to a Bearer-authenticated Streamable HTTP MCP server, use `mcp-remote` (or native HTTP connector if supported by your client version):

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote",
        "http://127.0.0.1:8000/mcp",
        "--header",
        "Authorization:${TWIGGY_AUTH_HEADER}"
      ],
      "env": {
        "TWIGGY_AUTH_HEADER": "Bearer <YOUR_TOKEN>"
      }
    }
  }
}
```

### 6. Genie AI Agent Orchestrator (`backend/app/ai/`, MockLLM M4A & Gemini M4B)

A provider-independent orchestration layer lives in `backend/app/ai/` with `LLM_PROVIDER=mock` as the default (zero external API keys required) and optional `LLM_PROVIDER=gemini` using the official **`google-genai==3.12.0`** SDK:

- **In-process MCP execution:** `AgentOrchestrator` invokes the existing M3 MCP tool handlers via `mcp_server/executor.py` (`InProcessMCPToolExecutor`) with the authenticated request's Bearer token context — no loopback HTTP calls to `/mcp` and zero duplicated commerce logic.
- **Persistent conversations:** Stored in `conversations` and `messages` tables (Alembic migration `0002_conversations_and_messages`), strictly scoped to `user_id` (`404` on cross-user access), surviving server restarts.
- **Ordering state machine:** `IDLE -> SEARCHING -> CART_BUILDING -> PREVIEW_READY -> AWAITING_CONFIRMATION -> ORDER_PLACED` (plus `CANCELLED` and clarification turns).
- **Confirmation safety barrier:** Python code hard-blocks `place_order` during any turn that generated a preview or when the conversation was not already in `AWAITING_CONFIRMATION`. Ambiguous replies (`"looks good"`, `"ok"`) trigger clarification; orders above ₹2,000 payable require explicit high-value confirmation. `confirmation_token` stays server-side in conversation context and is never echoed in chat responses.

**Switching to Gemini (`LLM_PROVIDER=gemini`, M4B):**

Set these variables in your local `.env` (never commit `.env`):

```env
LLM_PROVIDER="gemini"
GEMINI_API_KEY="YOUR_GEMINI_API_KEY"
GEMINI_MODEL="gemini-3.5-flash-lite"
GEMINI_TIMEOUT_SECONDS=30.0
GEMINI_MAX_RETRIES=2
AGENT_MAX_TOOL_STEPS=8
```

- **Default model:** `gemini-3.5-flash-lite` (verified live on 2026-12-24 across all 13 checks including native multi-round function calling, allergen blocking, preview, explicit confirmation, order placement, and tracking in `48s`). Override with any supported model ID (e.g., `gemini-3.5-flash`). Avoid retired `gemini-2.5-flash` / `gemini-2.0-flash`.
- **No silent fallback:** If Gemini fails (`INVALID_API_KEY`, `QUOTA_EXHAUSTED`, `RATE_LIMITED`, `PROVIDER_TIMEOUT`, `CONNECTION_ERROR`, `UNSUPPORTED_MODEL`, `PROVIDER_UNAVAILABLE`, `MALFORMED_PROVIDER_RESPONSE`), `/api/agent/chat` returns a structured safe error and never silently falls back to `mock`.
- **Security invariants:** Native Gemini `FunctionDeclaration`s mirror the 8 M3 MCP schemas (`additionalProperties: false`), with `confirmation_token` and auth fields stripped from tool declarations, tool results, and system instructions. Orchestrator-owned confirmation rules block `place_order` on the preview turn, on ambiguous replies (`"Looks good"`), on `"Cancel it"`, and on high-value orders without explicit high-value confirmation.

**Quick multi-turn example (`POST /api/agent/chat`):**

```powershell
$tok = (Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/eval/token -ContentType "application/json" -Body '{"diet":"veg","allergens":["peanuts"],"city":"Bengaluru","budget":500}').token
$hdr = @{ Authorization = "Bearer $tok" }
$t1 = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/agent/chat -Headers $hdr -ContentType "application/json" -Body '{"message":"Find vegetarian food under ₹300."}'
$t2 = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/agent/chat -Headers $hdr -ContentType "application/json" -Body (@{conversation_id=$t1.conversation_id; message="Make it spicy."} | ConvertTo-Json)
$t3 = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/agent/chat -Headers $hdr -ContentType "application/json" -Body (@{conversation_id=$t1.conversation_id; message="Order something spicy under ₹300 without peanuts."} | ConvertTo-Json)
$t4 = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/agent/chat -Headers $hdr -ContentType "application/json" -Body (@{conversation_id=$t1.conversation_id; message="confirm order"} | ConvertTo-Json)
```

### 7. Genie AI Web Application (`frontend/`, Next.js 16 + TS + Tailwind v4 — M5)

The frontend lives in `frontend/` (independent Node dependencies, zero secrets in browser bundles) and connects to the FastAPI backend exclusively through a **same-origin Next.js BFF proxy** (`src/app/api/bff/*`):

- **Security:** Backend Bearer tokens are stored strictly in **`HttpOnly`, `SameSite=Lax`, `Secure` (on HTTPS)** cookies (`twiggy_session`) — never in `localStorage`, `sessionStorage`, URLs, or JS memory. Cart checkout previews seal `confirmation_token` in a separate `HttpOnly` cookie (`twiggy_confirm_ctx`) and strip it from browser JSON. All state-changing BFF routes enforce same-origin checks and constant-time double-submit CSRF tokens (`twiggy_csrf` + `X-CSRF-Token`).
- **Pages:** `/` (Genie Chat with conversation history sidebar, real tool execution traces, and inline order preview/explicit confirmation), `/explore` (restaurant & menu browser with diet/allergen/spice `0–5` flags and add-to-cart), `/orders` (order tracker with simulated live Leaflet/OpenStreetMap delivery map, `2.5s` active-order polling stopping on `DELIVERED`/`CANCELLED`, and `PLACED`/`ACCEPTED`-only cancellation), `/profile` (diet, allergen, city, budget & address management), `/login`, and `/signup`.
- **Imagery:** Local illustrative cuisine-specific fallback photography under `frontend/public/images/cuisines/` (explicitly labeled `"Illustrative cuisine photo"`).

**Local frontend setup:**

Windows PowerShell (with FastAPI running on `http://127.0.0.1:8000`):

```powershell
Copy-Item frontend/.env.local.example frontend/.env.local
Set-Location frontend
npm install
npm run dev
```

Open **`http://localhost:3000`**.

**Frontend checks & tests:**

```powershell
Set-Location frontend
npm run typecheck
npm run lint
npm run test
npm run build
```

### 8. Lint, Format Check & Tests (Backend)

Windows PowerShell:

```powershell
.\.venv\Scripts\ruff.exe check --config backend/pyproject.toml backend mcp_server
.\.venv\Scripts\ruff.exe format --check --config backend/pyproject.toml backend mcp_server
.\.venv\Scripts\pytest.exe -c backend/pyproject.toml backend/tests -v
```

Linux / macOS:

```bash
.venv/bin/ruff check --config backend/pyproject.toml backend mcp_server
.venv/bin/ruff format --check --config backend/pyproject.toml backend mcp_server
.venv/bin/pytest -c backend/pyproject.toml backend/tests -v
```
