"""
Implementations of every tool the agent can call. Each function takes the
UserContext as its first argument and enforces access control itself --
the model's instructions are never the only thing standing between a user
and another account's data.
"""
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import config
from .access import UserContext, AccessDenied
from .data_loader import structured_store, document_store

IST = ZoneInfo("Asia/Kolkata")


def _parse_dt(val) -> datetime:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val if val.tzinfo else val.replace(tzinfo=IST)
    return datetime.fromisoformat(str(val)).replace(tzinfo=IST)


# In-memory action queue: confirmation_id -> pending action record.
# A real system would persist this; for the assessment's mocked action tool,
# in-memory is sufficient and keeps the confirmation flow auditable.
_PENDING_ACTIONS: dict = {}
_ACTIONS_LOG: list = []


# ---------------------------------------------------------------------------
# Tool 1: Document search / retrieval
# ---------------------------------------------------------------------------

def search_documents(ctx: UserContext, query: str, top_k: int = 5) -> dict:
    results = document_store.search(query, top_k=top_k, allowed_scopes=ctx.allowed_doc_scopes)
    return {
        "query": query,
        "results": [
            {
                "source": c.title,
                "source_file": c.source_file,
                "status": c.status,
                "authority_rank": c.authority_rank,
                "scope": "account-specific" if c.scope != "global" else "global policy",
                "effective_date": c.effective_date,
                "section": c.section,
                "text": c.text,
                "note": "DEPRECATED -- do not use for current questions" if c.status == "DEPRECATED" else "",
            }
            for c, score in results
        ],
    }


# ---------------------------------------------------------------------------
# Tool 2: Structured-data lookup
# ---------------------------------------------------------------------------

def get_account(ctx: UserContext, account_id: str) -> dict:
    ctx.assert_can_access_account(account_id)
    acct = structured_store.get_account(account_id)
    if not acct:
        return {"error": f"No account found with id {account_id}"}
    return acct


def get_orders(ctx: UserContext, account_id: str = None, order_id: str = None) -> dict:
    if order_id:
        order = structured_store.orders.get(order_id)
        if not order:
            return {"error": f"No order found with id {order_id}"}
        ctx.assert_can_access_account(order["account_id"])
        return {"orders": [order]}
    if not account_id:
        if ctx.is_internal:
            return {"error": "account_id or order_id is required."}
        account_id = ctx.account_id
    ctx.assert_can_access_account(account_id)
    return {"orders": structured_store.orders_for_account(account_id)}


def get_tickets(ctx: UserContext, account_id: str = None, ticket_id: str = None, status: str = None) -> dict:
    if ticket_id:
        t = structured_store.tickets.get(ticket_id)
        if not t:
            return {"error": f"No ticket found with id {ticket_id}"}
        ctx.assert_can_access_account(t["account_id"])
        return {"tickets": [t]}
    if not account_id:
        if ctx.is_internal:
            return {"error": "account_id or ticket_id is required."}
        account_id = ctx.account_id
    ctx.assert_can_access_account(account_id)
    tickets = structured_store.tickets_for_account(account_id)
    if status:
        tickets = [t for t in tickets if str(t["status"]).lower() == status.lower()]
    return {"tickets": tickets}


# ---------------------------------------------------------------------------
# Tool 2b: Deterministic calculations (still "structured-data lookup or calculation",
# separated out for clarity/testability -- these are the numeric decisions that must
# never be left to model arithmetic).
# ---------------------------------------------------------------------------

