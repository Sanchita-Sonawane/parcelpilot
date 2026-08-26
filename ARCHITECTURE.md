# Architecture Note

## Agent design

Single agent, context-switched by session role (`customer` / `internal_support` /
`internal_manager`), running the standard Claude tool-use loop (`backend/app/agent.py`):
call the model with the full tool set → execute any `tool_use` blocks → feed results
back → repeat until the model returns plain text (capped at 8 iterations as a
runaway-loop guard).

One agent rather than two separate customer/internal agents, because the tool
implementations and source-reliability logic are identical — only the *system prompt*
and the *access scope* differ per session. Splitting them would have duplicated the
riskiest logic (the calculation tools) for no real benefit.

The system prompt (built per-request from `UserContext`) carries:
- identity/scope (who they are, what account they're locked to),
- the source-precedence rules (contract > current policy/SOP > product docs; never
  deprecated; historical tickets are context only),
- an explicit instruction to always call a `calculate_*` tool for any fee/credit
  number rather than eyeballing it from a retrieved paragraph,
- the escalation policy, and
- the confirmation policy (never call `confirm_action` itself; that's a human-only
  action performed through the UI).

## Tool design

Seven tools, grouped into the three required categories:

| Category | Tools |
|---|---|
| Document search | `search_documents` |
| Structured lookup / calculation | `get_account`, `get_orders`, `get_tickets`, `calculate_cancellation`, `calculate_service_credit`, `calculate_sla_status` |
| State-changing action | `prepare_action` (+ server-only `confirm_action` / `cancel_action`, not exposed to the model) |

**Why calculations are separate tools from retrieval, and are deterministic Python,
not model arithmetic:** cancellation fees and service credits are the numbers a
customer will hold ParcelPilot to. `calculate_cancellation` and `calculate_service_credit`
encode the SOP's rules (grace period, fault checks, contract overrides) as plain
conditional logic against the structured order data, and return the number *and* the
specific clause it came from. The model's job is to decide *which* tool to call and
how to explain the result — never to compute the number itself. This was the main
lesson from testing: an LLM asked to "compute the cancellation fee" from a paragraph
of SOP text will occasionally get grace-period boundary cases wrong; a small
deterministic function never will.

**Why `calculate_sla_status` still asks the model for `severity`:** classifying "is
this P1/P2/P3" genuinely requires reading a ticket description against the policy's
severity definitions — that's reasoning, not arithmetic, so it's left to the model
(after it retrieves the severity definitions via `search_documents`). Only the
resulting minutes-and-breach math is deterministic.

**Confirmation is enforced structurally, not just by prompting.** `prepare_action`
never mutates anything — it stages a record and returns a `confirmation_id`. The model
has no tool that can execute a change; `confirm_action` is only reachable via a
dedicated `/api/actions/confirm` endpoint the *frontend* calls when the person clicks
"Confirm" on the action card. So even if a prompt injection or a model mistake tried
to skip the confirmation step, there is no tool call available to it that would
actually change data. `confirm_action` also checks the action belongs to the same
session and hasn't already been executed (idempotency / replay protection).

## Document and structured-data handling

- **Structured data** (`data_loader.StructuredStore`): the workbook's three sheets are
  loaded into dicts keyed by ID. Nothing about IDs is hard-coded elsewhere — every
  tool takes an `account_id`/`order_id`/`ticket_id` and looks it up generically, so the
  system works against any records ParcelPilot adds to the same schema.
- **Documents** (`data_loader.DocumentStore`): each PDF is text-extracted (`pypdf`),
  split into chunks on numbered section boundaries (falling back to paragraph
  splitting for long sections), and indexed with BM25 (`rank_bm25`). BM25 rather than
  embeddings because the corpus is six short documents — a full embedding pipeline
  would add a dependency and a cost for no retrieval-quality benefit at this scale;
  it's called out in trade-offs below as the first thing to swap if the document set
  grows.
- Every chunk carries metadata: `status` (CURRENT/DEPRECATED), `authority_rank`, and
  `scope` (`global` or a specific `account_id` for contracts). Retrieval is filtered by
  the caller's `allowed_doc_scopes` *before* results ever reach the model — a customer
  session's search never even sees another customer's contract chunks, regardless of
  query.

## Source reliability and conflict handling (Problem 2)

This was treated as a property of the whole system, not a bolt-on feature:

1. **Authority is data, not a heuristic.** Each document has a numeric
   `authority_rank` and a `status` field (`config.py`). Contracts are scoped to one
   account and rank above global policy; the deprecated policy has `authority_rank: 99`
   and is flagged in every retrieval result so the model is told, structurally, not to
   use it for a current answer.
2. **Contract terms are also parsed into structured config** (`CONTRACT_TERMS`), not
   just left as PDF text for the model to re-read and re-parse every time. This was a
   deliberate trade-off: it means adding a new contract requires a code change, but it
   also means the exact SLA minutes / fee waivers / credit overrides used in a
   calculation are testable and can't drift from what the contract actually says. Each
   calculation result still names which source it came from, for auditability.
3. **Historical tickets are never a policy source.** `historical_resolution` is only
   ever passed to the model as ticket context, and the system prompt explicitly warns
   that past resolutions may be wrong (the dataset includes two: one that charged a
   fee Northstar's actual contract waives, and one with a made-up "3,000 row" plan
   limit that doesn't appear in the real product docs — both are exactly the kind of
   thing the agent must not repeat as if it were policy).
4. **Uncertainty is a first-class tool output, not a model guess.**
   `calculate_service_credit` returns `requires_human_verification: true` and refuses
   to name a number when `carrier_fault`/`customer_fault` is unrecorded, per the SOP's
   own instruction not to promise a credit when fault is unknown.
5. **Escalation is the release valve.** The system prompt lists concrete triggers
   (missing facts, conflicting sources, breached SLA, requests outside documented
   policy) rather than leaving "when to escalate" to vibes.

## Major technical trade-offs

- **BM25 over embeddings** for retrieval — right-sized for six documents; would need
  revisiting (e.g. hybrid BM25 + embeddings, or a vector DB) if the document set grew
  to hundreds of pages.
- **In-memory session/action store** instead of a database — appropriate for a
  single-process assessment demo; a production version needs persistent sessions and
  an audit-logged actions table (see Product Note).
- **Business-hours SLA math simplified to continuous elapsed time.** The policy's
  targets mix "24x7" (P1) with "business hours/days" (P2/P3), and true business-hour
  math (weekends, holidays, support-coverage windows) is a meaningfully bigger
  feature. This is called out explicitly in every SLA calculation's output text rather
  than silently approximated, and is the top item I'd fix next (see Product Note).
- **Contract terms hardcoded per account_id rather than parsed live from the PDF on
  every request.** Chosen for determinism/testability over "self-updating from
  contract text"; the trade-off is a manual step to add each new contract's terms to
  `config.py`, which is fine at this scale but wouldn't scale past a handful of
  large-enterprise contracts without a proper contract-parsing pipeline.
