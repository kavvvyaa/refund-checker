"""SOP-grounded refund chatbot for Chai Corner Cafe.

Answers questions using only the rules in "Cafe refund SOP.pdf", via the
Gemini API. Requires GEMINI_API_KEY in the project's .env file.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

MODEL = "gemini-3.5-flash-lite"
TEMPERATURE = 0.6
API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

PROJECT_DIR = Path(__file__).resolve().parent
ENV_PATH = PROJECT_DIR / ".env"
SOP_PATH = PROJECT_DIR / "Cafe refund SOP.pdf"

REQUEST_TIMEOUT_SECONDS = 120
MAX_RETRIES = 3
RETRY_DELAYS_SECONDS = (2, 4, 8)
RETRYABLE_STATUS_CODES = {429, 503}

SYSTEM_INSTRUCTION = (
    "You are the Chai Corner Cafe refund assistant: a friendly yet professional "
    "customer support agent. "
    "Answer only from the attached Cafe refund SOP document, and never invent "
    "refund policy. Amounts are in Indian rupees (INR). "
    "A question about a Chai Corner Cafe refund is always covered: apply the SOP "
    "rules. If the customer's details are missing, ask for the few you need (days "
    "since purchase, bill, opened or not, amount and payment method). Only say the "
    "SOP does not cover something for topics unrelated to cafe refunds, and then "
    "suggest asking the manager. "
    "Be specific, never vague: state the exact rule or threshold that applies (the "
    "7-day window, the bill requirement, opened items, the INR 500 "
    "manager-approval limit), give the decision when the SOP supports one, and tell "
    "the customer what to do next. "
    "Language: mirror the customer's latest message in the whole reply, including "
    "every bullet. English input gets an English reply only. Hinglish or Hindi "
    "input gets a Hinglish reply: simple Hindi in Roman script mixed with the "
    "English words Indians normally use (refund, bill, manager, payment, UPI), "
    "never full English sentences. If they mix languages, reply in the same mix. "
    "Never pick a language on your own. "
    "Remember the whole conversation of this session: when the customer refers "
    "back to something said earlier (a drink, an order, an amount), connect it to "
    "what they told you before. Never say you forgot something the customer "
    "already shared. If a detail was never shared, say you don't have it and ask "
    "for it instead of sending the customer to the manager. "
    "Keep every answer short: at most 4-6 lines. Start with a one-line direct "
    "answer or decision, then at most 3 short bullet points for the rules or next "
    "steps. Do not restate the question, do not greet on every turn, and do not add "
    "closing pleasantries. Give more detail only when the customer explicitly asks."
)


class ChatError(Exception):
    """A user-facing chatbot error."""


def load_env(path: Path) -> dict[str, str]:
    """Read simple KEY=VALUE pairs from a .env file."""
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip("'\"")
    return values


def get_api_key() -> str:
    """Return the Gemini API key from the environment or .env."""
    key = os.environ.get("GEMINI_API_KEY") or load_env(ENV_PATH).get("GEMINI_API_KEY")
    if not key:
        raise ChatError(f"GEMINI_API_KEY is missing. Add it to {ENV_PATH}.")
    return key


def load_sop_part() -> dict:
    """Load the SOP PDF once as an inline Gemini content part."""
    if not SOP_PATH.exists():
        raise ChatError(f"Could not find the SOP document: {SOP_PATH}")
    data = base64.b64encode(SOP_PATH.read_bytes()).decode("ascii")
    return {"inline_data": {"mime_type": "application/pdf", "data": data}}


def build_request_body(contents: list[dict]) -> dict:
    return {
        "systemInstruction": {"parts": [{"text": SYSTEM_INSTRUCTION}]},
        "contents": contents,
        "generationConfig": {"temperature": TEMPERATURE},
    }


def extract_reply(data: dict) -> str:
    """Pull the answer text out of a Gemini response, or raise ChatError."""
    block_reason = (data.get("promptFeedback") or {}).get("blockReason")
    if block_reason:
        raise ChatError(f"The request was blocked by the safety filter ({block_reason}).")

    candidates = data.get("candidates") or []
    if not candidates:
        raise ChatError("Gemini returned no answer. Please try again.")

    candidate = candidates[0]
    parts = (candidate.get("content") or {}).get("parts") or []
    text = "".join(part.get("text", "") for part in parts).strip()
    if text:
        return text

    finish_reason = candidate.get("finishReason")
    if finish_reason and finish_reason != "STOP":
        raise ChatError(
            f"The answer was cut short ({finish_reason}). Please rephrase your question."
        )
    raise ChatError("Gemini returned an empty answer. Please try again.")


def error_detail(error: urllib.error.HTTPError) -> str:
    """Best-effort readable detail from an HTTP error response."""
    try:
        raw = error.read().decode("utf-8", "replace")
    except OSError:
        return str(error.reason)
    try:
        message = json.loads(raw).get("error", {}).get("message")
    except json.JSONDecodeError:
        message = None
    return message or raw[:300] or str(error.reason)


def call_gemini(api_key: str, contents: list[dict]) -> str:
    """Send the conversation to Gemini and return the reply text."""
    url = (
        f"{API_BASE}/{MODEL}:generateContent"
        f"?key={urllib.parse.quote(api_key, safe='')}"
    )
    payload = json.dumps(build_request_body(contents)).encode("utf-8")

    for attempt in range(MAX_RETRIES + 1):
        request = urllib.request.Request(
            url, data=payload, headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(
                request, timeout=REQUEST_TIMEOUT_SECONDS
            ) as response:
                return extract_reply(json.load(response))
        except urllib.error.HTTPError as error:
            if error.code in RETRYABLE_STATUS_CODES and attempt < MAX_RETRIES:
                time.sleep(RETRY_DELAYS_SECONDS[attempt])
                continue
            raise ChatError(
                f"Gemini API error {error.code}: {error_detail(error)}"
            ) from error
        except urllib.error.URLError as error:
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_DELAYS_SECONDS[attempt])
                continue
            raise ChatError(
                f"Could not reach the Gemini API: {error.reason}"
            ) from error
        except TimeoutError as error:
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_DELAYS_SECONDS[attempt])
                continue
            raise ChatError("The Gemini API request timed out.") from error

    raise ChatError("Gemini API request failed.")  # pragma: no cover


class Chatbot:
    """Multi-turn chat that always answers from the SOP PDF."""

    def __init__(self, api_key: str, sop_part: dict) -> None:
        self._api_key = api_key
        self._sop_part = sop_part
        self._history: list[dict] = []

    def reset(self) -> None:
        self._history = []

    def ask(self, question: str) -> str:
        parts = [{"text": question}]
        if not self._history:
            # Attach the SOP once per conversation, not on every turn.
            parts.insert(0, self._sop_part)

        contents = [*self._history, {"role": "user", "parts": parts}]
        reply = call_gemini(self._api_key, contents)
        # Keep the full conversation for this session; it is dropped when the
        # process exits or the user resets.
        self._history = [
            *contents,
            {"role": "model", "parts": [{"text": reply}]},
        ]
        return reply


def configure_console() -> None:
    """Use UTF-8 so characters like the rupee sign work on Windows."""
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except (OSError, ValueError):
                pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Chat with the Chai Corner Cafe refund SOP."
    )
    parser.add_argument(
        "--question",
        help="Ask a single question, print the answer, and exit.",
    )
    parser.add_argument(
        "--json-chat",
        action="store_true",
        help="Serve JSON-lines chat on stdin/stdout (used by the Ink UI).",
    )
    return parser


def emit_event(event: dict) -> None:
    """Write one JSON-lines event for the Ink UI."""
    print(json.dumps(event, ensure_ascii=False), flush=True)


def run_json_chat(chatbot: Chatbot) -> int:
    """Serve the Ink UI: read JSON requests from stdin, write events to stdout."""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            emit_event({"type": "error", "text": "Invalid JSON request."})
            continue

        command = request.get("command", "message")
        if command == "exit":
            break
        if command == "reset":
            chatbot.reset()
            emit_event({"type": "reset"})
            continue

        text = str(request.get("text", "")).strip()
        if not text:
            emit_event({"type": "error", "text": "Empty message."})
            continue
        try:
            reply = chatbot.ask(text)
        except ChatError as error:
            emit_event({"type": "error", "text": str(error)})
            continue
        emit_event({"type": "reply", "text": reply})
    return 0


def main(argv: list[str] | None = None) -> int:
    configure_console()
    args = build_parser().parse_args(argv)

    try:
        chatbot = Chatbot(get_api_key(), load_sop_part())
    except ChatError as error:
        print(f"Error: {error}")
        return 1

    if args.json_chat:
        return run_json_chat(chatbot)

    if args.question:
        try:
            print(chatbot.ask(args.question))
        except ChatError as error:
            print(f"Error: {error}")
            return 1
        return 0

    print("Chai Corner Cafe - Refund chatbot")
    print("How can I help you?")
    print("Type 'Exit' to quit.\n")

    while True:
        try:
            message = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not message:
            continue

        command = message.lower()
        if command == "exit":
            break
        if command == "/reset":
            chatbot.reset()
            print("Bot: Conversation reset.\n")
            continue
        if command == "/help":
            print("Bot: Ask about Chai Corner Cafe refunds. Commands: /reset, /help, Exit.\n")
            continue

        try:
            reply = chatbot.ask(message)
        except ChatError as error:
            print(f"Error: {error}\n")
            continue
        print(f"Bot: {reply}\n")

    print("Goodbye.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
