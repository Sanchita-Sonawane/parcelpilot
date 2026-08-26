# Product Note

## Which additional client problem I chose, and how

I addressed **both**, at different depths, because they're not actually separable for
this product:

- **Problem 2 (Trust & Reliability)** is treated as a core design constraint of the
  minimum-requirements build itself, not an add-on — see the "Source reliability and
  conflict handling" section of the architecture note. A support agent that's fast but
  occasionally confidently wrong is worse than no agent, so this had to be load-bearing
  from the start rather than something to layer on afterward.
- **Problem 1 (Proactive Issue Detection)** is the visible bonus feature: the internal
  **Signals** dashboard. It's rule-based (SLA breach/near-breach math, security-keyword
  detection, known-issue matching, recurring-issue-per-account detection, and flags on
  tickets with a historical resolution worth re-checking), not LLM-summarized, because
  the underlying judgments (has this SLA been breached, does this match a known bug)
  need to be reliable and auditable — the same reasoning that put deterministic code
  behind the fee/credit calculations.

If I had to rank the two: reliability comes first, because a wrong-but-confident agent
loses trust immediately and a genuinely useful proactive dashboard doesn't help if
nobody trusts the underlying answers. That ordering is why the calculation tools and
source-precedence design got the most attention.

## What I'd build next, in priority order

1. **Real business-hours SLA math.** Right now elapsed time is continuous wall-clock
   time against the snapshot; the actual policy mixes 24x7 (P1) and business-hours/days
   (P2/P3). This is the single biggest gap between the demo and something ops would
   actually trust for SLA reporting.
2. **Persistent storage for sessions, actions, and a real audit log** (currently
   in-memory, reset on restart) — needed before this could be anything but a demo.
3. **A lightweight contract-ingestion step** so new customer agreements don't require a
   code change to `CONTRACT_TERMS` — e.g., a structured-extraction pass over a new PDF
   that a human reviews and approves before it becomes authoritative, keeping a human
   in the loop on anything that overrides default policy.
4. **Ticket-similarity clustering using embeddings** rather than keyword matching, so
   "recurring issue" detection generalizes beyond the known-issue keyword list I
   hand-wrote for this dataset.
5. **A manager approval queue** for the `requires_manager_approval` flag that
   `calculate_service_credit` already emits but currently has nowhere to go.
6. **Real auth** (customer SSO / staff SSO with actual roles) in place of the
   role-picker used to mock authentication for this assessment.

## What I intentionally left out

- **A second, separate internal agent persona** — one agent with two prompts/scopes
  covers both required user contexts without duplicating the highest-risk logic (see
  architecture note).
- **Embedding-based retrieval** — BM25 is sufficient and simpler for a six-document
  corpus; not worth the added dependency/cost yet.
- **Multi-turn action editing** (e.g., "actually make that a P2 not P1") — the
  confirmation card is currently propose-once/confirm-or-cancel; editing a proposed
  action before confirming would be a natural next step but added UI complexity I
  didn't think was worth it for the assessment scope.
- **Streaming responses** — the chat currently waits for the full agent turn (including
  all tool calls) before rendering; streaming would improve perceived latency but adds
  meaningful frontend complexity for a first-round build.

## One metric I'd use to judge usefulness

**Percentage of customer-facing queries resolved without escalation *and* without a
human support agent later having to correct or reverse the answer.** Resolution rate
alone rewards the agent for being falsely confident; correction/reversal rate alone
rewards it for over-escalating everything. The combination is closer to what actually
matters: is it taking real work off the team's plate without introducing the kind of
wrong-but-confident answer that erodes trust (per Problem 2). In practice I'd track
this via a lightweight "flag this answer" control for support staff reviewing agent
transcripts, sampled weekly.
