"""Append-only decision log for the Chai Corner Cafe refund chatbot.

Every final refund decision is written as a row in a boxed table in a daily
text file under logs/ (logs/YYYY-MM-DD.txt). Logs are never deleted or
rotated: each day gets its own file and existing entries are preserved.
"""

from __future__ import annotations

import sys
import textwrap
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from refund_actions import RefundDetails

PROJECT_DIR = Path(__file__).resolve().parent
LOG_DIR = PROJECT_DIR / "logs"

# (heading, content width) for each column. Content wider than its column is
# wrapped inside the cell so every border line stays aligned.
COLUMNS = (
    ("Time", 19),
    ("Customer Input", 44),
    ("Decision", 11),
    ("Action", 27),
)


def log_decision(
    details: "RefundDetails | None",
    decision: str,
    action: str,
    *,
    customer_email: str | None = None,
    when: datetime | None = None,
    log_dir: Path = LOG_DIR,
) -> Path | None:
    """Add one decision row to today's boxed table; return the file path.

    Never raises: a logging problem must not break the refund flow.
    """
    moment = when or datetime.now()
    path = log_dir / f"{moment:%Y-%m-%d}.txt"
    cells = [
        f"{moment:%Y-%m-%d %H:%M:%S}",
        _customer_input(details, decision, customer_email),
        decision,
        action,
    ]
    row_lines = _render_row(cells)
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        lines = _existing_lines(path)
        lines.extend(row_lines)
        lines.append(_border())
        with path.open("w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
    except OSError as error:
        print(f"Warning: could not write the decision log: {error}", file=sys.stderr)
        return None
    return path


def _existing_lines(path: Path) -> list[str]:
    """Return the current table lines without its closing border."""
    if not path.exists() or path.stat().st_size == 0:
        return [_border(), _render_row([name for name, _ in COLUMNS])[0], _border()]

    lines = path.read_text(encoding="utf-8").splitlines()
    while lines and not lines[-1].strip():
        lines.pop()
    if not _is_box_table(lines):
        # Preserve any legacy text and start a fresh boxed table below it.
        return [*lines, "", _border(), _render_row([name for name, _ in COLUMNS])[0], _border()]

    lines.pop()  # closing border; it is rewritten after the new row
    has_rows = len(lines) > 3
    if has_rows:
        lines.append(_border())
    return lines


def _is_box_table(lines: list[str]) -> bool:
    """True when the file ends with a boxed table created by this module."""
    if len(lines) < 4 or lines[-1] != _border():
        return False
    return any(line.startswith("| Time") for line in lines)


def _border() -> str:
    return "+" + "+".join("-" * (width + 2) for _, width in COLUMNS) + "+"


def _render_row(cells: list[str]) -> list[str]:
    wrapped = [
        _wrap(cell, width)
        for cell, (_, width) in zip(cells, COLUMNS)
    ]
    height = max(len(column) for column in wrapped)
    lines: list[str] = []
    for index in range(height):
        parts = []
        for column, (_, width) in zip(wrapped, COLUMNS):
            text = column[index] if index < len(column) else ""
            parts.append(f" {text:<{width}} ")
        lines.append("|" + "|".join(parts) + "|")
    return lines


def _wrap(text: object, width: int) -> list[str]:
    """Wrap cell text to its column width without crossing any border."""
    source = str(text).replace("\r\n", "\n").replace("\r", "\n")
    lines: list[str] = []
    for raw in source.split("\n"):
        cleaned = _one_line(raw)
        if not cleaned:
            lines.append("")
            continue
        lines.extend(
            textwrap.wrap(
                cleaned,
                width=width,
                break_long_words=True,
                break_on_hyphens=False,
            )
            or [""]
        )
    return lines or [""]


def _customer_input(
    details: "RefundDetails | None",
    decision: str,
    customer_email: str | None,
) -> str:
    parts = [
        f"Days since purchase: {_days_text(details)}",
        f"Has bill: {_bool_text(getattr(details, 'has_bill', None))}",
        f"Product opened: {_bool_text(getattr(details, 'is_opened', None))}",
        f"Price: {_amount_text(getattr(details, 'amount_inr', None))}",
    ]
    if _one_line(decision).lower() == "approve":
        email = _one_line(customer_email) if customer_email else "Not provided"
        parts.append(f"Customer email: {email}")
    return "\n".join(parts)


def _days_text(details: "RefundDetails | None") -> str:
    value = getattr(details, "days_since_purchase", None)
    return "Not shared" if value is None else str(value)


def _bool_text(value: bool | None) -> str:
    if value is None:
        return "Not shared"
    return "Yes" if value else "No"


def _amount_text(value: float | None) -> str:
    if value is None:
        return "Not shared"
    return f"INR {value:g}"


def _one_line(text: str) -> str:
    """Collapse whitespace so a cell value stays on one logical line."""
    return " ".join(str(text).split())
