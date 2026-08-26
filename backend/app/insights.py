"""
Problem 1: Proactive Issue Detection.

Rule-based (not LLM-based) on purpose: SLA math, breach detection, and pattern
matching need to be reliable and explainable, and the dataset is small enough
that transparent rules outperform an LLM guessing at "is this urgent". Each
signal below states exactly why it fired.
"""
from datetime import datetime

from . import config
from .data_loader import structured_store
from .tools_impl import _parse_dt, calculate_sla_status
from .access import UserContext

SECURITY_KEYWORDS = ["api key", "credential", "security", "exposed", "breach", "unauthorized access"]
OUTAGE_KEYWORDS = ["all shipment", "down", "outage", "500", "cannot create", "every user"]


def _classify_severity(ticket: dict) -> str:
    text = f"{ticket.get('subject','')} {ticket.get('description','')}".lower()
    if any(k in text for k in SECURITY_KEYWORDS) or any(k in text for k in OUTAGE_KEYWORDS):
        return "P1"
    if "fail" in text or "unable" in text or "bulk upload" in text:
        return "P2"
    return "P3"


def _matches_known_issue(ticket: dict):
    text = f"{ticket.get('subject','')} {ticket.get('description','')}".lower()
    for ki_id, ki in config.KNOWN_ISSUES.items():
        if any(kw in text for kw in ki["keywords"]):
            return ki_id, ki
    return None, None


def generate_insights() -> dict:
    internal_ctx = UserContext(role="internal_support", account_id=None, display_name="system")
    tickets = structured_store.all_tickets()
    open_tickets = [t for t in tickets if str(t["status"]).lower() == "open"]

    signals = []

    # 1. SLA breach / near-breach on open tickets
    for t in open_tickets:
        severity = _classify_severity(t)
        result = calculate_sla_status(internal_ctx, t["ticket_id"], severity)
        if "error" in result:
            continue
        pct = result["elapsed_minutes"] / result["target_minutes"] if result["target_minutes"] else 0
        if result["breached"]:
            signals.append({
                "type": "sla_breach", "severity": "critical",
                "ticket_id": t["ticket_id"], "account_id": t["account_id"],
                "title": f"SLA breached on {t['ticket_id']} ({severity})",
                "detail": result["reason"],
            })
        elif pct >= 0.8:
            signals.append({
                "type": "sla_near_breach", "severity": "warning",
                "ticket_id": t["ticket_id"], "account_id": t["account_id"],
                "title": f"SLA approaching breach on {t['ticket_id']} ({severity})",
                "detail": result["reason"],
            })

    # 2. Security-sensitive tickets (urgent regardless of formal SLA math)
    for t in open_tickets:
        text = f"{t.get('subject','')} {t.get('description','')}".lower()
        if any(k in text for k in SECURITY_KEYWORDS):
            signals.append({
                "type": "security", "severity": "critical",
                "ticket_id": t["ticket_id"], "account_id": t["account_id"],
                "title": f"Potential security incident: {t['ticket_id']}",
                "detail": f"'{t['subject']}' -- treat as P1 regardless of formal SLA timer; involve security/CSM immediately.",
            })

    # 3. Known-issue matches (helps triage: "is this a new bug or a known one?")
    ki_hits = {}
    for t in open_tickets:
        ki_id, ki = _matches_known_issue(t)
        if ki_id:
            ki_hits.setdefault(ki_id, []).append(t["ticket_id"])
    for ki_id, ticket_ids in ki_hits.items():
        ki = config.KNOWN_ISSUES[ki_id]
        signals.append({
            "type": "known_issue_match", "severity": "info",
            "ticket_id": ", ".join(ticket_ids), "account_id": None,
            "title": f"{len(ticket_ids)} open ticket(s) match known issue {ki_id}: {ki['title']}",
            "detail": f"Status: {ki['status']}. Tickets: {', '.join(ticket_ids)}. Consider linking rather than re-investigating from scratch.",
        })

    # 4. Recurring pattern for the same account (open + historical)
    by_account = {}
    for t in tickets:
        by_account.setdefault(t["account_id"], []).append(t)
    for acct_id, acct_tickets in by_account.items():
        keyword_hits = {}
        for t in acct_tickets:
            ki_id, _ = _matches_known_issue(t)
            if ki_id:
                keyword_hits.setdefault(ki_id, []).append(t["ticket_id"])
        for ki_id, ids in keyword_hits.items():
            if len(ids) >= 2:
                signals.append({
                    "type": "recurring_account_issue", "severity": "warning",
                    "ticket_id": ", ".join(ids), "account_id": acct_id,
                    "title": f"Recurring issue for {acct_id}: {config.KNOWN_ISSUES[ki_id]['title']}",
                    "detail": f"{acct_id} has raised this {len(ids)} times ({', '.join(ids)}), including past "
                               f"tickets. Consider proactive outreach instead of waiting for the next report.",
                })

    # 5. Historical resolutions worth re-checking against current policy
    for t in tickets:
        if t.get("historical_resolution"):
            signals.append({
                "type": "historical_resolution_flag", "severity": "info",
                "ticket_id": t["ticket_id"], "account_id": t["account_id"],
                "title": f"Historical resolution on {t['ticket_id']} should not be reused as-is",
                "detail": f"Past guidance: \"{t['historical_resolution']}\" -- verify against current policy/SOP "
                           f"before applying this logic to a new case; it may be outdated or inaccurate.",
            })

    order_severity = {"critical": 0, "warning": 1, "info": 2}
    signals.sort(key=lambda s: order_severity.get(s["severity"], 3))

    return {
        "generated_at": datetime.now().isoformat(),
        "snapshot_time": config.SNAPSHOT_TIME.isoformat(),
        "open_ticket_count": len(open_tickets),
        "signal_count": len(signals),
        "signals": signals,
    }
