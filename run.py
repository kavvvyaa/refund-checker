"""Single entry point for the Chai Corner Cafe project.

Run everything from the project root without changing folders:

    python run.py ui            # terminal chat UI (React Ink)
    python run.py ui --demo     # render a preview frame and exit
    python run.py chat          # plain terminal chatbot
    python run.py refund        # refund checker questionnaire

Arguments after `chat` or `refund` are forwarded to that script as-is, so
`python run.py refund --days-since-purchase 2 --has-bill --amount 450 --payment-method cash`
works exactly like calling refund.py directly.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
UI_DIR = PROJECT_DIR / "ui"

USAGE = """usage: python run.py <command> [args...]

commands:
  ui [--demo]    Start the terminal chat UI (React Ink).
  chat [args]    Start the plain terminal chatbot; args go to chatbot.py.
  refund [args]  Run the refund checker; args go to refund.py.

examples:
  python run.py ui
  python run.py chat --question "Can I refund an opened drink?"
  python run.py refund --days-since-purchase 2 --has-bill --amount 450 --payment-method cash
"""


def run(command: list[str]) -> int:
    """Run a child command in the project directory and return its exit code."""
    try:
        return subprocess.call(command, cwd=PROJECT_DIR)
    except KeyboardInterrupt:
        return 130
    except OSError as error:
        print(f"Error: could not run {command[0]}: {error}")
        return 1


def run_python_script(script_name: str, args: list[str]) -> int:
    return run([sys.executable, str(PROJECT_DIR / script_name), *args])


def run_ui(demo: bool) -> int:
    npm = shutil.which("npm")
    if npm is None:
        print("Error: npm was not found. Install Node.js to use the terminal UI.")
        return 1
    script = "demo" if demo else "start"
    return run([npm, "--prefix", str(UI_DIR), "run", script])


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)

    if not argv or argv[0] in {"-h", "--help"}:
        print(USAGE)
        return 0

    command, rest = argv[0], argv[1:]

    if command == "ui":
        if "-h" in rest or "--help" in rest:
            print("usage: python run.py ui [--demo]")
            return 0
        unknown = [arg for arg in rest if arg != "--demo"]
        if unknown:
            print(f"Unknown option for ui: {unknown[0]}")
            return 1
        return run_ui("--demo" in rest)

    if command == "chat":
        return run_python_script("chatbot.py", rest)

    if command == "refund":
        return run_python_script("refund.py", rest)

    print(f"Unknown command: {command}\n")
    print(USAGE)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
