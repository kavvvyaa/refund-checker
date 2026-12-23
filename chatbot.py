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
from dataclasses import dataclass
from pathlib import Path

from decision_log import log_decision
from mailer import MailError, MailSettings
from refund import Decision
from refund_actions import (
    RefundDetails,
    is_valid_email,
    resolve_decision,
    send_customer_confirmation,
    send_manager_query,
    split_decision,
)

MODEL = "gemini-3.5-flash-lite"
TEMPERATURE = 0.6
API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

LANGUAGE_NAMES = {"en": "English", "hinglish": "Hinglish"}
_LANGUAGE_ALIASES = {
    "1": "en",
    "en": "en",
    "eng": "en",
    "english": "en",
    "2": "hinglish",
    "hi": "hinglish",
    "hindi": "hinglish",
    "hinglish": "hinglish",
}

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
    "rules. If the customer's details are missing, ask for them one at a time (days "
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
    "Collecting details: ask for at most one missing detail per reply, as one "
    "short question. A yes/no word (haan/nahi/yes/no) answers only the question you "
    "asked in your immediately previous message; never use it for another field. "
    "Treat 'X nahi, Y hai' as a correction of X's field: '200 nahi, 560 hai' "
    "corrects the amount and says nothing about whether the drink was opened. "
    "Keep every known detail unchanged until the customer explicitly talks about "
    "it, and never guess a detail: if it is unclear, leave it unknown and ask "
    "again. When the customer corrects a value, acknowledge the new value in one "
    "short phrase. "
    "Formatting: write for the customer, not a policy manual. Start with one direct "
    "sentence. Add at most 2 short bullet points only when they add something new, "
    "and never repeat the same rule in the sentence and the bullets. Do not restate "
    "details the customer just gave. Put a blank line before your next question. "
    "Keep it under 6 lines, friendly and professional, with no slang and no wall of "
    "text. Do not greet on every turn and do not add closing pleasantries. Give "
    "more detail only when the customer explicitly asks. "
    "When (and only when) you have reached a final refund decision, end your reply "
    "with exactly one fenced JSON code block in this shape and nothing after it: "
    '```json\n{"type": "refund_decision", "decision": "approve", "details": '
    '{"days_since_purchase": 2, "has_bill": true, "is_opened": false, '
    '"amount_inr": 450, "payment_method": "cash"}, "reason": "short reason"}\n``` '
    "decision is one of approve, reject or ask_manager. Use null for any detail "
    "the customer has not shared. The JSON keys and values stay in English even "
    "when the reply is Hinglish. Never include the customer's email in the JSON. "
    "Never include the block while you are still asking a question or missing "
    "details. The JSON block does not count toward the line limit."
)


class ChatError(Exception):
    """A user-facing chatbot error."""


MESSAGES = {
    "en": {
        "email_prompt": (
            "Your refund is approved. Please share your email ID so I can send "
            "you the confirmation (or /cancel)."
        ),
        "invalid_email": "Please enter a valid email address (or /cancel).",
        "email_cancelled": "Email sending cancelled.",
        "email_sent": "The refund confirmation has been sent to {email}.",
        "email_failed": "Could not send the confirmation email: {error}",
        "manager_sent": "The refund query has been emailed to the manager.",
        "manager_failed": "Could not email the manager: {error}",
        "missing_details": "To continue, please share: {missing}.",
        "rejected": (
            "Refund rejected: this request does not fit the Chai Corner Cafe "
            "refund rules."
        ),
    },
    "hinglish": {
        "email_prompt": (
            "Aapka refund approve ho gaya hai. Confirmation bhejne ke liye apni "
            "email ID share karein (ya /cancel)."
        ),
        "invalid_email": "Valid email address daalein (ya /cancel).",
        "email_cancelled": "Email bhejna cancel kar diya gaya.",
        "email_sent": "Refund confirmation {email} par bhej diya gaya hai.",
        "email_failed": "Confirmation email nahi bhej paaye: {error}",
        "manager_sent": "Refund query manager ko email kar di gayi hai.",
        "manager_failed": "Manager ko email nahi bhej paaye: {error}",
        "missing_details": "Aage badhne ke liye yeh details share karein: {missing}.",
        "rejected": (
            "Refund reject ho gaya: yeh request Chai Corner Cafe ke refund rules "
            "ke according nahi hai."
        ),
    },
}


def normalize_language(value: str) -> str | None:
    """Map a language name, code or menu number to 'en' or 'hinglish'."""
    return _LANGUAGE_ALIASES.get(value.strip().lower())


def language_instruction(language: str) -> str:
    """Tell Gemini which language the customer selected."""
    if language == "hinglish":
        return (
            "The customer selected Hinglish. Reply only in Hinglish: simple Hindi "
            "in Roman script mixed with the English words Indians normally use "
            "(refund, bill, manager, payment, UPI). Never reply in full English "
            "sentences, even if the customer writes in English. This selection "
            "overrides the earlier instruction to mirror the customer's language."
        )
    return (
        "The customer selected English. Reply only in English, even if the "
        "customer writes in Hindi or Hinglish. This selection overrides the "
        "earlier instruction to mirror the customer's language."
    )


