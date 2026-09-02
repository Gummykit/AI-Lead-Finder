# AI Local Opportunity Finder — Technical Design

Status: Draft for review
Scope: Translates `AI_Local_Opportunity_Finder_Product_Blueprint.docx` into a concrete
architecture. Primary target is Roadmap Milestone 1 (Discovery), with the data model and
interfaces shaped so Milestones 2–3 (Intelligence, Research + CRM) don't require schema
rework.

Decisions locked for this draft:
- LLM: Claude (Anthropic), via a provider-agnostic agent interface (LangGraph-friendly, not
  Claude-locked at the type level)
- Discovery sources: Google Places API, Yelp Fusion API, generic web search (Tavily) behind a
  common `DiscoverySource` adapter interface — exact source selection per mission is runtime
  config, not hardcoded
- Auth: basic email/password login from day one (JWT-based), single organization/tenant per
  deployment for now, but `users` exists so `lead_owner` is real

---

## 1. System Overview

```
┌─────────────┐      ┌──────────────────┐      ┌────────────────────────┐
│   React     │◄────►│  FastAPI backend  │◄────►│  PostgreSQL            │
│   frontend  │ REST │  (sync API layer) │      │  (leads, missions,     │
└─────────────┘      └─────────┬─────────┘      │   events, crm, users)  │
                                │                └────────────────────────┘
                                │ enqueue
                                ▼
                      ┌──────────────────┐
                      │ Celery workers    │
                      │ (agent pipeline)  │───► Redis (broker + result backend)
                      └─────────┬─────────┘
                                │
              ┌─────────────────┼─────────────────┐
              ▼                 ▼                 ▼
     Discovery Sources     Claude API        (future) vector store
     (Places/Yelp/Tavily)  (agent calls)      for "Find Similar"
```

Why async/Celery instead of handling discovery synchronously in the request: a mission run
fans out to multiple external APIs and multiple LLM calls per candidate lead — this is
seconds-to-minutes of work, not a request/response cycle. The frontend polls (or later,
subscribes via WebSocket) for mission run status.

---

## 2. Core Data Model

### 2.1 Entity overview

- `users` — login + lead ownership
- `missions` — a saved search definition (location, radius, category, objective, filters)
- `mission_runs` — one execution of a mission (status, timestamps, source stats)
- `leads` — a discovered organization/business (the core entity)
- `lead_sources` — raw provenance records per lead (which source, what raw payload, when)
- `lead_scores` — versioned scoring records (score + factor breakdown + reasoning)
- `events` — event-type leads with event-specific fields (extends `leads` via join)
- `crm_status_history` — status transitions + notes, append-only
- `outreach_drafts` — generated outreach text pending human approval
- `research_notes` — AI research summaries per lead

### 2.2 Schema (PostgreSQL)