def calculate_cancellation(ctx: UserContext, order_id: str) -> dict:
    order = structured_store.orders.get(order_id)
    if not order:
        return {"error": f"No order found with id {order_id}"}
    ctx.assert_can_access_account(order["account_id"])

    status = order["status"]
    account_id = order["account_id"]
    contract = config.CONTRACT_TERMS.get(account_id)
    reasoning = []

    if status == "DELIVERED":
        return {"eligible": False, "fee_inr": None,
                "reason": "Order is DELIVERED. Per SOP v4 section 1, delivered orders cannot be cancelled.",
                "source": "03_Cancellation_and_Service_Credit_SOP_v4.pdf"}

    if status == "PICKED_UP":
        return {"eligible": False, "fee_inr": None,
                "reason": ("Order is already PICKED_UP. Per SOP v4 section 1, picked-up orders cannot be "
                           "cancelled -- use the return-to-origin workflow instead."),
                "source": "03_Cancellation_and_Service_Credit_SOP_v4.pdf"}

    if status == "DRAFT":
        return {"eligible": True, "fee_inr": 0,
                "reason": "Order is DRAFT. Per SOP v4 section 1, DRAFT orders may be cancelled with no fee.",
                "source": "03_Cancellation_and_Service_Credit_SOP_v4.pdf"}

    if status != "BOOKED":
        return {"error": f"Unrecognized order status '{status}'."}

    # BOOKED, not yet picked up -- default rule: fee-free within 30 min of booking,
    # INR 250 after, unless a contract explicitly waives the fee.
    booked_at = _parse_dt(order["booked_at"])
    requested_at = _parse_dt(order.get("cancellation_requested_at")) or config.SNAPSHOT_TIME
    minutes_since_booking = (requested_at - booked_at).total_seconds() / 60
    reasoning.append(f"Order booked at {booked_at.isoformat()}; cancellation evaluated at "
                      f"{requested_at.isoformat()} ({minutes_since_booking:.0f} minutes after booking).")

    if contract and contract.get("cancellation_fee_waived_before_pickup"):
        return {
            "eligible": True, "fee_inr": 0,
            "reason": (f"Order is BOOKED and not yet picked up. {order['account_id']}'s signed agreement "
                       f"waives the cancellation fee for any BOOKED, pre-pickup shipment regardless of "
                       f"elapsed time -- this overrides the default SOP fee. " + " ".join(reasoning)),
            "source": contract["source_file"],
            "overrides_default": True,
        }

    if minutes_since_booking <= config.DEFAULT_CANCELLATION_FEE_GRACE_MINUTES:
        return {
            "eligible": True, "fee_inr": 0,
            "reason": (f"Order is BOOKED and not yet picked up, cancelled within the "
                       f"{config.DEFAULT_CANCELLATION_FEE_GRACE_MINUTES}-minute grace window "
                       f"(SOP v4 section 1). " + " ".join(reasoning)),
            "source": "03_Cancellation_and_Service_Credit_SOP_v4.pdf",
        }
    else:
        return {
            "eligible": True, "fee_inr": config.DEFAULT_CANCELLATION_FEE_INR,
            "reason": (f"Order is BOOKED and not yet picked up, but cancellation is outside the "
                       f"{config.DEFAULT_CANCELLATION_FEE_GRACE_MINUTES}-minute grace window, so the default "
                       f"INR {config.DEFAULT_CANCELLATION_FEE_INR} fee applies (SOP v4 section 1); no contract "
                       f"waiver applies for this account. " + " ".join(reasoning)),
            "source": "03_Cancellation_and_Service_Credit_SOP_v4.pdf",
        }


