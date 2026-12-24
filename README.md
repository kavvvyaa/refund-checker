# Chai Corner Cafe — Refund Checker & Chatbot

A small Python toolkit for Chai Corner Cafe refund decisions, built from the rules in `Cafe refund SOP.pdf`.

It includes:

- **Refund checker** — deterministic SOP decision logic with an interactive questionnaire, CLI flags, and JSON output.
- **SOP chatbot** — a Gemini-powered assistant that answers refund questions using only the SOP PDF, in English or Hinglish.
- **Refund actions & email** — turns the chatbot's decision into a real action: customer confirmation email, rejection, or manager approval request via Resend.
- **Decision log** — append-only daily logs of every final decision under `logs/`.
- **Terminal UI** — an optional React Ink interface that wraps the Python chatbot.

## Refund rules

From `Cafe refund SOP.pdf`:

1. A refund is allowed only within **7 days** of purchase.
2. The customer must **show the bill**.
3. **Opened food or drink gets no refund.**
4. Refunds **above INR 500 need manager approval**.

**Decision:**

- If any of rules 1–3 fails: **Reject**
- If rules 1–3 pass and the amount is above INR 500: **Ask manager**
- Otherwise: **Approve**

Refunds are paid back the same way the customer paid (`cash` or `upi`).

## Requirements

- Python **3.10+** (standard library only — no pip dependencies)
- Node.js / npm **only** if you want to use the React Ink terminal UI
- The SOP file `Cafe refund SOP.pdf` in the project root (not committed to git; provide it locally)

For the chatbot and email features, create a `.env` file in the project root (gitignored):

```dotenv
GEMINI_API_KEY=your_gemini_api_key
RESEND_API_KEY=your_resend_api_key
SENDER_MAIL=your_sender@example.com
MANAGER_MAIL=manager@example.com
```

> **Note:** Resend's `onboarding@resend.dev` test sender only delivers to the Resend account owner until a domain is verified.

## Usage

Run everything from the project root with `run.py`:

```powershell
python run.py ui        # terminal chat UI (React Ink)
python run.py ui --demo # render a UI preview frame and exit
python run.py chat      # plain terminal chatbot
python run.py refund    # refund checker questionnaire
```

Extra arguments are forwarded to the underlying script:

```powershell
python run.py chat --question "Can I refund an opened drink?"
python run.py refund --days-since-purchase 2 --has-bill --amount 450 --payment-method cash
```

On Windows, `run.cmd ui` works the same way. The individual scripts can also be called directly.

### Refund checker (`refund.py`)

Interactive questionnaire:

```powershell
python refund.py
```

It asks four questions:

1. How many days ago was the purchase?
2. Does the customer have the bill? (yes/no)
3. Has the food or drink been opened? (yes/no)
4. What is the refund amount and payment method? (e.g. `450 cash`)

Non-interactive mode with flags:

```powershell
python refund.py --days-since-purchase 2 --has-bill --amount 450 --payment-method cash
python refund.py --days-since-purchase 1 --has-bill --amount 600 --payment-method upi
```

Add `--json` to print the decision as JSON:

```powershell
python refund.py --days-since-purchase 2 --has-bill --amount 450 --payment-method cash --json
```

Example output:

```json
{"decision": "Approve", "reason": "Request meets SOP rules.", "refund_method": "cash"}
```

### Chatbot (`chatbot.py`)

```powershell
python chatbot.py                                          # interactive chat
python chatbot.py --question "Can I refund an opened drink?"
python chatbot.py --question "..." --language hinglish
python chatbot.py --question "..." --email customer@example.com
```

- On start it asks for the reply language: **English** or **Hinglish**.
- Greets with `How can I help you?`
- Type `Exit` to quit.
- `/reset` clears the conversation, `/language` changes the language, `/help` lists commands.
- If a question is not covered by the SOP, the bot says so instead of guessing.
- Uses `gemini-3.5-flash-lite` at temperature `0.6` (constants at the top of `chatbot.py`).
- Conversation history is kept in memory for the session only.

### Refund decisions and email

When the chatbot reaches a final refund decision, it ends its reply with a `refund_decision` JSON block (decision, details, reason). `chatbot.py` parses it with `refund_actions.py` and re-checks the details with `refund.py`, so the SOP logic stays the single source of truth. Then:

- **Approve** — asks for the customer's email and sends them a "Your refund has been successfully processed." confirmation with the collected details.
- **Reject** — shows a rejection message; no email is sent.
- **Ask manager** — emails `MANAGER_MAIL` with "Please handle this refund query."

Every final decision is written to `logs/YYYY-MM-DD.txt` as an append-only boxed table.

### Terminal UI (`ui/`)

The React Ink app wraps `chatbot.py` (spawned in `--json-chat` mode), so the SOP and Gemini logic stay in Python while the UI only renders the conversation.

```powershell
cd ui
npm install
npm start        # interactive chat
npm run demo     # render a preview frame and exit
```

Or from the project root:

```powershell
npm --prefix ui start
npm --prefix ui run demo
```

- Chat and refund checking share one screen: `/refund` starts a 4-question refund check, `/cancel` stops it, and the decision is computed by `refund.py --json`.
- Type `Exit` to quit.
- `/reset` clears the history on both sides, `/language` changes the reply language, `/help` lists commands.
- Set `PYTHON_BIN` if `python` is not the right interpreter command.
- The UI talks to the Python engine over JSON lines on stdin/stdout.

## Project structure

```text
.
├── refund.py            # Refund decision logic (single source of truth) and CLI
├── chatbot.py           # SOP-grounded refund chatbot using the Gemini API
├── refund_actions.py    # Decision parsing, validation, customer/manager email bodies
├── mailer.py            # Resend email client (standard library only)
├── decision_log.py      # Append-only daily decision logs under logs/
├── run.py               # Single entry point for all tools
├── run.cmd              # Windows wrapper for run.py
├── ui/
│   ├── package.json
│   ├── tsconfig.json
│   └── src/
│       ├── app.tsx      # Ink terminal UI
│       └── chat-bridge.ts  # JSON-lines bridge to chatbot.py
├── AGENTS.md            # Project notes and conventions
└── README.md
```

`Cafe refund SOP.pdf` and `logs/` are gitignored and kept local.

## Development notes

- Keep the Python code dependency-free (standard library only); the Ink UI has its own npm dependencies.
- Keep `refund.py` as the single source of truth for refund decision logic.
- When changing rules, update both `refund.py` and `AGENTS.md` to match the SOP.
- Prefer small, readable functions and explicit names over extra abstractions.
