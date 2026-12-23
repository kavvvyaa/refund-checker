"""Resend email client for the Chai Corner Cafe refund assistant.

Uses only the standard library so the Python side stays dependency-free.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

RESEND_ENDPOINT = "https://api.resend.com/emails"
REQUEST_TIMEOUT_SECONDS = 30
# Resend sits behind Cloudflare, which rejects urllib's default User-Agent
# ("Python-urllib/3.x") with 403 error code 1010. Name the client explicitly.
USER_AGENT = "chai-corner-refund/1.0"


class MailError(Exception):
    """A user-facing email error."""


@dataclass(frozen=True)
class MailSettings:
    """Resend credentials and addresses read from the environment."""

    api_key: str
    sender: str
    manager_mail: str


def send_email(
    *,
    api_key: str,
    sender: str,
    to: str,
    subject: str,
    text: str,
) -> str:
    """Send one plain-text email through Resend and return its id."""
    payload = {
        "from": _from_address(sender),
        "to": [to],
        "subject": subject,
        "text": text,
    }
    request = urllib.request.Request(
        RESEND_ENDPOINT,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(
            request, timeout=REQUEST_TIMEOUT_SECONDS
        ) as response:
            raw = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        raise MailError(
            f"Resend API error {error.code}: {_error_detail(error)}"
        ) from error
    except urllib.error.URLError as error:
        raise MailError(f"Could not reach the Resend API: {error.reason}") from error
    except TimeoutError as error:
        raise MailError("The Resend API request timed out.") from error

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = {}
    return str(data.get("id", "")) if isinstance(data, dict) else ""


def _from_address(sender: str) -> str:
    """Add the cafe name as a display name when the sender has none."""
    sender = sender.strip()
    if "<" in sender:
        return sender
    return f"Chai Corner Cafe <{sender}>"


def _error_detail(error: urllib.error.HTTPError) -> str:
    """Best-effort readable detail from a Resend error response."""
    try:
        raw = error.read().decode("utf-8", "replace")
    except OSError:
        return str(error.reason)
    try:
        body = json.loads(raw)
    except json.JSONDecodeError:
        body = None
    message = body.get("message") if isinstance(body, dict) else None
    return message or raw[:300] or str(error.reason)
