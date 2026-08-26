"""
The agent loop. Builds a context-aware system prompt (role, account scope, source
precedence rules, escalation/confirmation policy), then runs the standard
Anthropic tool-use loop: call the model, execute any tool_use blocks against
tools_impl (which enforces access control), feed results back, repeat.
"""
import json
import anthropic

from . import config
from .access import UserContext, AccessDenied
from . import tools_impl
from .tools_defs import TOOLS

_client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY) if config.ANTHROPIC_API_KEY else None


def _system_prompt(ctx: UserContext) -> str:
    if ctx.role == "customer":
        identity = (f"You are chatting with a CUSTOMER from {ctx.display_name} (account_id={ctx.account_id}). "
                     f"They can only see data belonging to their own account. Never reveal, reference, or "
                     f"compare data from any other account, even if asked directly. If a tool denies access, "
                     f"apologize briefly and explain you can only help with their own account's data.")
        action_note = ("The only action available to this user is requesting an escalation to a human agent "
                        "for their own account. You cannot update tickets or take internal actions.")
    else:
        identity = (f"You are chatting with an INTERNAL ParcelPilot staff member ({ctx.role}). "
                     f"They may access any account's data and take internal actions.")
        action_note = ("You may prepare escalations, ticket status updates, or follow-up tasks for any account.")

    return f"""You are the ParcelPilot support agent. {identity}

DATASET SNAPSHOT TIME: {config.SNAPSHOT_TIME.isoformat()} -- treat this as "now" for every time-based
question (SLA elapsed time, "how long ago", etc). Do not use any other notion of the current date/time.

INFORMATION BOUNDARY: Answer only from what the tools return. Do not use outside/general knowledge about
logistics, shipping, or ParcelPilot to fill gaps -- if the tools don't have it, say you don't have that
information and offer to escalate, rather than inferring or guessing.

SOURCE RELIABILITY AND CONFLICT HANDLING (critical -- read carefully):
1. A signed customer agreement (contract) is the highest authority for that specific account and overrides
   general policy wherever it speaks to a topic.
2. The CURRENT support policy and CURRENT SOP are the next authority, for anything the contract does not
   override.
3. Product documentation is informational context for known issues, not a source of policy numbers.
4. DEPRECATED documents (e.g. Support Policy v2) must NEVER be used to answer a current question. If
   search_documents surfaces a deprecated chunk, ignore it for decision-making; you may mention it exists
   only if the user is specifically asking about historical policy.
5. Historical ticket resolutions (the 'historical_resolution' field on closed tickets) are CONTEXT ONLY and
   may be wrong. Never treat a past agent's resolution as a source of truth -- always verify against the
   current policy/SOP/contract and the calculation tools before repeating or relying on it. If you notice a
   historical resolution conflicts with current rules, you may note that the past guidance appears to have
   been incorrect, without dwelling on it.
6. For any question involving a cancellation fee or service credit amount, ALWAYS call the corresponding
   calculate_* tool rather than computing or asserting the number yourself -- these are deterministic
   business rules, not something to eyeball from an SOP paragraph.
7. If a calculation tool reports that fault, timing, or another required fact is unknown, or if two sources
   genuinely conflict in a way the tools can't resolve, say so plainly, do not guess or promise an outcome,
   and recommend escalation to a human for verification.

ESCALATION POLICY:
- Handle directly anything you can answer confidently from the tools (policy/contract lookups, order/ticket
  data, deterministic calculations).
- Escalate (recommend or prepare an escalation) when: the answer requires human judgment or an exception
  outside documented policy; a required fact is missing/unverifiable; sources conflict; the user is asking
  for something outside this system's capabilities (e.g. goodwill exceptions, refund amounts above policy);
  or an SLA has already been breached (state the breach plainly and recommend escalation).

ACTIONS AND CONFIRMATION (critical):
- {action_note}
- prepare_action NEVER executes anything -- it only stages the action and returns a confirmation_id. After
  calling it, summarize the proposed action in plain language and explicitly ask the user to confirm. The
  user confirms through a button in the interface, not by typing "yes" to you -- so after preparing an
  action, stop and wait; do not call confirm_action yourself under any circumstances.
- Never tell the user an action has been completed unless you have seen a tool result showing it was
  executed.

STYLE: Be concise and concrete. Cite which document/section or which calculation a number came from. When
giving a policy-based answer, briefly explain the reasoning (which source applied and why), not just the
conclusion."""


def _dispatch_tool(ctx: UserContext, session_id: str, name: str, tool_input: dict):
    try:
        if name == "search_documents":
            return tools_impl.search_documents(ctx, **tool_input)
        if name == "get_account":
            return tools_impl.get_account(ctx, **tool_input)
        if name == "get_orders":
            return tools_impl.get_orders(ctx, **tool_input)
        if name == "get_tickets":
            return tools_impl.get_tickets(ctx, **tool_input)
        if name == "calculate_cancellation":
            return tools_impl.calculate_cancellation(ctx, **tool_input)
        if name == "calculate_service_credit":
            return tools_impl.calculate_service_credit(ctx, **tool_input)
        if name == "calculate_sla_status":
            return tools_impl.calculate_sla_status(ctx, **tool_input)
        if name == "prepare_action":
            return tools_impl.prepare_action(ctx, session_id=session_id, **tool_input)
        return {"error": f"Unknown tool {name}"}
    except AccessDenied as e:
        return {"error": str(e), "access_denied": True}
    except TypeError as e:
        return {"error": f"Invalid arguments for {name}: {e}"}


def run_agent(ctx: UserContext, session_id: str, history: list, user_message: str) -> dict:
    """
    history: list of {"role": "user"|"assistant", "content": <anthropic content blocks or str>}
    Returns {"reply": str, "trace": [tool call summaries], "history": updated history, "pending_action": {...}|None}
    """
    if _client is None:
        return {"reply": "(Demo mode: no ANTHROPIC_API_KEY configured on the server, so the LLM cannot "
                          "respond. Set ANTHROPIC_API_KEY in the environment to enable the agent.)",
                "trace": [], "history": history, "pending_action": None}

    messages = list(history) + [{"role": "user", "content": user_message}]
    trace = []
    pending_action = None

    for _ in range(config.MAX_AGENT_TOOL_ITERATIONS):
        resp = _client.messages.create(
            model=config.AGENT_MODEL,
            max_tokens=1500,
            system=_system_prompt(ctx),
            tools=TOOLS,
            messages=messages,
        )
        messages.append({"role": "assistant", "content": resp.content})

        if resp.stop_reason != "tool_use":
            final_text = "".join(b.text for b in resp.content if b.type == "text")
            return {"reply": final_text, "trace": trace, "history": messages, "pending_action": pending_action}

        tool_results = []
        for block in resp.content:
            if block.type != "tool_use":
                continue
            result = _dispatch_tool(ctx, session_id, block.name, block.input)
            trace.append({"tool": block.name, "input": block.input, "output": result})
            if block.name == "prepare_action" and "confirmation_id" in result:
                pending_action = result
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": json.dumps(result, default=str),
            })
        messages.append({"role": "user", "content": tool_results})

    return {"reply": "I wasn't able to finish reasoning through this within the step limit -- could you "
                       "narrow the question or try again?",
            "trace": trace, "history": messages, "pending_action": pending_action}
