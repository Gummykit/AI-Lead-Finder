# AI Local Opportunity Finder

AI-powered local opportunity discovery and lead-intelligence platform. See
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full schema, API contract, and agent
design.

## What's mocked vs. real

- **Real**: Postgres persistence, JWT auth, background async processing (FastAPI
  `BackgroundTasks`, in-process — see "Deploying (Render)" below for why), all CRUD/CRM
  endpoints, the full mission-run state machine.
- **Real discovery, when API keys are configured**:
  - **Vendors & organizations** → [Google Places API](https://developers.google.com/maps/documentation/places/web-service)
    (`backend/app/discovery/google_places_source.py`), triggered by `GOOGLE_PLACES_API_KEY`.
    Real businesses with real coordinates, address, phone, website, and rating — distance is
    computed from the actual returned lat/lng, not fabricated. No email is available from
    Places, so it's left `null`.
  - **Events** → [Tavily Search API](https://tavily.com) (`backend/app/discovery/tavily_source.py`),
    triggered by `TAVILY_API_KEY`. Real web search results (real event names, URLs,
    descriptions). Tavily doesn't return coordinates/phone/email, so those stay `null` rather
    than fabricated.
  - If an API call fails, that search strategy falls back to the mock generator rather than
    failing the whole mission. Without the relevant key configured, that lead type stays
    fully mocked.
- **Still mocked**: everything the pipeline does downstream of discovery — Search Planner
  (query generation), Deduplication, Qualification, Scoring, Research, Outreach — runs against
  seeded generator functions rather than real Claude calls, even when discovery itself is
  live. See `backend/app/mock_data/`. Every discovery source (mock or real) implements the
  same `DiscoverySource` protocol interface from `docs/ARCHITECTURE.md`, so adding another
  real integration later is a class swap, not a rewrite.

Set `GOOGLE_PLACES_API_KEY` and/or `TAVILY_API_KEY` in `backend/.env` (or the
`docker-compose.yml` backend environment) to enable real discovery. Leave either blank to
keep that lead type mocked.

## Running locally

```bash
cp .env.example .env
docker compose up
```

This starts Postgres, the FastAPI backend (with migrations applied automatically on boot),
and the Vite dev server. Mission processing runs as an in-process FastAPI background task —
no separate worker container.

- Frontend: http://localhost:5173
- Backend API docs (Swagger UI): http://localhost:8000/docs

Register an account, submit a mission from the home screen, and watch it move through
discovery to a scored, qualified lead list — then save leads to the CRM pipeline.

## Deploying (Render)

`render.yaml` is a Render Blueprint that provisions the whole stack — the backend as a web
service, managed Postgres, and the frontend as a static site — from one file, using only
Render's free tier (no card on file, ever).

There's no separate background-worker service: Render's free plan doesn't offer background
workers at all (only web services and static sites), so mission processing runs as a FastAPI
`BackgroundTasks` call inside the same web service process instead of a separate Celery
worker. See "No Celery/Redis — why" below for what this trades off.

1. Push this repo to GitHub.
2. On [Render](https://render.com), New → Blueprint → connect the repo → Render reads
   `render.yaml` and shows the services it will create (`leadfinder-db`, `leadfinder-backend`,
   `leadfinder-frontend`).
3. Before the first deploy completes successfully, set the `sync: false` env vars in the
   Render dashboard for `leadfinder-backend`: `GOOGLE_PLACES_API_KEY`, `TAVILY_API_KEY`,
   `RESEND_API_KEY`, `RESEND_FROM_ADDRESS`. `DATABASE_URL`, `SYNC_DATABASE_URL`, and
   `JWT_SECRET` are wired up automatically from the managed database.
4. `RESEND_FROM_ADDRESS` should be a real address on a domain you've verified in Resend
   (resend.com/domains) — the default `onboarding@resend.dev` test address only delivers to
   the Resend account owner's own inbox. Moot for now: bulk-send is disabled in the UI
   (`BULK_SEND_ENABLED = false` in `frontend/src/pages/CrmPipeline.tsx`) until this is set.
5. The frontend and backend URLs in `render.yaml` (`leadfinder-frontend`/`leadfinder-backend`
   `.onrender.com`) assume you keep the default service names from the blueprint — if you
   rename either service in Render, update `CORS_ORIGINS` on the backend and `VITE_API_URL`
   on the frontend to match.

`config.py` accepts either a driver-specific database URL (`postgresql+asyncpg://...`,
matching local `.env`) or a bare `postgresql://...` URL (what Render's managed Postgres
provides) — it derives the async/sync driver variants automatically when given a bare URL, so
`DATABASE_URL` and `SYNC_DATABASE_URL` can both point at the same Render connection string.

### No Celery/Redis — why

Render's free tier doesn't support background-worker services, and every other free-tier
option checked (Fly.io, Railway, Oracle Cloud) either has no durable free plan anymore or
requires a card on file. So the app runs entirely inside one free web service: `POST
/missions` kicks off `run_mission()` via `BackgroundTasks.add_task(...)` instead of
`celery_app.task(...).delay(...)`. `run_mission()` itself is unchanged — same function, same
sync DB session, same staged-status writes the frontend polls.

The real tradeoff: Render's free web service spins down after 15 minutes idle. A mission
triggered right as the service is about to sleep could be interrupted, and there's no
always-on worker to keep processing while the app is asleep — the next request just wakes it
back up. Worth knowing, not a bug.

## Notes on the SQLAlchemy session split

The backend uses an async SQLAlchemy engine/session (`asyncpg`) for FastAPI request handlers,
and a separate sync engine/session (`psycopg2`) for Alembic and the mission-run background
task. This is a deliberate pragmatic choice: `BackgroundTasks` callables run in FastAPI's
thread pool, not the event loop, so the mission pipeline doesn't need async DB access — and
mixing async SQLAlchemy into that code path would add complexity with no benefit here.