def calculate_service_credit(ctx: UserContext, order_id: str) -> dict:
    order = structured_store.orders.get(order_id)
    if not order:
        return {"error": f"No order found with id {order_id}"}
    ctx.assert_can_access_account(order["account_id"])
    account_id = order["account_id"]
    contract = config.CONTRACT_TERMS.get(account_id)

    carrier_fault = order.get("carrier_fault")
    customer_fault = order.get("customer_fault")
    if carrier_fault is None or customer_fault is None:
        return {"eligible": None,
                "reason": "Carrier-fault / customer-fault status is not recorded for this order. Per SOP v4 "
                           "section 3, a credit must not be promised when fault is unknown -- verification is "
                           "required before this can be decided.",
                "requires_human_verification": True}

    if customer_fault:
        return {"eligible": False, "credit_inr": 0,
                "reason": "The delay is attributed to customer fault, not carrier fault, so no service "
                           "credit applies (SOP v4 section 2).",
                "source": "03_Cancellation_and_Service_Credit_SOP_v4.pdf"}

    if not carrier_fault:
        return {"eligible": False, "credit_inr": 0,
                "reason": "This delay is recorded as not carrier-caused, so no service credit applies under "
                           "the default policy (SOP v4 section 2).",
                "source": "03_Cancellation_and_Service_Credit_SOP_v4.pdf"}

    window_end = _parse_dt(order.get("pickup_window_end"))
    actual = _parse_dt(order.get("pickup_actual_at"))
    reference_time = actual or config.SNAPSHOT_TIME
    hours_late = (reference_time - window_end).total_seconds() / 3600
    still_pending_note = "" if actual else " (pickup has still not occurred as of the dataset snapshot time)"

    override = contract.get("failed_pickup_credit_override") if contract else None
    if override:
        threshold = override["threshold_hours"]
        if hours_late > threshold:
            return {
                "eligible": True, "credit_inr": override["fixed_credit_inr"],
                "reason": (f"Pickup is {hours_late:.1f} hours past the scheduled window end{still_pending_note}, "
                           f"carrier is at fault, customer is not at fault. {account_id}'s agreement replaces the "
                           f"default threshold/amount with a fixed INR {override['fixed_credit_inr']} credit once "
                           f"the delay exceeds {threshold} hours."),
                "source": contract["source_file"], "overrides_default": True,
                "requires_manager_approval": override["fixed_credit_inr"] > config.MANAGER_APPROVAL_THRESHOLD_INR,
            }
        else:
            return {
                "eligible": False, "credit_inr": 0,
                "reason": (f"Pickup is {hours_late:.1f} hours past the scheduled window end{still_pending_note}, "
                           f"which does not yet exceed this account's contract threshold of {threshold} hours."),
                "source": contract["source_file"], "overrides_default": True,
            }

    threshold = config.DEFAULT_SERVICE_CREDIT_DELAY_THRESHOLD_HOURS
    if hours_late <= threshold:
        return {
            "eligible": False, "credit_inr": 0,
            "reason": (f"Pickup is {hours_late:.1f} hours past the scheduled window end{still_pending_note}, "
                       f"which does not exceed the default {threshold}-hour threshold (SOP v4 section 2)."),
            "source": "03_Cancellation_and_Service_Credit_SOP_v4.pdf",
        }

    fee = order.get("shipment_fee_inr") or 0
    credit = min(config.DEFAULT_SERVICE_CREDIT_CAP_INR, round(fee * config.DEFAULT_SERVICE_CREDIT_PCT, 2))
    result = {
        "eligible": True, "credit_inr": credit,
        "reason": (f"Pickup is {hours_late:.1f} hours past the scheduled window end{still_pending_note}, carrier "
                   f"is at fault, customer is not at fault -- exceeds the default {threshold}-hour threshold. "
                   f"Default credit is the lower of INR {config.DEFAULT_SERVICE_CREDIT_CAP_INR} or "
                   f"{int(config.DEFAULT_SERVICE_CREDIT_PCT*100)}% of the shipment fee (INR {fee}) = INR {credit} "
                   f"(SOP v4 section 2)."),
        "source": "03_Cancellation_and_Service_Credit_SOP_v4.pdf",
        "requires_manager_approval": credit > config.MANAGER_APPROVAL_THRESHOLD_INR,
    }
    if contract and contract.get("service_credit_monthly_cap_inr"):
        result["note"] = (f"This account's monthly aggregate service credits are capped at INR "
                           f"{contract['service_credit_monthly_cap_inr']} per the signed agreement -- verify "
                           f"remaining headroom before issuing.")
    return result


def calculate_sla_status(ctx: UserContext, ticket_id: str, severity: str) -> dict:
    """severity: 'P1' | 'P2' | 'P3', classified by the agent from the policy's severity
    definitions and the ticket description (this tool does not classify severity itself --
    it applies the numeric target once severity is known, which is where errors are costly)."""
    if severity not in ("P1", "P2", "P3"):
        return {"error": "severity must be one of P1, P2, P3"}
    t = structured_store.tickets.get(ticket_id)
    if not t:
        return {"error": f"No ticket found with id {ticket_id}"}
    ctx.assert_can_access_account(t["account_id"])
    account_id = t["account_id"]
    account = structured_store.get_account(account_id)
    contract = config.CONTRACT_TERMS.get(account_id)

    if contract:
        target_minutes = contract["sla_minutes"][severity]
        source = contract["source_file"]
    else:
        plan = account["plan"]
        target_minutes = config.DEFAULT_SLA_MINUTES[plan][severity]
        source = "01_Support_Policy_v3_CURRENT.pdf"

    created_at = _parse_dt(t["created_at"])
    elapsed_minutes = (config.SNAPSHOT_TIME - created_at).total_seconds() / 60
    breached = elapsed_minutes > target_minutes

    return {
        "ticket_id": ticket_id, "severity": severity, "account_id": account_id,
        "target_minutes": target_minutes,
        "elapsed_minutes": round(elapsed_minutes, 1),
        "breached": breached,
        "reason": (f"{severity} first-response target for {account_id} is {target_minutes} minutes "
                   f"({source}). Ticket created {elapsed_minutes:.0f} minutes before the dataset snapshot time. "
                   + ("This target has been BREACHED." if breached else "Still within target.")
                   + " (Note: business-hour/business-day targets are approximated as continuous elapsed time "
                     "in this assessment build -- flagged as a known simplification.)"),
        "source": source,
    }


