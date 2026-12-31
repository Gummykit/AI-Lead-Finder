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
  - **Contact emails** → looked up separately, in the background, once a search has finished
    (`backend/app/tasks/contact_tasks.py`). Each real, qualified organization's own website is
    read for published addresses; if it lists none and `TAVILY_API_KEY` is set, one web search
    is made for that organization (at most 40 per search run) and only addresses on the
    organization's own domain are kept. Every address is stored with the page it was found on.
    Nothing is guessed, and organizations without a website of their own get no address.
  - If a live search call fails, that search is skipped and counted in the run's
    `failed_searches` stat; if every search fails, the run fails. Mock results are never mixed
    into a live run. Without the relevant key configured, that lead type stays fully mocked,
    and every mock lead is flagged `is_mock` (shown as "Demo data") and blocked from outreach.
- **Real outreach drafting, when a model key is configured** (`backend/app/outreach/`,
  `backend/app/llm/`): for a saved vendor or organization lead, "Prepare outreach" reads up to
  five pages of the organization's own website, picks a contact address that is literally
  published there (never guessed), researches the organization with an LLM, and drafts a first
  email plus two follow-ups. Every research claim must carry a quote found on a fetched page,
  and drafts are checked for placeholders, links, length and unsupported claims. Enter sender
  details under Settings first.
- **Approving and sending**: drafts are reviewed on the Outreach page, where you can edit,
  approve or reject them. An approved first email is sent from your own mailbox, with
  follow-ups about three and eight days later in the same conversation. See "Sending outreach
  email" below.
- **Replies**: the mailbox is read for answers before every send run. A reply stops the
  sequence, a bounce or a request to stop also blocks the address, and an out-of-office only
  delays the next follow-up. Replies appear on the Inbox page, where you write and send the
  answer yourself. See "Follow-ups and replies" below.
- **Still mocked**: Search Planner (query generation), Deduplication, Qualification and
  Scoring run against seeded generator functions rather than model calls, even when discovery
  itself is live, and the research shown before outreach is prepared is a template. See
  `backend/app/mock_data/`. Every discovery source (mock or real) implements the same
  `DiscoverySource` protocol interface from `docs/ARCHITECTURE.md`, so adding another real
  integration later is a class swap, not a rewrite.

Set `GOOGLE_PLACES_API_KEY` and/or `TAVILY_API_KEY` in `backend/.env` (or the
`docker-compose.yml` backend environment) to enable real discovery. Leave either blank to
keep that lead type mocked.

### The AI model

The outreach agent talks to any OpenAI-compatible chat endpoint, chosen by settings alone:

```
LLM_PROVIDER=gemini          # gemini | groq | openrouter | ollama, or set LLM_BASE_URL
LLM_MODEL=gemini-3.8-flash
GEMINI_API_KEY=...           # LLM_API_KEY for the other providers
```