@dataclass(frozen=True)
class ChatReply:
    """A chatbot answer plus the refund action it triggered."""

    text: str
    decision: str | None = None
    mail_sent_to: str | None = None
    needs_email: bool = False


@dataclass(frozen=True)
class PendingApproval:
    """An approved refund waiting for the customer's email address."""

    details: RefundDetails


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


def get_mail_settings() -> MailSettings:
    """Return the Resend settings from the environment or .env."""
    values = load_env(ENV_PATH)

    def read(name: str) -> str:
        return (os.environ.get(name) or values.get(name) or "").strip()

    settings = {
        "api_key": read("RESEND_API_KEY"),
        "sender": read("SENDER_MAIL"),
        "manager_mail": read("MANAGER_MAIL"),
    }
    missing = [name for name, value in settings.items() if not value]
    if missing:
        raise ChatError(
            f"Missing email settings: {', '.join(missing)}. Add them to {ENV_PATH}."
        )
    return MailSettings(**settings)


def load_sop_part() -> dict:
    """Load the SOP PDF once as an inline Gemini content part."""
    if not SOP_PATH.exists():
        raise ChatError(f"Could not find the SOP document: {SOP_PATH}")
    data = base64.b64encode(SOP_PATH.read_bytes()).decode("ascii")
    return {"inline_data": {"mime_type": "application/pdf", "data": data}}