# ---------------------------------------------------------------------------
# Tool 3: State-changing action, with mandatory confirmation
# ---------------------------------------------------------------------------

_ALLOWED_ACTION_TYPES = {"create_escalation", "update_ticket_status", "create_followup_task"}


def _owning_account_of(target_type: str, target_id: str):
    if target_type == "ticket":
        t = structured_store.tickets.get(target_id)
        return t["account_id"] if t else None
    if target_type == "order":
        o = structured_store.orders.get(target_id)
        return o["account_id"] if o else None
    return None


def prepare_action(ctx: UserContext, action_type: str, target_type: str, target_id: str,
                    details: str, session_id: str) -> dict:
    if action_type not in _ALLOWED_ACTION_TYPES:
        return {"error": f"Unknown action_type '{action_type}'."}

    owning_account = _owning_account_of(target_type, target_id)
    if owning_account is None:
        return {"error": f"Could not resolve an account for {target_type} {target_id}."}

    if ctx.role == "customer":
        if action_type != "create_escalation":
            raise AccessDenied("Customer sessions may only request an escalation, not internal ticket actions.")
        if owning_account != ctx.account_id:
            raise AccessDenied("Cannot create an action for a target outside your own account.")
    else:
        ctx.assert_can_access_account(owning_account)

    confirmation_id = str(uuid.uuid4())[:8]
    record = {
        "confirmation_id": confirmation_id,
        "session_id": session_id,
        "action_type": action_type,
        "target_type": target_type,
        "target_id": target_id,
        "details": details,
        "requested_by_role": ctx.role,
        "requested_by": ctx.display_name,
        "account_id": owning_account,
        "created_at": datetime.now(IST).isoformat(),
        "executed": False,
    }
    _PENDING_ACTIONS[confirmation_id] = record
    return {
        "confirmation_id": confirmation_id,
        "summary": (f"Proposed action: {action_type.replace('_', ' ')} on {target_type} {target_id} "
                    f"(account {owning_account}). Details: {details}"),
        "status": "awaiting_confirmation",
        "instruction_to_agent": ("Present this summary to the user in plain language and ask them to confirm "
                                  "before it is executed. Do NOT call confirm_action yourself -- the user must "
                                  "explicitly confirm through the UI."),
    }


def confirm_action(confirmation_id: str, session_id: str) -> dict:
    record = _PENDING_ACTIONS.get(confirmation_id)
    if not record:
        return {"error": "No such pending action, or it has already expired."}
    if record["session_id"] != session_id:
        return {"error": "This action does not belong to your session."}
    if record["executed"]:
        return {"error": "This action has already been executed."}

    # Mocked side effect
    if record["action_type"] == "update_ticket_status" and record["target_type"] == "ticket":
        t = structured_store.tickets.get(record["target_id"])
        if t:
            t["status"] = "escalated"

    record["executed"] = True
    record["executed_at"] = datetime.now(IST).isoformat()
    _ACTIONS_LOG.append(record)
    return {
        "confirmation_id": confirmation_id,
        "status": "executed",
        "message": (f"Confirmed and executed: {record['action_type'].replace('_', ' ')} on "
                    f"{record['target_type']} {record['target_id']}."),
    }


def cancel_action(confirmation_id: str, session_id: str) -> dict:
    record = _PENDING_ACTIONS.get(confirmation_id)
    if record and record["session_id"] == session_id and not record["executed"]:
        record["executed"] = True  # mark closed so it can't be confirmed later
        record["cancelled"] = True
    return {"status": "cancelled"}


def get_actions_log() -> list:
    return list(_ACTIONS_LOG)
