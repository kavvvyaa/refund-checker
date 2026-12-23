import { useEffect, useRef, useState } from "react";
import { Box, Static, Text, render, useApp, useInput, useWindowSize } from "ink";
import { ChatBridge, checkRefund, type BridgeReply } from "./chat-bridge";

type Role = "header" | "user" | "bot" | "error" | "system";

type Language = "en" | "hinglish";

type Message = {
  id: number;
  role: Role;
  text: string;
};

type WizardField = "days" | "bill" | "opened" | "amount";

type WizardState = {
  field: WizardField;
  days?: number;
  hasBill?: boolean;
  isOpened?: boolean;
};

const SPINNER_FRAMES = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"];

const ROLE_STYLES = {
  user: { label: "You", color: "cyan" },
  bot: { label: "Bot", color: "green" },
  error: { label: "Err", color: "red" },
  system: { label: "·", color: "gray" },
} as const;

const WELCOME = "How can I help you?";

const LANGUAGE_PROMPT =
  "Select language / Bhasha chunein:\n1. English\n2. Hinglish\nEnter 1 or 2.";

const LANGUAGE_NAMES: Record<Language, string> = {
  en: "English",
  hinglish: "Hinglish",
};

function parseLanguage(value: string): Language | null {
  const word = value.trim().toLowerCase();
  if (["1", "en", "eng", "english"].includes(word)) return "en";
  if (["2", "hi", "hindi", "hinglish"].includes(word)) return "hinglish";
  return null;
}

// Label gutter on the left of every message, plus a minimum width so the
// layout stays usable in very narrow terminals.
const LABEL_WIDTH = 6;
const MIN_TEXT_WIDTH = 20;

const REFUND_QUESTIONS: Record<WizardField, string> = {
  days: "Refund check 1/4 · How many days ago was the purchase?",
  bill: "Refund check 2/4 · Does the customer have the bill? (yes/no)",
  opened: "Refund check 3/4 · Has the food or drink been opened? (yes/no)",
  amount: "Refund check 4/4 · Refund amount and payment method? (e.g. 450 cash)",
};

const YES_WORDS = new Set(["y", "yes", "haan", "han", "ha"]);
const NO_WORDS = new Set(["n", "no", "nahi", "nahin"]);

function parseYesNo(value: string): boolean | null {
  const word = value.trim().toLowerCase();
  if (YES_WORDS.has(word)) return true;
  if (NO_WORDS.has(word)) return false;
  return null;
}

function parseAmountAndMethod(
  value: string,
): { amount: number; method: "cash" | "upi" } | null {
  const parts = value.trim().replace(/,/g, "").split(/\s+/);
  if (parts.length !== 2) return null;
  const [amountRaw, methodRaw] = parts;
  const amount = Number(amountRaw);
  const method = methodRaw.toLowerCase();
  if (!Number.isFinite(amount) || amount < 0) return null;
  if (method !== "cash" && method !== "upi") return null;
  return { amount, method };
}

function Header() {
  return (
    <Box
      flexDirection="column"
      borderStyle="round"
      borderColor="yellow"
      paddingX={1}
      marginBottom={1}
    >
      <Text bold color="yellow">
        ☕ Chai Corner Cafe
      </Text>
      <Text dimColor>Refund assistant · grounded in the Cafe refund SOP</Text>
    </Box>
  );
}

function MessageView({
  message,
  columns,
}: {
  message: Message;
  columns: number;
}) {
  if (message.role === "header") {
    return <Header />;
  }

  const style = ROLE_STYLES[message.role];
  // Give the text an explicit width. Without it Yoga keeps the text at its
  // natural (unwrapped) width, the line overflows the terminal, and the
  // terminal wraps the leftovers at column 0.
  const textWidth = Math.max(MIN_TEXT_WIDTH, columns - LABEL_WIDTH);
  return (
    <Box width={columns} marginBottom={1}>
      <Box width={LABEL_WIDTH} flexShrink={0}>
        <Text bold color={style.color}>
          {style.label}
        </Text>
      </Box>
      <Box width={textWidth} flexShrink={0} paddingRight={1}>
        <Text
          wrap="wrap"
          color={message.role === "error" ? "red" : undefined}
          dimColor={message.role === "system"}
        >
          {message.text}
        </Text>
      </Box>
    </Box>
  );
}

