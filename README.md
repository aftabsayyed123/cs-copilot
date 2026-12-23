# Enterprise Customer Service Copilot

An AI assistant for support agents. It reads a ticket conversation, **masks personal data**, extracts structured **insight** (intent, sentiment, urgency, churn risk), decides the **next best actions** with plain business rules, and drafts a **grounded reply** that the agent reviews and sends. It's multi-tenant with role-based access, audit logging, a Redis job queue, streaming drafts and Zendesk / ServiceNow connectors.

**▶ [Watch the 1:24 demo video](#demo-video)**: it plays right here on this page

![Agent-assist UI](docs/ui.png)

## Demo video

https://github.com/user-attachments/assets/65b525c6-e1f6-49b7-94b2-121e5a900d73

**What you see (1:24, [download the file](docs/video/copilot_demo.mp4)):** A real run with GPT-4o-mini: a support agent works real-style tickets while the copilot reads, redacts, suggests actions and drafts replies.

| Time | What you see |
| --- | --- |
| 0:03 | Logged in as a regular support agent (role-based access) |
| 0:11 | A real-style complaint: Hinglish, angry, with a phone number in it |
| 0:24 | It understood the Hinglish: refund · very angry · urgent |
| 0:27 | The phone number was masked before the AI saw it |
| 0:30 | The AI reads the ticket; business rules decide the actions (a refund over the limit needs a supervisor) |
| 0:33 | The draft streams in live, grounded in help articles, and promises nothing it can't keep |
| 0:43 | The agent tries to send the refund anyway, and the system blocks it |
| 0:49 | Sarcasm: "Great, just great… Thanks a lot." |
| 0:58 | Not fooled: negative sentiment, item already arrived → goodwill voucher, not tracking |
| 1:04 | A prompt-injection attempt is caught before any AI call: flagged, no AI draft, sent to a human |

## Architecture

```
 Browser (agent UI)                 Zendesk / ServiceNow
        │ JWT                               ▲ │ import ticket / write internal note
        ▼                                   │ ▼
   FastAPI  ──── enqueue job ───►  Redis  ───►  Worker(s)
   (auth, roles, tenant scope,                  │
    audit, SSE streaming)                       ▼
        │                         ┌──── analysis pipeline ───────────────────────────┐
        └──── Postgres ◄──────────│ injection guard → PII mask → insight (LLM, JSON) │
             (tenants, users,     │ → KB search (tenant) → next best actions (rules) │
              tickets, analyses,  │ → reply draft (LLM, grounded) → output checks    │
              audit_log, jobs)    │ → unmask → save                                  │
                                  └──────────────────────────────────────────────────┘
```

## What makes it "enterprise"

| Concern | How it's handled |
|---|---|
| **Multi-tenancy** | Every table has `tenant_id`; every query filters by the tenant in the JWT. Another tenant's ticket returns **404**, not 403, so its existence isn't revealed. |
| **Auth & roles** | JWT (HS256, expiry, required claims, `none` algorithm rejected); PBKDF2 password hashes; roles `agent < supervisor < admin`. Login errors are identical for wrong user and wrong password. |
| **Approval limits** | Refunds above `REFUND_AUTO_LIMIT` are suggested as *supervisor* actions; an agent sending them gets **403**. Drafts never promise what still needs approval. |
| **PII** | Emails, phones, Luhn-valid cards, IBANs and Aadhaar numbers become `[EMAIL_1]`-style placeholders **before** any model call; values are restored only in the agent's view. |
| **Guardrails** | Input: prompt-injection patterns → no AI draft, manual review only. Output: no promises ("guarantee"), no links, no new personal data, citations must be retrieved articles. |
| **AI extracts, code decides** | The model produces validated insight; `nba.py` rules decide actions with a reason and a required role for each, so they're auditable and testable. |
| **Audit** | Append-only `audit_log`: who, tenant, action, target. Never message text. Admin-only endpoint. |
| **Async & scale** | `/analyze` returns **202** with a job id; workers consume Redis, retry 3 times, then dead-letter. Enqueue is idempotent (no double AI cost). Workers shut down gracefully. |
| **Streaming** | Server-sent events stream the reply word by word; the final event carries the full text and the check results. |
| **Integrations** | Zendesk (tickets + comments, private notes) and ServiceNow (incident table, work notes) with timeouts and typed errors; a mock connector for demos. |
| **Ops** | JSON logs with request ids, `/health` with a Redis check, Docker Compose (api, 2 workers, Postgres, Redis), CI on **Postgres and SQLite**, a Locust load test, an AWS deployment guide. |

## Run it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m pytest -q                      # 46 tests, offline (SQLite + fake Redis + fake model)

cp .env.example .env                     # set JWT_SECRET, POSTGRES_PASSWORD, SEED_PASSWORD (+ OPENAI_API_KEY)
docker compose up -d --build
docker compose exec api python -m app.seed
open http://127.0.0.1:8002/ui            # sign in as agent@acme.test / supervisor@acme.test / admin@acme.test
```

Without `OPENAI_API_KEY` (or with `LLM_MODE=fake`) the AI steps use deterministic rules from `app/fake_llm.py`, so everything runs for free.

## Try your own messages

```bash
python ask.py          # type any customer message → insight, next actions, draft (no Docker needed)
```
`:plan vip`, `:order 240`, `:tenant globex` change the customer context; `:new` starts a new ticket; typing again
continues the same conversation. In the web UI, **+ New ticket** creates and analyses a ticket from what you type.

## API

| Method | Path | Role |
|---|---|---|
| POST | `/auth/login` | – |
| GET | `/tickets`, `/tickets/{id}` | agent |
| POST | `/tickets`, `/tickets/{id}/messages` | agent |
| POST | `/tickets/{id}/analyze` → 202 `{job_id}` | agent |
| GET | `/jobs/{id}` | agent |
| GET | `/tickets/{id}/draft/stream` (SSE) | agent |
| POST | `/tickets/{id}/reply` `{body, action_type}` | agent; supervisor for restricted actions |
| POST | `/connectors/import` `{source, external_id}` | supervisor |
| GET | `/audit` | admin |

## Project layout

```
app/
  api.py           routes, JWT dependency, role checks
  service.py       the analysis pipeline (tenant-scoped)
  intelligence.py  insight schema + LLM extraction
  nba.py           next-best-action rules
  replies.py       grounded reply draft (+ streaming)
  guardrails.py    injection detection, reply checks
  pii.py           masking / unmasking
  kb.py            tenant-scoped article search
  jobs.py, worker.py   Redis queue, retries, dead letters
  security.py      passwords, JWT, roles
  audit.py         audit records
  connectors/      zendesk, servicenow, mock
  static/index.html   agent-assist UI (textContent only, token in memory)
tests/             46 tests: API, tenancy, roles, PII, rules, queue, streaming, connectors
loadtest/          Locust
deploy/AWS.md      ECS Fargate + RDS + ElastiCache
```

## Known limits / next steps

- Keyword KB search → swap to embeddings (pgvector) behind `search_articles()`.
- `create_all` at startup → Alembic migrations for schema changes in production.
- Replies typed by agents are checked for promises on send and the warning count is audited; the next step is a supervisor review queue for those.
