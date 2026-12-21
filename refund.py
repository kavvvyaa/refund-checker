"""Refund decision helper for Chai Corner Cafe.

This module implements the customer refund rules defined in
"Cafe refund SOP.pdf".
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from enum import Enum

REFUND_WINDOW_DAYS = 7
MANAGER_APPROVAL_THRESHOLD_INR = 500


class PaymentMethod(str, Enum):
    """Supported payment methods. Refunds are returned via the same method."""

    CASH = "cash"
    UPI = "upi"


class Decision(str, Enum):
    """Possible outcomes for a refund request."""

    APPROVE = "Approve"
    ASK_MANAGER = "Ask manager"
    REJECT = "Reject"


@dataclass(frozen=True)
class RefundRequest:
    """Input details needed to evaluate a refund request."""

    days_since_purchase: int
    has_bill: bool
    is_opened: bool
    amount_inr: float
    payment_method: PaymentMethod


@dataclass(frozen=True)
class RefundResult:
    """Decision returned by the SOP evaluation."""

    decision: Decision
    reason: str
    refund_method: PaymentMethod | None = None


def evaluate_refund(request: RefundRequest) -> RefundResult:
    """Evaluate a refund request against the cafe SOP.

    Rules:
    1. Refund is allowed only within 7 days of purchase.
    2. Customer must show the bill.
    3. Opened food or drink gets no refund.
    4. Refunds above INR 500 need manager approval.
    """
    validation_error = _validate_request(request)
    if validation_error:
        return RefundResult(Decision.REJECT, validation_error)

    if request.days_since_purchase > REFUND_WINDOW_DAYS:
        return RefundResult(
            Decision.REJECT,
            f"Purchase is older than {REFUND_WINDOW_DAYS} days.",
        )

    if not request.has_bill:
        return RefundResult(Decision.REJECT, "Customer must show the bill.")

    if request.is_opened:
        return RefundResult(
            Decision.REJECT,
            "Opened food or drink is not eligible for a refund.",
        )

    if request.amount_inr > MANAGER_APPROVAL_THRESHOLD_INR:
        return RefundResult(
            Decision.ASK_MANAGER,
            f"Amount exceeds INR {MANAGER_APPROVAL_THRESHOLD_INR} and needs manager approval.",
            refund_method=request.payment_method,
        )

    return RefundResult(
        Decision.APPROVE,
        "Request meets SOP rules.",
        refund_method=request.payment_method,
    )


def _validate_request(request: RefundRequest) -> str | None:
    if request.days_since_purchase < 0:
        return "Days since purchase cannot be negative."
    if request.amount_inr < 0:
        return "Refund amount cannot be negative."
    return None


def _prompt(text: str) -> str:
    try:
        return input(text)
    except EOFError:
        print()
        raise SystemExit(1)


def prompt_int(prompt: str) -> int:
    """Prompt for a non-negative whole number."""
    while True:
        raw = _prompt(prompt).strip()
        try:
            value = int(raw)
        except ValueError:
            print("Please enter a whole number (e.g. 2).")
            continue
        if value < 0:
            print("Please enter 0 or a positive number.")
            continue
        return value


def prompt_yes_no(prompt: str) -> bool:
    """Prompt for a yes/no answer."""
    while True:
        raw = _prompt(prompt).strip().lower()
        if raw in {"y", "yes"}:
            return True
        if raw in {"n", "no"}:
            return False
        print("Please answer yes or no.")


def prompt_amount_and_method(prompt: str) -> tuple[float, PaymentMethod]:
    """Prompt for a refund amount and payment method (e.g. '450 cash')."""
    valid_methods = "/".join(method.value for method in PaymentMethod)
    while True:
        raw = _prompt(prompt).strip().replace(",", "")
        parts = raw.split()
        if len(parts) != 2:
            print(
                f"Please enter amount and payment method (e.g. 450 cash). "
                f"Options: {valid_methods}."
            )
            continue

        amount_raw, method_raw = parts
        try:
            amount = float(amount_raw)
        except ValueError:
            print("Please enter a valid amount (e.g. 450).")
            continue
        if amount < 0:
            print("Amount cannot be negative.")
            continue

        try:
            method = PaymentMethod(method_raw.lower())
        except ValueError:
            print(f"Payment method must be: {valid_methods}.")
            continue

        return amount, method


def run_questionnaire() -> RefundRequest:
    """Ask 4 simple questions and build a RefundRequest."""
    print("Chai Corner Cafe - Refund check")
    print("Answer the following questions:\n")

    days_since_purchase = prompt_int("1. How many days ago was the purchase? ")
    has_bill = prompt_yes_no("2. Does the customer have the bill? (yes/no) ")
    is_opened = prompt_yes_no("3. Has the food or drink been opened? (yes/no) ")
    amount_inr, payment_method = prompt_amount_and_method(
        "4. What is the refund amount and payment method? (e.g. 450 cash) "
    )

    return RefundRequest(
        days_since_purchase=days_since_purchase,
        has_bill=has_bill,
        is_opened=is_opened,
        amount_inr=amount_inr,
        payment_method=payment_method,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Evaluate a Chai Corner Cafe refund request using the SOP rules."
    )
    parser.add_argument(
        "--days-since-purchase",
        type=int,
        required=True,
        help="Number of days since the purchase.",
    )
    parser.add_argument(
        "--has-bill",
        action="store_true",
        help="Include this flag when the customer has shown the bill.",
    )
    parser.add_argument(
        "--opened",
        action="store_true",
        help="Include this flag when the food or drink was opened.",
    )
    parser.add_argument(
        "--amount",
        type=float,
        required=True,
        help="Refund amount in INR.",
    )
    parser.add_argument(
        "--payment-method",
        choices=[method.value for method in PaymentMethod],
        required=True,
        help="Original payment method; refunds are returned the same way.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print the decision as JSON (used by the terminal UI).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args_list = sys.argv[1:] if argv is None else argv
    if not args_list:
        request = run_questionnaire()
        print()
        as_json = False
    else:
        args = build_parser().parse_args(argv)
        request = RefundRequest(
            days_since_purchase=args.days_since_purchase,
            has_bill=args.has_bill,
            is_opened=args.opened,
            amount_inr=args.amount,
            payment_method=PaymentMethod(args.payment_method),
        )
        as_json = args.json

    result = evaluate_refund(request)

    if as_json:
        print(
            json.dumps(
                {
                    "decision": result.decision.value,
                    "reason": result.reason,
                    "refund_method": (
                        result.refund_method.value if result.refund_method else None
                    ),
                }
            )
        )
        return 0

    print(f"Decision: {result.decision.value}")
    print(f"Reason: {result.reason}")
    if result.refund_method is not None:
        print(f"Refund method: {result.refund_method.value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
