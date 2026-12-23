# AGENTS.md

## Project overview
Simple Python helper for Chai Corner Cafe refund decisions. The business rules come from `Cafe refund SOP.pdf`.

## Files
- `refund.py` — refund decision logic and a small CLI.
- `chatbot.py` — SOP-grounded refund chatbot using the Gemini API.
- `refund_actions.py` / `mailer.py` — structured decision handling and Resend email.
- `ui/` — React Ink terminal UI for the chatbot (Node/npm).
- `run.py` / `run.cmd` — single entry point for all the tools.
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

Everything can be started from the project root through `run.py`:

```powershell
python run.py ui        # terminal chat UI
python run.py chat      # plain terminal chatbot
python run.py refund    # refund checker
```

Extra arguments are forwarded: `python run.py chat --question "..."` and
`python run.py refund --days-since-purchase 2 --has-bill --amount 450 --payment-method cash`.
On Windows `run.cmd ui` does the same thing.

The individual commands below still work as well.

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

Add `--json` to print the decision as JSON; the terminal UI uses this mode so
the SOP logic stays in one place.

## Chatbot
`chatbot.py` answers refund questions using only `Cafe refund SOP.pdf` as its
knowledge source. It calls the Gemini API with the SOP PDF sent inline, uses
`gemini-3.5-flash-lite` (free tier) with temperature `0.6`, and keeps the whole
conversation in memory for the session (forgotten on exit or `/reset`). It
replies in English or Hinglish, matching the customer's language, in a friendly
but professional tone.

`GEMINI_API_KEY` must be set in `.env` (gitignored) or the environment.

```powershell
python chatbot.py            # interactive chat
python chatbot.py --question "Can I refund an opened drink?"
```

- It greets with `How can I help you?` after asking for the reply language
  (English or Hinglish); `/language` changes it later.
- Type `Exit` to quit. `/reset` clears the conversation, `/help` lists commands.
- If a question is not covered by the SOP, the bot says so instead of guessing.
- Model and temperature are constants at the top of `chatbot.py`.

### Refund decisions and email
When the bot reaches a final refund decision it ends its reply with a small
`refund_decision` JSON block (decision, details, reason). `chatbot.py` parses it
with `refund_actions.py`, re-checks the details with `refund.py` (the SOP stays
the single source of truth), and then:

- **Approve** — asks for the customer's email and mails them
  "Your refund has been successfully processed." with the collected details.
- **Reject** — prints a rejection message; no mail is sent.
- **Ask manager** — emails `MANAGER_MAIL` with "Please handle this refund query."

Emails go through Resend (`mailer.py`). Required `.env` keys:
`RESEND_API_KEY`, `SENDER_MAIL`, `MANAGER_MAIL`. The `onboarding@resend.dev`
test sender only delivers to the Resend account owner until a domain is
verified.

### Terminal UI (React Ink)
`ui/` is an Ink app that wraps `chatbot.py` (spawned in `--json-chat` mode), so
the SOP and Gemini logic stay in Python and the UI only renders the conversation.

```powershell
cd ui
npm install
npm start        # interactive chat
npm run demo     # render a preview frame and exit
```

Or from the project root without changing folders:
`npm --prefix ui start` (or `python run.py ui`, `python run.py ui --demo`).

- Chat and refund checking share one screen: `/refund` starts a 4-question
  refund check, `/cancel` stops it, and the decision is computed by
  `refund.py --json`.
- Type `Exit` to quit. `/reset` clears the history on both sides; `/help` lists commands.
- Set `PYTHON_BIN` if `python` is not the right interpreter command.
- The app talks to the Python engine over JSON lines on stdin/stdout.

## Development notes
- Keep the Python code dependency-free (standard library only); the Ink UI in `ui/` has its own npm dependencies.
- Keep `refund.py` as the single source of truth for refund decision logic.
- When changing rules, update both `refund.py` and this file to match the SOP.
- Prefer small, readable functions and explicit names over extra abstractions.