def build_request_body(
    contents: list[dict], language: str | None = None
) -> dict:
    instruction = SYSTEM_INSTRUCTION
    if language:
        instruction = f"{instruction} {language_instruction(language)}"
    return {
        "systemInstruction": {"parts": [{"text": instruction}]},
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


def call_gemini(
    api_key: str, contents: list[dict], language: str | None = None
) -> str:
    """Send the conversation to Gemini and return the reply text."""
    url = (
        f"{API_BASE}/{MODEL}:generateContent"
        f"?key={urllib.parse.quote(api_key, safe='')}"
    )
    payload = json.dumps(build_request_body(contents, language)).encode("utf-8")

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

    def __init__(
        self, api_key: str, sop_part: dict, language: str | None = None
    ) -> None:
        self._api_key = api_key
        self._sop_part = sop_part
        self._language = language
        self._history: list[dict] = []
        self._pending_approval: PendingApproval | None = None

    def set_language(self, value: str) -> str | None:
        """Switch the reply language; return the normalized code or None."""
        language = normalize_language(value)
        if language is not None:
            self._language = language
        return language

    def reset(self) -> None:
        self._history = []
        self._pending_approval = None

    def ask(self, question: str) -> ChatReply:
        if self._pending_approval is not None:
            return self._handle_email_reply(question)

        parts = [{"text": question}]
        if not self._history:
            # Attach the SOP once per conversation, not on every turn.
            parts.insert(0, self._sop_part)

        contents = [*self._history, {"role": "user", "parts": parts}]
        reply = call_gemini(self._api_key, contents, self._language)
        # Keep the full conversation for this session; it is dropped when the
        # process exits or the user resets.
        self._history = [
            *contents,
            {"role": "model", "parts": [{"text": reply}]},
        ]

        visible, payload = split_decision(reply)
        if payload is None:
            return ChatReply(visible)
        return self._handle_decision(visible, payload)

    def _handle_email_reply(self, text: str) -> ChatReply:
        """Handle the customer's answer to the approval email prompt."""
        pending = self._pending_approval
        if pending is None:  # pragma: no cover - guarded by ask()
            return ChatReply("Please share your email address.")

        answer = text.strip()
        if answer.lower() == "/cancel":
            self._pending_approval = None
            log_decision(
                pending.details,
                Decision.APPROVE.value,
                "Customer cancelled; no confirmation email sent.",
            )
            return ChatReply(self._message("email_cancelled"))
        if not is_valid_email(answer):
            return ChatReply(self._message("invalid_email"))

        try:
            settings = get_mail_settings()
            send_customer_confirmation(settings, answer, pending.details)
        except (ChatError, MailError) as error:
            # Keep the pending approval so the customer can retry or /cancel.
            return ChatReply(self._message("email_failed", error=str(error)))

        self._pending_approval = None
        log_decision(
            pending.details,
            Decision.APPROVE.value,
            f"Confirmation email sent to {answer}.",
            customer_email=answer,
        )
        return ChatReply(
            self._message("email_sent", email=answer),
            mail_sent_to=answer,
        )

    def _handle_decision(
        self, visible: str, payload: dict
    ) -> ChatReply:
        """Act on the structured decision the AI put at the end of its reply."""
        resolved = resolve_decision(payload)
        if resolved is None:
            return ChatReply(visible)

        decision_name = resolved.decision.name.lower()

        if resolved.decision is Decision.REJECT:
            # The AI text already explains the rule; quote refund.py's reason
            # only when there is no explanation to show.
            reason = "" if visible else resolved.reason
            log_decision(
                resolved.details,
                resolved.decision.value,
                "Refund rejected; no email sent.",
            )
            return ChatReply(
                _compose(visible, self._message("rejected"), reason),
                decision=decision_name,
            )

        if resolved.request is None:
            missing = resolved.details.missing()
            detail = missing[0] if missing else "the remaining details"
            return ChatReply(
                _compose(visible, self._message("missing_details", missing=detail)),
                decision=decision_name,
            )

        if resolved.decision is Decision.ASK_MANAGER:
            try:
                settings = get_mail_settings()
                send_manager_query(settings, resolved.details, resolved.reason)
            except (ChatError, MailError) as error:
                log_decision(
                    resolved.details,
                    resolved.decision.value,
                    f"Could not email the manager: {error}",
                )
                return ChatReply(
                    _compose(visible, self._message("manager_failed", error=str(error))),
                    decision=decision_name,
                )
            log_decision(
                resolved.details,
                resolved.decision.value,
                f"Refund query emailed to the manager ({settings.manager_mail}).",
            )
            return ChatReply(
                _compose(visible, self._message("manager_sent")),
                decision=decision_name,
                mail_sent_to=settings.manager_mail,
            )

        self._pending_approval = PendingApproval(resolved.details)
        return ChatReply(
            _compose(visible, self._message("email_prompt")),
            decision=decision_name,
            needs_email=True,
        )

    def _message(self, key: str, **values: str) -> str:
        """Return a code-added message in the selected language."""
        messages = MESSAGES.get(self._language or "en", MESSAGES["en"])
        template = messages.get(key, MESSAGES["en"][key])
        return template.format(**values)


def _compose(*parts: str) -> str:
    """Join the non-empty parts of a chatbot reply."""
    return "\n".join(part for part in parts if part)


def configure_console() -> None:
    """Use UTF-8 so characters like the rupee sign work on Windows."""
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except (OSError, ValueError):
                pass


def prompt_language() -> str:
    """Ask the user to pick English or Hinglish."""
    print("Select language / Bhasha chunein:")
    print("1. English")
    print("2. Hinglish")
    while True:
        try:
            raw = input("Enter 1 or 2: ")
        except (EOFError, KeyboardInterrupt):
            print()
            return "en"
        language = normalize_language(raw)
        if language is not None:
            return language
        print("Please enter 1 for English or 2 for Hinglish.")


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
    parser.add_argument(
        "--language",
        choices=["english", "hinglish"],
        default="english",
        help="Reply language for --question (default: english).",
    )
    parser.add_argument(
        "--email",
        help="Customer email used to finish an approved refund with --question.",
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
        if command == "language":
            language = chatbot.set_language(str(request.get("language", "")))
            if language is None:
                emit_event(
                    {
                        "type": "error",
                        "text": "Unsupported language. Use english or hinglish.",
                    }
                )
            else:
                emit_event({"type": "language", "language": language})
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
        event: dict = {"type": "reply", "text": reply.text}
        if reply.decision:
            event["decision"] = reply.decision
        if reply.mail_sent_to:
            event["mail_sent_to"] = reply.mail_sent_to
        if reply.needs_email:
            event["needs_email"] = True
        emit_event(event)
    return 0


def main(argv: list[str] | None = None) -> int:
    configure_console()
    args = build_parser().parse_args(argv)

    try:
        chatbot = Chatbot(
            get_api_key(),
            load_sop_part(),
            normalize_language(args.language),
        )
    except ChatError as error:
        print(f"Error: {error}")
        return 1

    if args.json_chat:
        return run_json_chat(chatbot)

    if args.question:
        try:
            reply = chatbot.ask(args.question)
            print(reply.text)
            if reply.needs_email and args.email:
                print(chatbot.ask(args.email).text)
        except ChatError as error:
            print(f"Error: {error}")
            return 1
        return 0

    print("Chai Corner Cafe - Refund chatbot")
    language = prompt_language()
    chatbot.set_language(language)
    print(f"Language: {LANGUAGE_NAMES[language]}")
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
        if command == "/language":
            language = prompt_language()
            chatbot.set_language(language)
            print(f"Bot: Language set to {LANGUAGE_NAMES[language]}.\n")
            continue
        if command == "/help":
            print(
                "Bot: Ask about Chai Corner Cafe refunds. "
                "Commands: /language, /reset, /cancel, /help, Exit.\n"
            )
            continue

        try:
            reply = chatbot.ask(message)
        except ChatError as error:
            print(f"Error: {error}\n")
            continue
        print(f"Bot: {reply.text}\n")

    print("Goodbye.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
