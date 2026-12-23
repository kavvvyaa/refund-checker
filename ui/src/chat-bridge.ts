import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import path from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";

export type BridgeReply = {
  type: "reply" | "error" | "reset" | "language";
  text?: string;
  language?: "en" | "hinglish";
};

export type RefundRequest = {
  daysSincePurchase: number;
  hasBill: boolean;
  isOpened: boolean;
  amountInr: number;
  paymentMethod: "cash" | "upi";
};

export type RefundResult =
  | {
      ok: true;
      decision: "Approve" | "Ask manager" | "Reject";
      reason: string;
      refundMethod: string | null;
    }
  | { ok: false; error: string };

/**
 * Evaluate a refund request with refund.py, the single source of truth for
 * the SOP rules, and return its JSON decision.
 */
export function checkRefund(request: RefundRequest): Promise<RefundResult> {
  const python = process.env.PYTHON_BIN ?? "python";
  const args = [
    path.join(PROJECT_ROOT, "refund.py"),
    "--json",
    "--days-since-purchase",
    String(request.daysSincePurchase),
    "--amount",
    String(request.amountInr),
    "--payment-method",
    request.paymentMethod,
  ];
  if (request.hasBill) args.push("--has-bill");
  if (request.isOpened) args.push("--opened");

  return new Promise((resolve) => {
    const child = spawn(python, args, { cwd: PROJECT_ROOT });
    let stdout = "";
    let stderr = "";

    child.stdout.on("data", (chunk: Buffer) => {
      stdout += chunk.toString();
    });
    child.stderr.on("data", (chunk: Buffer) => {
      stderr += chunk.toString();
    });
    child.on("error", (error) => {
      resolve({ ok: false, error: `Could not start the refund checker: ${error.message}` });
    });
    child.on("close", (code) => {
      if (code !== 0) {
        resolve({
          ok: false,
          error: stderr.trim() || `The refund checker exited with code ${code}.`,
        });
        return;
      }
      try {
        const data = JSON.parse(stdout) as {
          decision: "Approve" | "Ask manager" | "Reject";
          reason: string;
          refund_method: string | null;
        };
        resolve({
          ok: true,
          decision: data.decision,
          reason: data.reason,
          refundMethod: data.refund_method ?? null,
        });
      } catch {
        resolve({ ok: false, error: "The refund checker returned an invalid response." });
      }
    });
  });
}

const PROJECT_ROOT = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "..",
  "..",
);

/**
 * Talks to `chatbot.py --json-chat` over JSON lines.
 * The Python side owns the Gemini call, the SOP PDF and the chat history.
 */
export class ChatBridge {
  private readonly child: ChildProcessWithoutNullStreams;
  private pending: ((reply: BridgeReply) => void) | null = null;
  private closed = false;

  constructor() {
    const python = process.env.PYTHON_BIN ?? "python";
    this.child = spawn(
      python,
      [path.join(PROJECT_ROOT, "chatbot.py"), "--json-chat"],
      { cwd: PROJECT_ROOT, stdio: ["pipe", "pipe", "pipe"] },
    );

    createInterface({ input: this.child.stdout }).on("line", (line) => {
      const reply = this.parse(line);
      const resolve = this.pending;
      this.pending = null;
      resolve?.(reply);
    });

    this.child.stderr.resume();

    this.child.on("exit", () => {
      this.closed = true;
      const resolve = this.pending;
      this.pending = null;
      resolve?.({ type: "error", text: "The Python engine stopped unexpectedly." });
    });
  }

  private parse(line: string): BridgeReply {
    try {
      return JSON.parse(line) as BridgeReply;
    } catch {
      return { type: "error", text: "Received an invalid response from the Python engine." };
    }
  }

  private request(payload: Record<string, unknown>): Promise<BridgeReply> {
    if (this.closed) {
      return Promise.resolve({ type: "error", text: "The Python engine is not running." });
    }
    return new Promise((resolve) => {
      this.pending = resolve;
      this.child.stdin.write(`${JSON.stringify(payload)}\n`);
    });
  }

  send(text: string): Promise<BridgeReply> {
    return this.request({ command: "message", text });
  }

  reset(): Promise<BridgeReply> {
    return this.request({ command: "reset" });
  }

  setLanguage(language: "en" | "hinglish"): Promise<BridgeReply> {
    return this.request({ command: "language", language });
  }

  close(): void {
    if (this.closed) return;
    this.closed = true;
    this.child.stdin.end(`${JSON.stringify({ command: "exit" })}\n`);
  }
}
