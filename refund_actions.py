"""Refund decision actions for the Chai Corner Cafe chatbot.

The AI only extracts the conversation into a JSON payload. This module
validates that payload, lets refund.py make the final SOP decision, and
builds or sends the customer and manager emails.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from mailer import MailSettings, send_email
from refund import Decision, PaymentMethod, RefundRequest, evaluate_refund

CUSTOMER_EMAIL_SUBJECT = "Your Chai Corner Cafe refund has been processed"
MANAGER_EMAIL_SUBJECT = "Refund query needs manager approval"

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_DECISION_ALIASES = {
    "approve": Decision.APPROVE,
    "approved": Decision.APPROVE,
    "reject": Decision.REJECT,
    "rejected": Decision.REJECT,
    "ask_manager": Decision.ASK_MANAGER,
    "ask manager": Decision.ASK_MANAGER,
    "manager": Decision.ASK_MANAGER,
}
_TRUE_WORDS = {"yes", "y", "true", "haan", "han", "ha"}
_FALSE_WORDS = {"no", "n", "false", "nahi", "nahin", "na"}


def split_decision(reply: str) -> tuple[str, dict[str, Any] | None]:
    """Split a Gemini reply into visible text and its refund-decision JSON."""
    decoder = json.JSONDecoder()
    found: tuple[int, int, dict[str, Any]] | None = None
    for match in re.finditer(r"\{", reply):
        try:
            payload, end = decoder.raw_decode(reply, match.start())
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict) and payload.get("type") == "refund_decision":
            found = (match.start(), end, payload)

    if found is None:
        return clean_reply(reply), None

    start, end, payload = found
    visible = (reply[:start] + reply[end:]).strip()
    # Drop the now-empty code fence around the removed JSON block.
    visible = re.sub(r"```(?:json)?\s*```", "", visible).strip()
    return clean_reply(visible), payload


def clean_reply(text: str) -> str:
    """Tidy a reply: no trailing spaces, duplicate bullets or blank runs."""
    lines: list[str] = []
    for raw in text.strip().splitlines():
        line = raw.rstrip()
        if not line:
            if lines and lines[-1]:
                lines.append("")
            continue
        if line.startswith(("*", "-", "•")) and lines and line == lines[-1]:
            continue
        lines.append(line)
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)


def is_valid_email(value: str) -> bool:
    """Return True for a simple, plausible email address."""
    return bool(_EMAIL_RE.fullmatch(value.strip()))


@dataclass(frozen=True)
class RefundDetails:
    """Refund details extracted from the chat; None means not shared."""

    days_since_purchase: int | None = None
    has_bill: bool | None = None
    is_opened: bool | None = None
    amount_inr: float | None = None
    payment_method: PaymentMethod | None = None

    def missing(self) -> list[str]:
        """Human-readable names of the details still needed for a decision."""
        missing: list[str] = []
        if self.days_since_purchase is None:
            missing.append("days since purchase")
        if self.has_bill is None:
            missing.append("whether the customer has the bill")
        if self.is_opened is None:
            missing.append("whether the food or drink was opened")
        if self.amount_inr is None:
            missing.append("refund amount")
        if self.payment_method is None:
            missing.append("payment method (cash or upi)")
        return missing

    def to_request(self) -> RefundRequest | None:
        """Build a RefundRequest, or None while details are missing."""
        if self.missing():
            return None
        assert self.days_since_purchase is not None
        assert self.has_bill is not None
        assert self.is_opened is not None
        assert self.amount_inr is not None
        assert self.payment_method is not None
        return RefundRequest(
            days_since_purchase=self.days_since_purchase,
            has_bill=self.has_bill,
            is_opened=self.is_opened,
            amount_inr=self.amount_inr,
            payment_method=self.payment_method,
        )

    def summary_lines(self) -> list[str]:
        """Lines used in the customer and manager emails."""
        return [
            f"Days since purchase: {_text(self.days_since_purchase)}",
            f"Bill shown: {_text(self.has_bill)}",
            f"Food or drink opened: {_text(self.is_opened)}",
            f"Amount: {_amount_text(self.amount_inr)}",
            f"Payment method: {_text(self.payment_method)}",
        ]


@dataclass(frozen=True)
class DecisionResult:
    """A normalized decision: refund.py's verdict when details are complete."""

    decision: Decision
    reason: str
    details: RefundDetails
    request: RefundRequest | None


