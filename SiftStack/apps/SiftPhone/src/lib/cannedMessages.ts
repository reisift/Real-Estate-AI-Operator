export type CannedMessage = {
  id: string;
  name: string;
  body: string;
  isDefault?: boolean;
};

const KEY = "softphone.cannedMessages";

export const DEFAULT_CANNED_MESSAGES: CannedMessage[] = [
  {
    id: "intro-callback",
    name: "Intro / callback",
    body: "Hi {{first_name}}, this is {{agent_name}} with {{company}}. I just tried you about your property — happy to chat when you have a minute.",
    isDefault: true,
  },
  {
    id: "follow-up",
    name: "Follow up",
    body: "Hi {{first_name}}, following up on my call about {{address}}. Text or call anytime.",
  },
  {
    id: "missed-you",
    name: "Missed you",
    body: "Hi {{first_name}}, I just called about your property at {{address}}. What’s a good time to connect?",
  },
];

export function loadCannedMessages(): CannedMessage[] {
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) {
      saveCannedMessages(DEFAULT_CANNED_MESSAGES);
      return DEFAULT_CANNED_MESSAGES.map((m) => ({ ...m }));
    }
    const parsed = JSON.parse(raw) as CannedMessage[];
    if (!Array.isArray(parsed) || !parsed.length) {
      return DEFAULT_CANNED_MESSAGES.map((m) => ({ ...m }));
    }
    return parsed.map((m) => ({
      id: String(m.id || `msg-${Date.now()}`),
      name: String(m.name || "Untitled"),
      body: String(m.body || ""),
      isDefault: Boolean(m.isDefault),
    }));
  } catch {
    return DEFAULT_CANNED_MESSAGES.map((m) => ({ ...m }));
  }
}

export function saveCannedMessages(messages: CannedMessage[]) {
  localStorage.setItem(KEY, JSON.stringify(messages));
}

export function defaultCannedMessage(
  messages: CannedMessage[] = loadCannedMessages(),
): CannedMessage | null {
  return messages.find((m) => m.isDefault) ?? messages[0] ?? null;
}

export function renderCannedBody(
  template: string,
  vars: Record<string, string | null | undefined>,
): string {
  return template.replace(/\{\{\s*([a-zA-Z0-9_]+)\s*\}\}/g, (_, key: string) => {
    const v = vars[key];
    return v == null || v === "" ? "" : v;
  });
}