```sql
-- USERS -----------------------------------------------------------------
CREATE TABLE users (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email           TEXT UNIQUE NOT NULL,
    password_hash   TEXT NOT NULL,
    display_name    TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- MISSIONS ----------------------------------------------------------------
-- A saved/repeatable search definition. First run happens immediately;
-- Milestone 5 reuses this table for recurring/persistent missions.
CREATE TABLE missions (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id        UUID NOT NULL REFERENCES users(id),
    name            TEXT,                          -- optional label, e.g. "Ssaye vendors - Charlotte"
    location_text   TEXT NOT NULL,                  -- raw user input, e.g. "Charlotte, NC"
    location_lat    DOUBLE PRECISION,                -- geocoded
    location_lng    DOUBLE PRECISION,
    radius_miles    NUMERIC NOT NULL,
    lead_type       TEXT NOT NULL CHECK (lead_type IN ('vendor','organization','event')),
    objective_text  TEXT NOT NULL,                   -- natural-language mission/objective
    filters         JSONB NOT NULL DEFAULT '{}',      -- industry, org size, products, min_score, date_range...
    is_recurring    BOOLEAN NOT NULL DEFAULT false,   -- Milestone 5
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- MISSION RUNS --------------------------------------------------------------
CREATE TABLE mission_runs (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    mission_id      UUID NOT NULL REFERENCES missions(id),
    status          TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending','planning','discovering','extracting',
                                           'deduplicating','qualifying','scoring','completed','failed')),
    search_strategies JSONB,                          -- output of Search Planner Agent
    error_message   TEXT,
    started_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at    TIMESTAMPTZ,
    stats           JSONB NOT NULL DEFAULT '{}'        -- {raw_results, after_dedup, qualified, sources_used}
);

-- LEADS ---------------------------------------------------------------------
CREATE TABLE leads (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    mission_run_id      UUID NOT NULL REFERENCES mission_runs(id),
    canonical_lead_id   UUID REFERENCES leads(id),     -- set when this row was merged into another as a dup
    org_name            TEXT NOT NULL,
    org_type            TEXT,                            -- vendor, organization, event, supplier, etc.
    description         TEXT,
    industry_category   TEXT,
    products_services    TEXT[],
    address              TEXT,
    lat                  DOUBLE PRECISION,
    lng                  DOUBLE PRECISION,
    distance_miles       NUMERIC,                         -- computed relative to mission location
    website              TEXT,
    business_email       TEXT,
    business_phone       TEXT,
    rating               NUMERIC,                           -- real Google Places star rating (0-5), added in migration 0002; null for mock/Tavily-sourced leads
    rating_count         INTEGER,                            -- Places review count, added in migration 0002
    relationship_type    TEXT,                             -- vendor/partner/customer/supplier/competitor
    recommended_action   TEXT,                             -- contact/attend/research_further/partner/monitor/deprioritize
    qualification_status TEXT NOT NULL DEFAULT 'pending'
                            CHECK (qualification_status IN ('pending','qualified','rejected')),
    disqualify_reason    TEXT,
    is_duplicate          BOOLEAN NOT NULL DEFAULT false,
    discovered_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_updated          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_leads_mission_run ON leads(mission_run_id);
CREATE INDEX idx_leads_org_name_trgm ON leads USING gin (org_name gin_trgm_ops); -- dedup fuzzy match
CREATE INDEX idx_leads_geo ON leads (lat, lng);

-- Provenance: every raw hit that contributed to a lead (pre- and post-dedup)
CREATE TABLE lead_sources (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    lead_id       UUID NOT NULL REFERENCES leads(id),
    source_name   TEXT NOT NULL,              -- 'google_places' | 'yelp' | 'tavily' | ...
    source_url    TEXT,
    external_id   TEXT,                        -- source's own record id, for re-fetch/audit
    raw_payload   JSONB NOT NULL,
    fetched_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- SCORING ---------------------------------------------------------------------
-- Versioned: re-scoring (e.g. after research) inserts a new row rather than
-- overwriting, so score history / "why did this change" is inspectable.
CREATE TABLE lead_scores (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    lead_id         UUID NOT NULL REFERENCES leads(id),
    total_score     NUMERIC NOT NULL CHECK (total_score BETWEEN 0 AND 100),
    factor_breakdown JSONB NOT NULL,            -- {"product_category_fit": {"weight":25,"raw":0.8,"points":20,"reason":"..."}, ...}
    ai_reasoning     TEXT NOT NULL,              -- human-readable explanation
    scoring_model    TEXT NOT NULL,              -- model/version used, for reproducibility
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_lead_scores_lead ON lead_scores(lead_id, created_at DESC);

-- EVENTS (extends leads where org_type = 'event') -----------------------------
CREATE TABLE event_details (
    lead_id         UUID PRIMARY KEY REFERENCES leads(id),
    event_name      TEXT NOT NULL,
    event_datetime  TIMESTAMPTZ,
    venue           TEXT,
    organizer       TEXT,
    event_category  TEXT,
    audience_info   TEXT,
    source_link     TEXT
);

-- RESEARCH ----------------------------------------------------------------------
CREATE TABLE research_notes (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    lead_id         UUID NOT NULL REFERENCES leads(id),
    overview         TEXT,
    business_model   TEXT,
    geographic_coverage TEXT,
    potential_relationship TEXT,
    evidence         JSONB,                    -- [{"claim": "...", "source_url": "...", "confidence": "high|medium|low"}]
    suggested_pitch   TEXT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- OUTREACH ------------------------------------------------------------------------
CREATE TABLE outreach_drafts (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    lead_id         UUID NOT NULL REFERENCES leads(id),
    channel         TEXT NOT NULL,               -- email | contact_form | phone_script
    draft_text      TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'draft'
                        CHECK (status IN ('draft','approved','sent','rejected')),
    approved_by     UUID REFERENCES users(id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    sent_at         TIMESTAMPTZ
);

-- CRM -------------------------------------------------------------------------------
CREATE TABLE crm_lead_state (
    lead_id         UUID PRIMARY KEY REFERENCES leads(id),
    owner_id        UUID REFERENCES users(id),
    status          TEXT NOT NULL DEFAULT 'discovered'
                        CHECK (status IN ('discovered','qualified','saved','contacted',
                                           'responded','interested','negotiating','onboarded','dead')),
    next_action      TEXT,
    follow_up_at     TIMESTAMPTZ,
    last_contact_at  TIMESTAMPTZ,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE crm_status_history (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    lead_id         UUID NOT NULL REFERENCES leads(id),
    from_status      TEXT,
    to_status        TEXT NOT NULL,
    note             TEXT,
    changed_by       UUID REFERENCES users(id),
    changed_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

Notes:
- `leads.canonical_lead_id` implements dedup as a self-referencing merge pointer rather than
  deleting rows — duplicate detections stay auditable, and `lead_sources` on a duplicate row
  still tells you which sources agreed.
- A lead is only "saved" into the CRM pipeline when a `crm_lead_state` row exists — discovery
  and qualification happen for all results, but CRM tracking starts on user action, matching
  the blueprint's `Discovered → Qualified → Saved → ...` flow.
- `filters` and `factor_breakdown` are JSONB because the blueprint explicitly treats both as
  evolving/illustrative (Section 7.1 "optional filters", Section 8 "illustrative initial
  model") — locking them into columns now would force a migration on the first scoring tweak.

---

## 3. Agent Pipeline (Milestone 1 scope in bold; rest stubbed for later)

Matches blueprint Section 9, implemented as a LangGraph state machine run inside a Celery task
per `mission_run`.

| Agent | Milestone | Input | Output |
|---|---|---|---|
| **Search Planner** | **1** | mission (location, radius, lead_type, objective, filters) | list of `SearchStrategy` {source, query, category filters} |
| **Discovery** | **1** | search strategies | raw hits per `DiscoverySource` adapter |
| **Lead Extraction** | **1** | raw hits | normalized `Lead` records (pre-insert) |
| Deduplication | 2 | normalized leads for a mission_run | merge graph → `canonical_lead_id` assignments |
| Qualification | 2 | deduped leads + objective | qualified/rejected + reason |
| Opportunity Scoring | 2 | qualified lead | `lead_scores` row |
| Research | 3 | single lead (on demand) | `research_notes` row |
| Recommendation | 3 | lead + score + research | `recommended_action` |
| Outreach | 4 | lead + research | `outreach_drafts` row (status=draft) |
| CRM | 3 | user action | `crm_status_history` + `crm_lead_state` update |

### 3.1 Provider-agnostic agent interface

```python
# backend/app/agents/base.py
from typing import Protocol, TypeVar

