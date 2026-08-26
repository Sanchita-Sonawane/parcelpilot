"""Anthropic tool-use schemas. Kept separate from implementations so the
contract the model sees is easy to audit against tools_impl.py."""

TOOLS = [
    {
        "name": "search_documents",
        "description": (
            "Search ParcelPilot's policies, SOPs, product documentation, and customer agreements. "
            "Returns ranked passages with source, status (CURRENT/DEPRECATED), authority_rank (lower = "
            "higher authority: 1=signed contract, 2=current policy/SOP, 3=product docs, 99=deprecated -- "
            "never use deprecated content to answer a current question), and scope (global or a specific "
            "account's contract). Use this for any question about rules, policies, SLAs, cancellation "
            "terms, service-credit terms, or known product issues."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Natural-language search query."},
                "top_k": {"type": "integer", "description": "Number of results to return (default 5)."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_account",
        "description": "Look up a ParcelPilot account by account_id (plan, status, CSM, contract file, notes).",
        "input_schema": {
            "type": "object",
            "properties": {"account_id": {"type": "string"}},
            "required": ["account_id"],
        },
    },
    {
        "name": "get_orders",
        "description": "Look up order(s) either by order_id, or all orders for an account_id.",
        "input_schema": {
            "type": "object",
            "properties": {
                "account_id": {"type": "string"},
                "order_id": {"type": "string"},
            },
        },
    },
    {
        "name": "get_tickets",
        "description": "Look up support ticket(s) either by ticket_id, or all tickets for an account_id (optionally filtered by status).",
        "input_schema": {
            "type": "object",
            "properties": {
                "account_id": {"type": "string"},
                "ticket_id": {"type": "string"},
                "status": {"type": "string", "description": "e.g. 'open' or 'closed'"},
            },
        },
    },
    {
        "name": "calculate_cancellation",
        "description": (
            "Deterministically compute whether an order is eligible for cancellation and any fee, applying "
            "order status, the SOP's grace-period/fee rule, and any contract override for that account. "
            "Always use this rather than reasoning about cancellation fees yourself."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"order_id": {"type": "string"}},
            "required": ["order_id"],
        },
    },
    {
        "name": "calculate_service_credit",
        "description": (
            "Deterministically compute whether a delayed-pickup order is eligible for a service credit and "
            "the amount, applying carrier/customer fault, the SOP's default delay threshold and cap, and any "
            "contract override for that account. Always use this rather than reasoning about credit amounts "
            "yourself. If fault is unknown, this tool will indicate that human verification is required -- "
            "do not promise a credit in that case."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"order_id": {"type": "string"}},
            "required": ["order_id"],
        },
    },
    {
        "name": "calculate_sla_status",
        "description": (
            "Given a ticket_id and a severity you have classified (P1/P2/P3) using the policy's severity "
            "definitions (retrieve them via search_documents first if you have not already), returns the "
            "applicable first-response target (contract override if present, else the current policy default "
            "for that account's plan) and whether it has been breached as of the dataset snapshot time."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "ticket_id": {"type": "string"},
                "severity": {"type": "string", "enum": ["P1", "P2", "P3"]},
            },
            "required": ["ticket_id", "severity"],
        },
    },
    {
        "name": "prepare_action",
        "description": (
            "Prepare (but do NOT execute) a state-changing action: creating an escalation, updating a ticket's "
            "status, or creating a follow-up task. This returns a confirmation_id and a human-readable summary. "
            "You must present that summary to the user and let them confirm via the UI -- never call "
            "confirm_action yourself, and never tell the user the action is done until they confirm."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "action_type": {"type": "string", "enum": ["create_escalation", "update_ticket_status", "create_followup_task"]},
                "target_type": {"type": "string", "enum": ["ticket", "order"]},
                "target_id": {"type": "string"},
                "details": {"type": "string", "description": "Human-readable description of what this action will do and why."},
            },
            "required": ["action_type", "target_type", "target_id", "details"],
        },
    },
]