A Gemini key from [aistudio.google.com](https://aistudio.google.com) has a free tier. On that
tier Google may use prompts to improve its products and reviewers may read them, so it suits
drafting (public website text plus your own sender details) but not reading replies from real
people; that part is behind its own switch, `REPLY_AI_ENABLED`, and is off by default. Each
lead takes three model calls, or five when the first draft needs a rewrite.

### Sending outreach email

Email goes out over SMTP from a mailbox each user connects under Settings, using an **app
password** (for Gmail: turn on 2-Step Verification, then Security → App passwords). The
password is stored encrypted with `MAILBOX_SECRET_KEY`.

```
OUTREACH_SENDING_ENABLED=false   # master switch; nothing is sent while false
MAILBOX_SECRET_KEY=...           # long random string
PUBLIC_API_URL=...               # backend address, for unsubscribe links (automatic on Render)
OUTREACH_RUN_TOKEN=...           # for the scheduled send run
```

Rules checked in code immediately before every send (`backend/app/outreach/sending.py`):

- Only text you approved is sent. Editing an approved email returns it to review.
- Demo (mock) leads are never emailed.
- Addresses and domains on the do-not-contact list are never emailed. Unsubscribes and
  refused addresses are added automatically and can't be removed.
- A daily limit per mailbox (10 by default), on weekdays from 9am to 5pm in the mailbox's
  time zone.
- Each email is locked before the mail server is contacted, so repeated or overlapping runs
  never send it twice. If the connection breaks mid-send, the email is held as "needs your
  check" and is not retried until you say whether it arrived.
- A pause switch per mailbox, and the server-wide switch above.

Every email carries the sender's postal address, a reply-to-opt-out line and an unsubscribe
link (`/u/<token>` on the backend, which asks for confirmation before acting).

### Outlook mailboxes

Microsoft no longer accepts a password or app password for sending or reading mail, so an
Outlook, Hotmail or Live mailbox is connected with "Connect with Microsoft" in Settings. The
user signs in at Microsoft and allows this app to send mail and read mail; the app stores the
resulting refresh token encrypted, in place of a password, and uses it to sign in to the same
SMTP and IMAP servers with a short-lived token (`backend/app/outreach/microsoft.py`).

This needs a one-time app registration, which is free:

1. In the [Azure portal](https://portal.azure.com), open **App registrations** → **New
   registration**. Supported account types: **Any Entra ID tenant + personal Microsoft
   accounts** (or **Personal Microsoft accounts only** if no work account will ever connect).
2. Redirect URI: platform **Web**, address `<backend address>/oauth/microsoft/callback`
   (for local use, `http://localhost:8000/oauth/microsoft/callback`).
3. Copy the **Application (client) ID** into `MICROSOFT_CLIENT_ID`.
4. Under **Certificates & secrets**, create a client secret and copy its **Value** into
   `MICROSOFT_CLIENT_SECRET`. It expires (two years at most); create a new one before then.

Set `MICROSOFT_TENANT=common` for the first account type and `consumers` for the second.
An address at an organization's own domain is a work account: its Microsoft 365 admin must
have "Authenticated SMTP" and "IMAP" switched on for that mailbox (admin center → the user →
Mail → Manage email apps), and may need to approve the app once. Locally,
`PUBLIC_API_URL=http://localhost:8000` must also be set. Outlook's servers replace an email's
Message-ID with their own; the app records the one they report so follow-ups still land in the
same conversation.

### Follow-ups and replies

Replies are read over IMAP (port 993) with the same app password, from the inbox server saved
with the mailbox (worked out automatically for Gmail and Outlook). The inbox is opened
read-only: nothing is marked as read, moved or deleted. Only a few header fields of recent
messages are fetched, and a message is downloaded and stored only when it answers one of the
emails this app sent (`backend/app/outreach/inbox.py`, `backend/app/tasks/reply_tasks.py`).

What an incoming message does is decided in code, before any model sees it:

- **A person replied**: the sequence stops, its unsent follow-ups are cancelled and the lead
  moves to Responded.
- **They asked to stop** ("no thanks", "unsubscribe", "remove me" and similar, judged only on
  their own words and never on our quoted footer): the same, plus every address involved goes
  on the do-not-contact list.
- **A bounce**: the sequence stops and the address goes on the do-not-contact list.
- **An automatic reply** (out of office): the next follow-up waits four more days.

A follow-up is sent only when the email before it went out, it is due, and the inbox was read
successfully within the last 30 minutes. If the inbox can't be read, follow-ups hold; first
emails are unaffected. Follow-ups count towards the daily limit and are sent before new first
emails. Replies that land in the spam folder are not seen, so check it now and then.

An answer to a reply is never sent automatically. On the Inbox page you write it (or edit a
suggestion) and press send; it goes out once, in the same conversation, and is refused while
sending is off or paused, or when the person is on the do-not-contact list.

```
REPLY_AI_ENABLED=false   # true: the LLM also sorts each reply and suggests an answer
```

Leave `REPLY_AI_ENABLED` off unless the model provider's terms allow sending it other people's
messages (a paid tier, or a model you run yourself). With it off, replies are still detected
and still stop sequences; they are simply shown unsorted, without a suggested answer.

When are emails sent? A send run starts when you approve, when you press "Send due emails
now", and when a scheduler calls `POST /outreach/run-due` with the `X-Run-Token` header.
Each run reads replies first and sends second.
`.github/workflows/outreach-run.yml` does that every 15 minutes on weekdays once you add two
repository secrets: `OUTREACH_RUN_URL` (e.g. `https://<backend>/outreach/run-due`) and
`OUTREACH_RUN_TOKEN`. Without a scheduler, emails approved outside sending hours, due
follow-ups and new replies all wait until someone presses the button.

To see what a run would do without sending anything, call `GET /outreach/send-preview`, or
use "Send a test to myself" on a draft to receive the exact email in your own inbox.

**Render's free plan can't send.** Free web services on Render block outbound connections
on the SMTP ports (465 and 587), so connecting a mailbox times out there. Any paid instance
type for `leadfinder-backend` lifts the block (and stops the service sleeping). Everything
else in the app works on the free plan.

Cold email has rules of its own. Google and most providers prohibit unsolicited bulk mail, so
keep volume low and messages individual, and use a mailbox on a separate domain if your main
one matters to you. US law (CAN-SPAM) requires the postal address and a working opt-out.

### Sign-up is invite-only

Every account can spend the shared model quota, so registration is closed by default: set
`SIGNUP_INVITE_CODE` and share it with people you want to let in. With no code set, only the
very first account can be created.

### Tests

```bash
cd backend && pip install -e ".[dev]" && python -m pytest
```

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
   `GEMINI_API_KEY`, `SIGNUP_INVITE_CODE`. `DATABASE_URL`, `SYNC_DATABASE_URL`,
   `JWT_SECRET`, `MAILBOX_SECRET_KEY` and `OUTREACH_RUN_TOKEN` are wired up or generated
   automatically. `OUTREACH_SENDING_ENABLED` starts as `false`; change it to `true` in the
   dashboard only when you are ready for real emails to go out.
4. Render's free Postgres expires 30 days after creation and has no backups. That is fine for
   a demo, but move to a plan that keeps data before any real outreach is sent, because the
   do-not-contact list will live in this database.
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
