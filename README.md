# ParcelPilot Support Agent

An AI support/operations chatbot for ParcelPilot, built for the CalQuity AI Engineer
first-round assessment. Supports **both** user contexts (customer-facing and internal
ParcelPilot staff) from a single session-scoped backend.

## What's included

- Multi-tool agent (document search, structured-data lookup, deterministic calculations,
  confirmed state-changing actions) using Claude tool use.
- Access control enforced in the tool layer, not just prompting.
- A proactive-issue-detection dashboard ("Signals") for internal staff.
- A chat console that shows which tool is being called and why, and a confirmation
  card for any action before it executes.

See `ARCHITECTURE.md` and `PRODUCT.md` for design rationale.

## Project structure

```
backend/
  app/
    main.py          FastAPI app + routes, serves the frontend
    agent.py          Agent loop (system prompt + Anthropic tool-use dispatch)
    tools_defs.py      Tool JSON schemas given to the model
    tools_impl.py       Tool implementations (access control + calculations live here)
    access.py            Mock auth / UserContext / scoping rules
    data_loader.py         Loads xlsx (accounts/orders/tickets) + PDFs (chunk + BM25 index)
    insights.py               Rule-based proactive issue detection
    config.py                  Document authority metadata, contract terms, SLA tables
  data/
    docs/            The 6 supplied PDFs
    ParcelPilot_Assessment_Data.xlsx
frontend/
  index.html / style.css / app.js     Plain HTML/JS chat console (no build step)
```

## Prerequisites

- Python 3.11+
- An Anthropic API key (for the agent itself — this is separate from any key used
  to build this code)

## Run locally

```bash
cd backend
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# edit .env and set ANTHROPIC_API_KEY=sk-ant-...

export $(cat .env | xargs)   # or use python-dotenv / your shell's env loading
python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Open **http://localhost:8000** — the FastAPI app serves the frontend directly, so
there's no separate frontend server or build step.

Without `ANTHROPIC_API_KEY` set, the app still runs and every REST endpoint (accounts,
insights, actions log, access control) works — only the `/api/chat` LLM call is a
stub message ("demo mode") until a key is provided.

## Try it

**As a customer** (pick e.g. Northstar Logistics / ACCT-001):
- "Can Northstar cancel ORD-1001 without a cancellation fee? Explain why."
- "Is my order ORD-1002 still cancellable?"
- "I want to escalate ticket TKT-504" → watch for the confirmation card.

**As internal staff:**
- "A pickup is three hours late on ORD-2002 because of carrier fault. Should LumenWorks get a service credit?"
- "What's the SLA status on TKT-501?"
- Open the **Signals** tab for proactively detected SLA breaches, recurring issues, and
  known-issue matches.
- Open **Actions Log** to see anything confirmed and executed.

## Deploying (hosted link)

Any host that runs a Python web service works (Render, Railway, Fly.io, etc.). Example
for Render:

1. Push this repo to GitHub.
2. New Web Service → connect the repo, root directory `backend`.
3. Build command: `pip install -r requirements.txt`
4. Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
5. Add environment variable `ANTHROPIC_API_KEY`.
6. Deploy — the same service serves both the API and the frontend.

## AI tool usage

Built with Claude (via claude.ai, computer/agentic tooling) as a pair-programming
assistant: scaffolding the FastAPI backend, the BM25 retrieval/chunking logic, the
deterministic calculation functions (cross-checked line-by-line against the actual
PDF/contract text), the confirmation-flow security properties, and the frontend. All
business-rule numbers (SLA minutes, fee amounts, credit thresholds) were verified
against the extracted PDF text before being hardcoded — see the test output referenced
in the architecture note.
