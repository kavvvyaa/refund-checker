# AGENTS.md

## Project overview
Simple Python helper for Chai Corner Cafe refund decisions. The business rules come from `Cafe refund SOP.pdf`.

## Files
- `refund.py` — refund decision logic and a small CLI.
- `Cafe refund SOP.pdf` — source SOP (business reference).

## Refund rules (from SOP)
1. A refund is allowed only within 7 days of purchase.
2. The customer must show the bill.
3. Food or drink that has been opened gets no refund.
4. Refunds above INR 500 need manager approval.

**Decision**
- If any of rules 1-3 fails: **Reject**.
- If rules 1-3 pass and the amount is above INR 500: **Ask manager**.
- Otherwise: **Approve**.

Refunds are paid back the same way the customer paid (cash or UPI).

## How to run
Requires Python 3.10+.

Interactive questionnaire (4 questions):

```powershell
python refund.py
```

Questions asked:
1. How many days ago was the purchase?
2. Does the customer have the bill? (yes/no)
3. Has the food or drink been opened? (yes/no)
4. What is the refund amount and payment method? (e.g. `450 cash`)

Non-interactive (CLI flags) mode is also supported:

```powershell
python refund.py --days-since-purchase 2 --has-bill --amount 450 --payment-method cash
python refund.py --days-since-purchase 1 --has-bill --amount 600 --payment-method upi
```

## Development notes
- Keep the project dependency-free (standard library only).
- Keep `refund.py` as the single source of truth for refund decision logic.
- When changing rules, update both `refund.py` and this file to match the SOP.
- Prefer small, readable functions and explicit names over extra abstractions.