def resolve_decision(payload: dict[str, Any]) -> DecisionResult | None:
    """Normalize the AI payload and let refund.py make the final decision."""
    details = parse_details(payload.get("details"))
    ai_reason = str(payload.get("reason") or "").strip()
    request = details.to_request()
    if request is not None:
        result = evaluate_refund(request)
        return DecisionResult(result.decision, result.reason, details, request)

    ai_decision = normalize_decision(payload.get("decision"))
    if ai_decision is None:
        return None
    return DecisionResult(ai_decision, ai_reason, details, None)


def parse_details(raw: Any) -> RefundDetails:
    """Read the AI's details object defensively; bad values become None."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            raw = {}
    data = raw if isinstance(raw, dict) else {}
    return RefundDetails(
        days_since_purchase=_as_int(data.get("days_since_purchase")),
        has_bill=_as_bool(data.get("has_bill")),
        is_opened=_as_bool(data.get("is_opened")),
        amount_inr=_as_amount(data.get("amount_inr")),
        payment_method=_as_payment_method(data.get("payment_method")),
    )


def normalize_decision(value: Any) -> Decision | None:
    """Map the AI's decision word onto the refund.py Decision enum."""
    if not isinstance(value, str):
        return None
    return _DECISION_ALIASES.get(value.strip().lower())


def customer_email_body(details: RefundDetails) -> str:
    """The confirmation email sent to the customer."""
    lines = [
        "Hi,",
        "",
        "Your refund has been successfully processed.",
        "",
        "Refund details:",
        *(f"- {line}" for line in details.summary_lines()),
        "",
        "Thank you,",
        "Chai Corner Cafe",
    ]
    return "\n".join(lines)


def manager_email_body(details: RefundDetails, reason: str) -> str:
    """The approval request sent to the manager."""
    lines = [
        "Please handle this refund query.",
        "",
        "Refund details:",
        *(f"- {line}" for line in details.summary_lines()),
    ]
    if reason:
        lines.extend(["", f"Reason: {reason}"])
    lines.extend(["", "Chai Corner Cafe refund assistant"])
    return "\n".join(lines)


def send_customer_confirmation(
    settings: MailSettings, email: str, details: RefundDetails
) -> str:
    """Email the customer that the refund was processed; return the mail id."""
    return send_email(
        api_key=settings.api_key,
        sender=settings.sender,
        to=email,
        subject=CUSTOMER_EMAIL_SUBJECT,
        text=customer_email_body(details),
    )


def send_manager_query(
    settings: MailSettings, details: RefundDetails, reason: str
) -> str:
    """Email the manager about a refund needing approval; return the mail id."""
    return send_email(
        api_key=settings.api_key,
        sender=settings.sender,
        to=settings.manager_mail,
        subject=MANAGER_EMAIL_SUBJECT,
        text=manager_email_body(details, reason),
    )


def _text(value: Any) -> str:
    if value is None:
        return "not shared"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, PaymentMethod):
        return value.value
    return str(value)


def _amount_text(amount: float | None) -> str:
    if amount is None:
        return "not shared"
    return f"INR {amount:g}"


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float) and value.is_integer():
        return int(value) if value >= 0 else None
    if isinstance(value, str):
        match = re.fullmatch(r"\s*(\d+)\s*(?:days?)?\s*", value, re.IGNORECASE)
        if match:
            return int(match.group(1))
    return None


def _as_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        word = value.strip().lower()
        if word in _TRUE_WORDS:
            return True
        if word in _FALSE_WORDS:
            return False
    return None


def _as_amount(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value >= 0 else None
    if isinstance(value, str):
        cleaned = re.sub(r"[^0-9.]", "", value)
        try:
            amount = float(cleaned)
        except ValueError:
            return None
        return amount if amount >= 0 else None
    return None


def _as_payment_method(value: Any) -> PaymentMethod | None:
    if isinstance(value, PaymentMethod):
        return value
    if isinstance(value, str):
        word = value.strip().lower()
        if "upi" in word:
            return PaymentMethod.UPI
        if "cash" in word:
            return PaymentMethod.CASH
    return None
