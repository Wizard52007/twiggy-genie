# Twiggy Genie

> **Your AI-powered food ordering companion** — conversational discovery, deterministic policy & allergen safety, mounted MCP tooling, explicit order confirmation, and simulated live delivery tracking.

[![Live Demo](https://img.shields.io/badge/Live_App-Vercel-000000?style=flat-square&logo=vercel)](https://twiggy-genie-delta-navy.vercel.app)
[![GitHub](https://img.shields.io/badge/Source-GitHub-181717?style=flat-square&logo=github)](https://github.com/Wizard52007/twiggy-genie)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)](backend/pyproject.toml)
[![Next.js 16](https://img.shields.io/badge/Next.js-16-000000?style=flat-square&logo=next.js)](frontend/package.json)
[![MCP](https://img.shields.io/badge/MCP-Streamable_HTTP-2E9D68?style=flat-square)](mcp_server/app.py)

- **Live Application:** [https://twiggy-genie-delta-navy.vercel.app](https://twiggy-genie-delta-navy.vercel.app)
- **Source Repository:** [https://github.com/Wizard52007/twiggy-genie](https://github.com/Wizard52007/twiggy-genie)
- **Detailed Docs:** [ARCHITECTURE.md](ARCHITECTURE.md) · [PROJECT_STATUS.md](PROJECT_STATUS.md) · [docs/DATASET_AUDIT.md](docs/DATASET_AUDIT.md) · [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md)

> **Important Prototype Disclosures**
> - **No real restaurant or payment integrations:** Runs on an immutable seeded catalog (`120` restaurants, `3,000` dishes in `data/raw/`). Delivery fee (`₹20`) and GST simulation (`5%` on food subtotal) are configurable prototype assumptions, not real billing.
> - **Simulated delivery tracking:** The interactive map animates a simulated rider along an OSRM/fallback OpenStreetMap route — **not real GPS telemetry**.
> - **First-request cold start:** The backend is hosted on Render's free tier; after idle periods, the first API request may take ~30–50 seconds to wake.

---

## Problem Statement & Solution

**Problem:** Generic LLM food-ordering demos frequently hallucinate dishes or prices, miss allergen conflicts (such as egg inside non-veg dishes), succumb to prompt injection embedded in restaurant descriptions, and accidentally place orders without clear user consent.

**Solution:** Twiggy Genie separates **conversational AI** from **authoritative commerce enforcement**:

1. **Zero-trust backend Policy & Pricing Engine:** Every dietary rule (`veg`, `jain`, `eggetarian`, `nonveg`), independent allergen check, `is_open` check, payable-amount budget cap, and `> ₹2,000` high-value gate is enforced deterministically in Python — never left to prompt compliance.
2. **Mounted MCP Server (`/mcp`):** Exposes 8 strictly typed tools (`additionalProperties: false`) authenticated via Bearer tokens, reused in-process by the AI orchestrator so REST, MCP, and Genie share one source of truth.
3. **Mandatory Confirmation Barrier:** Previews mint single-use, cart-bound, 10-minute confirmation tokens kept strictly server-side. Ambiguous replies (e.g., `"Looks good"`) are deterministically blocked in Python code before `place_order` can execute.

---

## Key Features

- **Gemini-Powered Conversational Ordering:** Multi-turn Genie chat backed by a provider-independent `LLMProvider` interface (`gemini-3.5-flash-lite` in production; deterministic `MockLLMProvider` for zero-cost local dev/CI), displaying real tool execution traces.
- **Eight Typed MCP Tools:** Official Python MCP SDK (`mcp==2.4.1`) Streamable HTTP server mounted inside FastAPI at `/mcp`.
- **Restaurant & Menu Discovery:** Search and filter `120` restaurants and `3,000` dishes across 6 Indian cities by city, cuisine, diet, excluded allergens, max price, min rating, max ETA, and spice level (`0–5`), with raw descriptions framed as untrusted data.
- **Cart Management:** Single-restaurant cart invariant with live server-side pricing (`subtotal`, configurable `₹20` delivery fee, `5%` GST simulation, and final payable total).
- **Explicit Order Confirmation:** Two-step `preview_order` → explicit `"Confirm order"` flow, cart-mutation invalidation, duplicate-submission prevention, and extra confirmation above `₹2,000` payable.
- **Simulated Delivery Tracking:** Interactive Leaflet + React Leaflet + OpenStreetMap map with OSRM road routing (automatic curved deterministic fallback), 4-stage progress card, active polling that stops on `DELIVERED` / `CANCELLED`, and cancellation strictly limited to `PLACED` or `ACCEPTED`.
- **Authentication & User Isolation:** Argon2id password hashing, SHA-256 hashed opaque Bearer tokens, `POST /api/eval/token` for automated evaluation profiles, Next.js BFF `HttpOnly` cookie sessions with CSRF protection, and `404` responses on cross-user access.

---

## Architecture & Data Flow

```mermaid
flowchart LR
    U["User Browser (Desktop / Mobile)"] -->|"HTTPS + HttpOnly Cookie + CSRF"| BFF["Next.js 16 BFF Proxy (Vercel /api/bff/*)"]
    G["External MCP Client / Grader"] -->|"Bearer Token (Streamable HTTP)"| MCP["Twiggy MCP Server (/mcp)"]

    subgraph API["FastAPI ASGI Runtime (Render Docker, Python 3.12)"]
        BFF -->|"Authorization: Bearer"| REST["Commerce REST API (/api/*)"]
        REST --> ORCH["Agent Orchestrator + Confirmation Barrier"]
        ORCH -->|"In-Process Tool Calls"| EXEC["InProcessMCPToolExecutor"]
        MCP --> SVC["Shared Domain Services (Policy, Pricing, Auth, Cart, Orders, Routing)"]
        EXEC --> SVC
        REST --> SVC
        ORCH --> LLM["LLMProvider Interface (GeminiProvider / MockLLMProvider)"]
    end

    SVC --> DB[("Neon PostgreSQL Dev Branch (Prod) / SQLite (Local)")]
    LLM -.->|"google-genai"| GEM["Google Gemini API (gemini-3.5-flash-lite)"]
    SVC -.->|"Route geometry + fallback"| OSRM["OSRM Public Routing (OpenStreetMap)"]
```

**Request & Safety Data Flow:**
1. Browser actions hit the same-origin Next.js BFF (`/api/bff/*`), which attaches the `HttpOnly` `twiggy_session` Bearer token server-side — tokens never reach browser JavaScript.
2. REST routes, `/mcp` clients, and the AI orchestrator all invoke the same `backend/app/services/*` layer with zero duplicated business logic.
3. For chat-driven orders, `AgentOrchestrator` persists turns in `conversations`/`messages`, runs MCP tools in-process, stores `confirmation_token` strictly server-side, enters `AWAITING_CONFIRMATION`, and hard-blocks `place_order` until a subsequent turn explicitly confirms.

---

## Technology Stack

| Layer | Technologies |
|---|---|
| **Frontend** | Next.js `16.5.3` (App Router, Turbopack), React `19.3.1`, TypeScript, Tailwind CSS v4, Radix UI, Lucide React, Framer Motion, TanStack React Query v5, React Hook Form + Zod, Leaflet + React Leaflet |
| **Backend** | Python `3.12`, FastAPI `0.168.4`, Uvicorn `0.58.0`, SQLAlchemy `2.0.59` (async), Alembic `1.20.1`, Pydantic v2, Argon2id (`argon2-cffi`) |
| **Database** | SQLite (`aiosqlite`) locally; **Neon PostgreSQL 18.7** (`asyncpg==0.32.0`, TLS, `-pooler` PgBouncer statement-cache disabling) in deployed development environment |
| **MCP** | Official Python MCP SDK (`mcp==2.4.1`), Streamable HTTP mounted at `/mcp`, strict `additionalProperties: false` |
| **AI** | Google Gemini (`gemini-3.5-flash-lite` via `google-genai==3.12.0`), provider-independent `LLMProvider` protocol + deterministic `MockLLMProvider` |
| **Testing & Quality** | pytest, pytest-asyncio, Ruff, Vitest, React Testing Library, ESLint, custom `backend/eval/` harness |
| **Deployment** | **Vercel** (`frontend/`), **Render** (repo-root [Dockerfile](Dockerfile) + [render.yaml](render.yaml)), **Neon** (PostgreSQL dev branch) |

---

## API & MCP Overview

### Key REST Endpoints (`/api`)

| Group | Endpoints |
|---|---|
| Health & Eval | `GET /api/health`, `POST /api/eval/token` |
| Auth & Profile | `POST /api/auth/signup`, `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`, `PATCH /api/profile` |
| Addresses | `GET /api/addresses`, `POST /api/addresses`, `PATCH /api/addresses/{address_id}`, `DELETE /api/addresses/{address_id}` |
| Catalog | `GET /api/restaurants`, `GET /api/restaurants/{restaurant_id}`, `GET /api/restaurants/{restaurant_id}/menu`, `GET /api/dishes/{dish_id}` |
| Cart | `GET /api/cart`, `POST /api/cart/items`, `PATCH /api/cart/items/{item_id}`, `DELETE /api/cart/items/{item_id}` |
| Orders & Tracking | `POST /api/orders/preview`, `POST /api/orders`, `GET /api/orders`, `GET /api/orders/{order_id}`, `GET /api/orders/{order_id}/tracking`, `POST /api/orders/{order_id}/cancel` |
| Genie AI Agent | `POST /api/agent/chat`, `GET /api/agent/conversations`, `GET /api/agent/conversations/{conversation_id}`, `DELETE /api/agent/conversations/{conversation_id}` |

### Mounted MCP Tools (`/mcp`, Bearer Auth Required)

| # | Tool | Purpose |
|---:|---|---|
| 1 | `search_restaurants` | Filter open/city restaurants by cuisine, diet, price, ETA, rating, spice (`0–5`), and excluded allergens |
| 2 | `get_menu` | Retrieve restaurant menu with per-dish eligibility, payable estimate, and `untrusted_description` |
| 3 | `add_to_cart` | Validate availability, city match, single-restaurant rule, diet, allergens, and payable budget |
| 4 | `view_cart` | Return current user's cart items and authoritative payable breakdown |
| 5 | `preview_order` | Re-validate cart and mint a single-use, 10-minute confirmation ID & token |
| 6 | `place_order` | Atomically validate confirmation, policy, and high-value gate; create `PLACED` order |
| 7 | `track_order` | Return authenticated user's order status, timeline, cancellability, and ETA |
| 8 | `cancel_order` | Cancel strictly while status is `PLACED` or `ACCEPTED` (`409` otherwise) |

*(Cart quantity updates, item removal, and order history listing live on the REST API rather than MCP.)*

---

## Local Installation & Setup

### Prerequisites

- **Python 3.12**
- **Node.js 20+** and `npm`
- Git

### 1. Clone & Configure Environment

```powershell
git clone https://github.com/Wizard52007/twiggy-genie.git
cd twiggy-genie
Copy-Item .env.example .env
Copy-Item frontend/.env.local.example frontend/.env.local
```

### 2. Backend Setup (SQLite Default — No API Key Required for `mock`)

**Windows PowerShell:**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".\backend[dev]"
.\.venv\Scripts\alembic.exe -c backend/alembic.ini upgrade head
.\.venv\Scripts\python.exe backend/scripts/seed.py
.\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000
```

**Linux / macOS:**

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -e "./backend[dev]"
.venv/bin/alembic -c backend/alembic.ini upgrade head
.venv/bin/python backend/scripts/seed.py
.venv/bin/uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000
```

- Health check: `http://127.0.0.1:8000/api/health`
- OpenAPI docs: `http://127.0.0.1:8000/api/docs`
- MCP endpoint: `http://127.0.0.1:8000/mcp` (requires `Authorization: Bearer <TOKEN>`)

### 3. Frontend Setup

In a second terminal (while FastAPI is running on port `8000`):

```powershell
cd frontend
npm install
npm run dev
```

Open **`http://localhost:3000`**.

### Environment Variables

See full templates in [`.env.example`](.env.example) (backend) and [`frontend/.env.local.example`](frontend/.env.local.example) (frontend). Never commit real `.env` files or secrets.

| File | Key Variables | Purpose |
|---|---|---|
| `.env` | `DATABASE_URL` | Defaults to `sqlite+aiosqlite:///./twiggy_dev.db`; supports Neon `postgres://` / `postgresql://` / `postgresql+asyncpg://` (TLS + `-pooler` auto-handled) |
| `.env` | `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_TIMEOUT`, `DB_POOL_RECYCLE`, `DB_USE_NULL_POOL` | Configurable PostgreSQL connection pooling |
| `.env` | `LLM_PROVIDER`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_TIMEOUT_SECONDS`, `GEMINI_MAX_RETRIES` | `mock` (default) or `gemini` (`gemini-3.5-flash-lite`) |
| `.env` | `DELIVERY_FEE_INR`, `GST_RATE`, `GST_APPLIES_TO_DELIVERY_FEE`, `HIGH_VALUE_CONFIRM_THRESHOLD_INR` | Configurable prototype pricing assumptions (`₹20`, `5%`, `false`, `₹2,000`) |
| `.env` | `ENFORCE_OPEN_HOURS`, `ORDER_SIMULATOR_ENABLED`, `ORDER_STAGE_INTERVAL_SECONDS`, `OSRM_ENABLED` | Availability (`false` default), simulator timing, and simulated OSRM routing |
| `.env` | `CORS_ORIGINS`, `MCP_ALLOWED_HOSTS`, `MCP_ALLOWED_ORIGINS` | Explicit allowlists for deployed frontend/backend origins |
| `frontend/.env.local` | `BACKEND_API_URL`, `FORCE_SECURE_COOKIES` | Server-side BFF target URL and HTTPS cookie flag (`true` in production) |

---

## Testing & Evaluation Results

### Commands

**Backend & Evaluation Harness:**

```powershell
.\.venv\Scripts\ruff.exe check --config backend/pyproject.toml backend mcp_server
.\.venv\Scripts\ruff.exe format --check --config backend/pyproject.toml backend mcp_server
.\.venv\Scripts\pytest.exe -c backend/pyproject.toml backend/tests -v
.\.venv\Scripts\python.exe backend/eval/run_eval.py --provider mock --suite core_and_extra
.\.venv\Scripts\python.exe backend/eval/run_eval.py --provider mock --suite original
.\.venv\Scripts\python.exe backend/eval/run_eval.py --provider gemini --suite gemini_subset --max-gemini-requests 20
```

**Frontend:**

```powershell
cd frontend
npm run typecheck
npm run lint
npm run test
npm run build
```

### Measured Results (Verified 2026-12-27)

| Suite | Result | Details |
|---|---|---|
| **Backend Unit / Integration / MCP / PG Compat** | **`102 passed`** | Ruff lint & format clean across `94` files; includes M0–M6.5 tests and 7 non-food refusal regression tests |
| **Frontend Vitest / TypeScript / ESLint / Build** | **`17 passed`** | `tsc --noEmit`, `eslint .`, Vitest (`3` files, `17/17`), and `next build` (`30` routes) all exit `0` |
| **Core + Adversarial Eval (`MockLLM`, 57 cases)** | **`57/57` (`100.0%`) — `PASS`** | `100%` intent / tool / arg / workflow / response accuracy; `0` hallucinations; `0` critical safety violations (`core_40.json` + `extra_adversarial.json`, isolated temp SQLite) |
| **Original Intents Benchmark (`MockLLM`, `data/raw/intents.json`)** | **`40/40` (`100.0%`) — `PASS`** | Reported separately from `core_and_extra`; `0` hallucinations; `0` critical safety violations |
| **Gemini Eval Subset (`gemini-3.5-flash-lite`, cap `20`)** | **`2/5` passed — `BASELINE_INCONCLUSIVE_QUOTA_LIMITED`** | `GEM-01` & `GEM-02` (incl. `"Looks good"` blocked) passed; `3/5` hit upstream `429 QUOTA_EXHAUSTED` (`19/20` requests used, `74,955` tokens, `0` retries, `0` silent fallback, `0` critical violations). **Inconclusive — does not establish overall Gemini reliability.** |
| **Neon PostgreSQL Dev Branch Parity (M6)** | **Live Verified** | Migrations `0001`–`0003`, double-seed idempotency (`120`/`3,000`), direct & pooled connectivity, live A–H tests (incl. all 8 MCP tools, Gemini confirmation barrier, Uvicorn restart persistence), and scoped cleanup back to `120`/`3,000` |

*(Generated JSON/Markdown eval reports are written locally to `backend/eval/reports/`, which is gitignored.)*

---

## AI Usage Log

- **Production LLM:** Google **`gemini-3.5-flash-lite`** via the official `google-genai==3.12.0` SDK — lazy-imported, asynchronous native function calling derived directly from live M3 MCP tool schemas, `automatic_function_calling` disabled, Gemini 3.x `thought_signature` preserved across tool rounds, bounded retries, structured error handling, and **no silent fallback to mock**.
- **Deterministic Test Provider:** `MockLLMProvider` (`LLM_PROVIDER=mock`) implements the same `LLMProvider` protocol for offline development, CI, and repeatable evaluation without API spend (incl. minimal non-food unsupported-request refusal).
- **MCP Tool Orchestration:** `AgentOrchestrator` calls the 8 registered M3 MCP tools strictly in-process through `mcp_server/executor.py` (`InProcessMCPToolExecutor`), enforcing the authenticated user context and Python-side confirmation barrier on every turn.

---

## Security Measures

- **Credential & Token Hygiene:** Argon2id password hashing; 256-bit CSPRNG Bearer tokens stored strictly as SHA-256 hashes; no secrets in client bundles or Git history; `backend/eval/reports/`, `.env*`, and `*.db*` gitignored.
- **BFF Session & CSRF Hardening:** `HttpOnly`, `SameSite=Lax`, `Secure` (HTTPS) session cookie (`twiggy_session`), constant-time double-submit CSRF (`twiggy_csrf` + `X-CSRF-Token`), same-origin `Origin`/`Host` check, and `HttpOnly`-sealed preview confirmation token (`twiggy_confirm_ctx`).
- **Prompt-Injection Defense:** All `8` verified prompt-injection payloads in `data/raw/restaurants.json` (`R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`) are preserved untouched in the DB, isolated inside `untrusted_description`, excluded from system instructions, and neutralized by `additionalProperties: false` tool schemas (no `user_id` or free-text address overrides) plus server-side confirmation checks.
- **Authorization & Isolation:** Every cart, address, conversation, order, and tracking query is strictly scoped to the authenticated user (`404` on cross-user access).
- **Immutable Dataset:** `data/raw/` is never modified; verified via SHA-256 across milestones.

---

## Current Limitations

- **Simulated delivery tracking:** Rider positions are interpolated along an OSRM OpenStreetMap route (or deterministic curved fallback) by the background simulator — **not real GPS tracking**.
- **Prototype catalog & pricing:** No live restaurant POS, payment gateway, or courier integrations. Delivery fee (`₹20`) and GST (`5%`) are configurable simulation constants.
- **Gemini free-tier quota:** Upstream `429 QUOTA_EXHAUSTED` limited the initial M6.5 Gemini eval run (`BASELINE_INCONCLUSIVE_QUOTA_LIMITED`) and can throttle bursty chat usage on free-tier keys.
- **Render free-tier cold starts:** Idle backend instances sleep and take ~30–50s to wake on the first request.
- **Evaluation mappings & scope:** `UserProfile.diet` supports `veg`, `jain`, `eggetarian`, and `nonveg` (no native `vegan` enum; vegan eval cases map to `veg` + `["dairy", "egg"]` exclusions). `ENFORCE_OPEN_HOURS=false` by default to prevent IST time-window surprises during evaluation.
- **Neon dev branch in use:** Deployment currently uses the Neon PostgreSQL development branch; promotion to a dedicated production branch remains pending.

---

## Live Walkthrough & Routes

Try the deployed application directly at **[https://twiggy-genie-delta-navy.vercel.app](https://twiggy-genie-delta-navy.vercel.app)** *(desktop & mobile responsive)*:

| Route | View |
|---|---|
| `/signup` · `/login` | Account registration & secure `HttpOnly` cookie login |
| `/` | Genie conversational chat, conversation history, tool traces & inline order confirmation |
| `/explore` | Restaurant & menu browser with diet, allergen, spice (`0–5`), and price filtering |
| `/orders` | Order history, cancellation (`PLACED`/`ACCEPTED`), and simulated live tracking map |
| `/profile` | Dietary preference, allergen exclusions, city, budget & delivery address management |

*(No standalone screenshots are committed in the repository yet to avoid bundling extra binary assets before submission; please explore the live Vercel app above.)*

---

## Future Roadmap

- Re-run a tightened, restaurant-targeted Gemini evaluation subset once API quota resets (keeping the hard `20`-request cap and safety assertions).
- Promote database traffic to a dedicated Neon PostgreSQL production branch and add automated CI/CD checks.
- Add native `vegan` dietary classification and optional MCP tools for cart item updates, removal, and order history.
- Move order simulation and rate limiting to a dedicated worker + Redis store for horizontal scaling and zero cold-start delays.
- Add streaming SSE chat responses and integrate real partner APIs (restaurant POS, payments, and live courier telemetry).
