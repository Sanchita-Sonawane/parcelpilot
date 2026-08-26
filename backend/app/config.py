"""
Static configuration: source authority metadata, snapshot time, model settings.

Source precedence (encoded here, and reinforced in the agent's system prompt):
  1. Signed customer agreement (highest authority, account-specific)
  2. Current support policy / current SOP / current product docs
  3. Historical tickets (context only -- may be wrong, never authoritative)
  Deprecated documents are never used to answer current questions.
"""
import os
from datetime import datetime
from zoneinfo import ZoneInfo

# Dataset snapshot time, from the workbook README sheet. All "now" / elapsed-time
# calculations use this instead of the wall-clock time, per assessment instructions.
SNAPSHOT_TIME = datetime(2026, 8, 16, 11, 0, tzinfo=ZoneInfo("Asia/Kolkata"))

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
AGENT_MODEL = os.environ.get("AGENT_MODEL", "claude-sonnet-4-6")
MAX_AGENT_TOOL_ITERATIONS = 8

DOCS_DIR = os.path.join(os.path.dirname(__file__), "..", "data", "docs")
XLSX_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "ParcelPilot_Assessment_Data.xlsx")

# authority_rank: lower number = higher authority
# status: CURRENT | DEPRECATED
# scope: "global" (applies to all accounts) or an account_id (contract, applies only to that account)
DOCUMENT_METADATA = {
    "01_Support_Policy_v3_CURRENT.pdf": {
        "title": "Support Policy v3",
        "doc_type": "policy",
        "status": "CURRENT",
        "authority_rank": 2,
        "scope": "global",
        "effective_date": "2026-05-01",
    },
    "02_Support_Policy_v2_DEPRECATED.pdf": {
        "title": "Support Policy v2",
        "doc_type": "policy",
        "status": "DEPRECATED",
        "authority_rank": 99,  # never authoritative for current questions
        "scope": "global",
        "effective_date": "2025-01-01",
    },
    "03_Cancellation_and_Service_Credit_SOP_v4.pdf": {
        "title": "Cancellation & Service Credit SOP v4",
        "doc_type": "sop",
        "status": "CURRENT",
        "authority_rank": 2,
        "scope": "global",
        "effective_date": "2026-06-15",
    },
    "04_Product_Operations_Guide_and_Known_Issues.pdf": {
        "title": "Product Operations Guide & Known Issues",
        "doc_type": "product_doc",
        "status": "CURRENT",
        "authority_rank": 3,
        "scope": "global",
        "effective_date": "2026-08-14",
    },
    "05_Northstar_Logistics_Enterprise_Agreement.pdf": {
        "title": "Northstar Logistics Enterprise Agreement",
        "doc_type": "contract",
        "status": "CURRENT",
        "authority_rank": 1,  # highest authority, but only within its scope
        "scope": "ACCT-001",
        "effective_date": "2026-01-01",
    },
    "06_LumenWorks_Service_Agreement.pdf": {
        "title": "LumenWorks Service Agreement",
        "doc_type": "contract",
        "status": "CURRENT",
        "authority_rank": 1,
        "scope": "ACCT-002",
        "effective_date": "2026-03-01",
    },
}

# ---------------------------------------------------------------------------
# Structured business rules parsed from the current policy / SOP / contracts.
# Kept as data (not re-derived by the LLM on every call) so calculations are
# deterministic and auditable. The source documents remain retrievable for
# citation/explanation -- this table exists so the *numbers* the agent uses
# in a calculation are never a model guess.
# ---------------------------------------------------------------------------

# Support Policy v3 (current), first-response targets in minutes, by plan/severity
DEFAULT_SLA_MINUTES = {
    "Enterprise": {"P1": 30, "P2": 120, "P3": 24 * 60},
    "Growth": {"P1": 120, "P2": 240, "P3": 2 * 24 * 60},
    "Standard": {"P1": 240, "P2": 24 * 60, "P3": 2 * 24 * 60},
}

# Cancellation & Service Credit SOP v4 (current) defaults
DEFAULT_CANCELLATION_FEE_INR = 250
DEFAULT_CANCELLATION_FEE_GRACE_MINUTES = 30
DEFAULT_SERVICE_CREDIT_DELAY_THRESHOLD_HOURS = 2
DEFAULT_SERVICE_CREDIT_CAP_INR = 500
DEFAULT_SERVICE_CREDIT_PCT = 0.10
MANAGER_APPROVAL_THRESHOLD_INR = 1000

# Contract overrides -- parsed from the signed agreements. Only present for
# accounts that have one in the data pack (ACCT-001, ACCT-002).
CONTRACT_TERMS = {
    "ACCT-001": {  # Northstar Logistics Enterprise Agreement
        "source_file": "05_Northstar_Logistics_Enterprise_Agreement.pdf",
        "sla_minutes": {"P1": 15, "P2": 60, "P3": 8 * 60},
        "cancellation_fee_waived_before_pickup": True,  # no fee, no time limit, while BOOKED
        "service_credit_monthly_cap_inr": 5000,
        "failed_pickup_credit_override": None,  # falls back to SOP default
    },
    "ACCT-002": {  # LumenWorks Service Agreement
        "source_file": "06_LumenWorks_Service_Agreement.pdf",
        "sla_minutes": {"P1": 120, "P2": 240, "P3": 2 * 24 * 60},
        "cancellation_fee_waived_before_pickup": False,  # SOP default applies
        "service_credit_monthly_cap_inr": None,
        "failed_pickup_credit_override": {
            "threshold_hours": 4,
            "fixed_credit_inr": 300,
        },
    },
}

# Known product issues, for the proactive-detection rule engine and for
# grounding "is this a known bug?" answers instead of guessing.
KNOWN_ISSUES = {
    "KI-208": {
        "title": "Bulk Upload failures on large CSVs",
        "status": "Investigating",
        "keywords": ["bulk upload", "csv", "upload fail"],
        "opened": "2026-08-10",
    },
    "KI-211": {
        "title": "SwiftShip pickup webhook delay",
        "status": "Monitoring",
        "keywords": ["still shows booked", "webhook", "shows booked after"],
        "opened": "2026-08-12",
    },
    "KI-176": {
        "title": "Address validation",
        "status": "Resolved",
        "keywords": ["address validation"],
        "opened": None,
    },
}