function Spinner({ label }: { label: string }) {
  const [frame, setFrame] = useState(0);

  useEffect(() => {
    const timer = setInterval(
      () => setFrame((current) => (current + 1) % SPINNER_FRAMES.length),
      90,
    );
    return () => clearInterval(timer);
  }, []);

  return (
    <Box marginBottom={1}>
      <Text color="yellow">{SPINNER_FRAMES[frame]} </Text>
      <Text dimColor>{label}</Text>
    </Box>
  );
}

type ChatInputProps = {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  disabled: boolean;
  active: boolean;
  columns: number;
  placeholder?: string;
};

function ChatInput({
  value,
  onChange,
  onSubmit,
  disabled,
  active,
  columns,
  placeholder = "Ask about refunds…",
}: ChatInputProps) {
  useInput(
    (input, key) => {
      if (key.return) {
        onSubmit();
        return;
      }
      if (key.backspace || key.delete) {
        onChange(value.slice(0, -1));
        return;
      }
      if (
        key.ctrl ||
        key.meta ||
        key.escape ||
        key.tab ||
        key.upArrow ||
        key.downArrow ||
        key.leftArrow ||
        key.rightArrow
      ) {
        return;
      }
      const printable = input.replace(/[\u0000-\u001f\u007f]/g, "");
      if (printable) onChange(value + printable);
    },
    { isActive: active && !disabled },
  );

  // Border (2) + horizontal padding (2) + prompt (2) = 6 columns used.
  const inputWidth = Math.max(MIN_TEXT_WIDTH, columns - 6);
  return (
    <Box borderStyle="round" borderColor={disabled ? "gray" : "green"} paddingX={1}>
      <Text bold color="green">
        {"› "}
      </Text>
      <Box width={inputWidth} flexShrink={0}>
        {value ? <Text wrap="wrap">{value}</Text> : <Text dimColor>{placeholder}</Text>}
        <Text color="green">▌</Text>
      </Box>
    </Box>
  );
}

