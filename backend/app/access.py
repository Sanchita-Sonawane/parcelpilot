"""
Mock authentication / access control.

Design principle (per assessment requirement #2): access control is enforced here,
in the data/tool layer, and NOT left to model instructions. Every tool implementation
in tools_impl.py takes a UserContext and filters/rejects based on it -- regardless of
what the model asks for. A customer session can never retrieve another account's data,
even if the model is somehow prompted to try.
"""
from dataclasses import dataclass
from typing import Optional

from .data_loader import structured_store


class AccessDenied(Exception):
    pass


@dataclass
class UserContext:
    role: str  # "customer" | "internal_support" | "internal_manager"
    account_id: Optional[str] = None  # required and fixed for role == "customer"
    display_name: str = ""

    @property
    def is_internal(self) -> bool:
        return self.role in ("internal_support", "internal_manager")

    @property
    def allowed_doc_scopes(self) -> set:
        """Which document 'scope' tags this user may retrieve chunks from."""
        if self.is_internal:
            return {"global", "ACCT-001", "ACCT-002"}  # internal sees all contracts
        return {"global", self.account_id}

    def assert_can_access_account(self, account_id: str):
        if self.is_internal:
            return
        if account_id != self.account_id:
            raise AccessDenied(
                f"Access denied: this session is scoped to account {self.account_id} "
                f"and may not access data for {account_id}."
            )

    def assert_can_act(self):
        """Only internal roles may create escalations / tasks / ticket updates."""
        if not self.is_internal:
            raise AccessDenied(
                "Access denied: customer sessions cannot create internal actions directly. "
                "This request should be escalated to a human support agent instead."
            )


def build_context(role: str, account_id: Optional[str]) -> UserContext:
    if role == "customer":
        if not account_id or not structured_store.get_account(account_id):
            raise AccessDenied("Invalid or missing account for customer session.")
        return UserContext(role="customer", account_id=account_id,
                            display_name=structured_store.get_account(account_id)["account_name"])
    elif role in ("internal_support", "internal_manager"):
        return UserContext(role=role, account_id=None, display_name="ParcelPilot Staff")
    else:
        raise AccessDenied(f"Unknown role: {role}")