TIn = TypeVar("TIn")
TOut = TypeVar("TOut")

class Agent(Protocol[TIn, TOut]):
    name: str

    async def run(self, input: TIn, *, context: "AgentContext") -> TOut: ...

class AgentContext:
    """Carries the LLM client, mission_run_id, and a callback for
    structured logging of prompts/outputs (needed for the 'evidence-backed
    AI' and score explainability requirements)."""
    llm: "LLMClient"
    mission_run_id: str
    trace: "TraceLogger"
```

`LLMClient` wraps the Anthropic SDK behind a minimal interface (`complete(prompt, schema) ->
dict`, using tool-use/structured output for reliable JSON), so swapping providers later means
implementing one class, not touching agent logic.

### 3.2 Discovery source adapter interface

```python
# backend/app/discovery/base.py
class DiscoverySource(Protocol):
    name: str  # 'google_places' | 'yelp' | 'tavily'

    async def search(self, strategy: SearchStrategy) -> list[RawHit]: ...

class RawHit(TypedDict):
    source_name: str
    external_id: str | None
    source_url: str | None
    raw_payload: dict  # untouched source response, stored in lead_sources
```

Milestone 1 ships adapters for `GooglePlacesSource`, `YelpSource`, `TavilySource`. The Search
Planner Agent decides which sources to query per strategy (e.g. Tavily for
organizations/associations without map presence, Places/Yelp for physical vendors) — source
selection logic lives in the planner's prompt/config, not hardcoded per lead_type, so adding a
4th source later doesn't touch the planner's control flow.

---

## 4. API Contract (FastAPI)

Auth: JWT bearer token, obtained via `POST /auth/login`. All routes below require it unless noted.

```
POST   /auth/register                  {email, password, display_name} -> {user, token}
POST   /auth/login                     {email, password} -> {token}
GET    /auth/me                        -> {id, email, display_name}  (added: frontend needs the
                                        logged-in user's identity after a token-only login response)

POST   /missions                       create + immediately trigger first run
       body: {name?, location_text, radius_miles, lead_type, objective_text, filters?}
       -> {mission, mission_run_id}

GET    /missions                       list current user's missions
GET    /missions/{id}                  mission detail + run history
POST   /missions/{id}/runs             re-run an existing mission -> {mission_run_id}

GET    /mission-runs/{id}              status + stats (for polling)
GET    /mission-runs/{id}/leads        paginated, filterable (min_score, org_type, status)
                                        -> [LeadSummary]

GET    /leads/{id}                     full lead detail incl. latest score + research
GET    /leads/{id}/sources             provenance records
POST   /leads/{id}/research            trigger Research Agent (Milestone 3) -> research_notes
POST   /leads/{id}/find-similar        trigger Find Similar (Milestone 3+)
POST   /leads/{id}/outreach            generate outreach draft (Milestone 4)

POST   /leads/{id}/crm/save            create crm_lead_state (status=saved)
PATCH  /leads/{id}/crm                 update status/notes/next_action/follow_up_at
GET    /leads/{id}/crm/history         status history

GET    /crm/pipeline                   all saved leads grouped by status (Kanban view)
```

`LeadSummary` (for results screen, matches blueprint 7.2):
```json
{
  "id": "...", "org_name": "...", "org_type": "vendor", "distance_miles": 12.4,
  "category": "...", "description": "...", "score": 87,
  "score_reasons": ["Strong product/category fit", "Active online presence"],
  "contact": {"website": "...", "email": "...", "phone": "..."},
  "sources": ["google_places", "tavily"],
  "recommended_action": "contact",
  "crm_status": null,
  "rating": 4.5, "rating_count": 128
}
```
`rating`/`rating_count` are the business's real public rating from Google Places (0-5 stars,
review count) — distinct from `score`, which is the AI-generated opportunity fit (0-100). Both
are `null` for mock-sourced or Tavily-sourced (event) leads, since neither provides a rating.

### 4.1 Mission run status polling

Frontend polls `GET /mission-runs/{id}` every 2s while `status` is not terminal
(`completed`/`failed`). Milestone 1 does not need WebSockets — mission runs at this scope are
expected to finish in well under a minute. Revisit if Milestone 2's qualification/scoring
step pushes runs past ~30s consistently.

---

## 5. Frontend Structure (React)

```
frontend/src/
  pages/
    MissionForm.tsx       -- 7.1 Mission Screen
    ResultsDashboard.tsx  -- 7.2 Results Screen (table/cards, sortable by score)
    LeadDetail.tsx         -- 7.3 Lead Research Screen
    CrmPipeline.tsx         -- Kanban board over crm_lead_state
  api/client.ts             -- typed fetch wrapper, JWT attach, polling hook
  hooks/useMissionRun.ts    -- polling hook for run status
```

No state management library needed at this scope — React Query (or equivalent fetch-cache
hook) covers polling + caching for Milestone 1–3. Reassess if the CRM Kanban (Milestone 3)
needs optimistic drag-and-drop updates.

---

## 6. Milestone 1 cut line

Everything above is designed for the full blueprint, but Milestone 1 build order is:

1. `users`, `missions`, `mission_runs`, `leads`, `lead_sources` tables + migrations
2. `DiscoverySource` adapters: Google Places, Yelp, Tavily
3. Search Planner Agent (LLM call → `SearchStrategy[]`)
4. Discovery step (fan out adapters per strategy, store `RawHit`)
5. Lead Extraction Agent (normalize `RawHit` → `leads` insert, geocode + distance calc)
6. `POST /missions`, `GET /mission-runs/{id}`, `GET /mission-runs/{id}/leads`
7. `MissionForm` + `ResultsDashboard` (score/CRM columns present but empty/disabled until M2)

Explicitly deferred past Milestone 1: deduplication, qualification, scoring, research, CRM
writes, outreach — the tables exist so M1 doesn't require a migration to add them, but no
agent populates them yet.

---

## 7. Open questions for implementation time

- Geocoding provider for `location_text` → lat/lng is still the mock lookup table
  (`app/mock_data/geocode.py`) — Google Geocoding API is the natural pick given Places is
  already in use, but hasn't been wired up. Missions against unlisted cities fall back to a
  jittered fake coordinate, which affects distance accuracy for Places/Tavily results too
  (the search itself is real; the mission's own center point may not be).
- **Update:** Google Places (`GOOGLE_PLACES_API_KEY`) is now live for vendor and organization
  discovery — real businesses, real coordinates/address/phone/website/rating, no email (not
  provided by Places). Tavily (`TAVILY_API_KEY`) is live for event discovery — real web search
  results, no coordinates/phone/email. Both fall back to the mock generator per-strategy on
  API failure or missing key. Yelp remains unintegrated (Places covers vendor/org needs well
  enough that Yelp wasn't necessary yet).
- Whether `mission_runs.stats` needs per-source breakdown for the "Source quality and
  conversion" analytics metric (Section 21) — leaning yes, cheap to add now via JSONB.