function App({ demo = false }: { demo?: boolean }) {
  const { exit } = useApp();
  const { columns } = useWindowSize();
  const bridgeRef = useRef<ChatBridge | null>(null);
  const nextId = useRef(2);
  const [messages, setMessages] = useState<Message[]>([
    { id: 0, role: "header", text: "" },
    { id: 1, role: "bot", text: LANGUAGE_PROMPT },
  ]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState<string | null>(null);
  const [wizard, setWizard] = useState<WizardState | null>(null);
  const [choosingLanguage, setChoosingLanguage] = useState(true);

  useEffect(() => {
    if (demo) {
      const timer = setTimeout(() => exit(), 800);
      return () => clearTimeout(timer);
    }
    bridgeRef.current = new ChatBridge();
    return () => bridgeRef.current?.close();
  }, [demo, exit]);

  const push = (role: Role, text: string) => {
    const id = nextId.current++;
    setMessages((current) => [...current, { id, role, text }]);
  };

  const startWizard = () => {
    setWizard({ field: "days" });
    push("bot", REFUND_QUESTIONS.days);
  };

  const finishWizard = async (
    answers: WizardState,
    amountInr: number,
    paymentMethod: "cash" | "upi",
  ) => {
    setWizard(null);
    setLoading("checking the refund rules…");
    const result = await checkRefund({
      daysSincePurchase: answers.days ?? 0,
      hasBill: answers.hasBill ?? false,
      isOpened: answers.isOpened ?? false,
      amountInr,
      paymentMethod,
    });
    setLoading(null);
    if (!result.ok) {
      push("error", result.error);
      return;
    }
    const lines = [`Decision: ${result.decision}`, `Reason: ${result.reason}`];
    if (result.refundMethod) lines.push(`Refund method: ${result.refundMethod}`);
    push("bot", lines.join("\n"));
  };

  const handleWizardAnswer = async (text: string, current: WizardState) => {
    if (text === "/cancel") {
      setWizard(null);
      push("system", "Refund check cancelled.");
      return;
    }

    const next = { ...current };

    if (current.field === "days") {
      const days = Number(text);
      if (!Number.isInteger(days) || days < 0) {
        push("bot", "Please enter a whole number of days (e.g. 2).");
        return;
      }
      next.days = days;
      next.field = "bill";
      setWizard(next);
      push("bot", REFUND_QUESTIONS.bill);
      return;
    }

    if (current.field === "bill") {
      const hasBill = parseYesNo(text);
      if (hasBill === null) {
        push("bot", "Please answer yes or no (haan/nahi bhi chalega).");
        return;
      }
      next.hasBill = hasBill;
      next.field = "opened";
      setWizard(next);
      push("bot", REFUND_QUESTIONS.opened);
      return;
    }

    if (current.field === "opened") {
      const isOpened = parseYesNo(text);
      if (isOpened === null) {
        push("bot", "Please answer yes or no (haan/nahi bhi chalega).");
        return;
      }
      next.isOpened = isOpened;
      next.field = "amount";
      setWizard(next);
      push("bot", REFUND_QUESTIONS.amount);
      return;
    }

    const parsed = parseAmountAndMethod(text);
    if (!parsed) {
      push("bot", "Please enter the amount and payment method, e.g. 450 cash or 600 upi.");
      return;
    }
    await finishWizard(current, parsed.amount, parsed.method);
  };

  const submit = async () => {
    const text = input.trim();
    if (!text || loading !== null) return;
    setInput("");

    if (text.toLowerCase() === "exit") {
      bridgeRef.current?.close();
      exit();
      return;
    }
    if (choosingLanguage) {
      push("user", text);
      const choice = parseLanguage(text);
      if (!choice) {
        push("bot", "Please enter 1 for English or 2 for Hinglish.");
        return;
      }
      setChoosingLanguage(false);
      await bridgeRef.current?.setLanguage(choice);
      push("system", `Language: ${LANGUAGE_NAMES[choice]}`);
      push("bot", WELCOME);
      return;
    }
    if (text === "/reset") {
      setWizard(null);
      void bridgeRef.current?.reset();
      push("system", "Conversation reset.");
      push("bot", WELCOME);
      return;
    }
    if (text === "/language") {
      setWizard(null);
      setChoosingLanguage(true);
      push("bot", LANGUAGE_PROMPT);
      return;
    }
    if (text === "/help") {
      push(
        "system",
        "Commands: /language change reply language · /refund guided refund check · /cancel stops it · /reset clears the conversation · /help shows this · Exit quits.",
      );
      return;
    }

    if (wizard) {
      push("user", text);
      await handleWizardAnswer(text, wizard);
      return;
    }

    if (text === "/refund" || text === "/check") {
      startWizard();
      return;
    }

    const bridge = bridgeRef.current;
    if (!bridge) return;

    push("user", text);
    setLoading("brewing an answer…");
    const reply: BridgeReply = await bridge.send(text);
    setLoading(null);
    if (reply.type === "reply" && reply.text) {
      push("bot", reply.text);
    } else if (reply.type === "error") {
      push("error", reply.text ?? "Something went wrong.");
    }
  };

  return (
    <Box flexDirection="column" width={columns}>
      <Static items={messages}>
        {(message) => (
          <MessageView key={message.id} message={message} columns={columns} />
        )}
      </Static>
      <Box flexDirection="column" marginTop={1}>
        {loading !== null ? <Spinner label={loading} /> : null}
        <ChatInput
          value={input}
          onChange={setInput}
          onSubmit={submit}
          disabled={loading !== null || demo}
          active={!demo && Boolean(process.stdin.isTTY)}
          columns={columns}
          placeholder={choosingLanguage ? "Type 1 or 2…" : "Ask about refunds…"}
        />
        <Text dimColor>
          Enter to send · /language · /refund · /reset · /help · Exit to quit
        </Text>
      </Box>
    </Box>
  );
}

const demo = process.argv.includes("--demo");
render(<App demo={demo} />);
