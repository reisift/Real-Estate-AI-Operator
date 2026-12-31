import type { SessionInfo } from "../types";

const SESSION_KEY = "softphone.sessionId";
let accessToken: string | null = null;

export function setAccessToken(token: string | null) {
  accessToken = token;
}

export function getSessionId(): string | null {
  return localStorage.getItem(SESSION_KEY);
}

export function setSessionId(id: string | null) {
  if (id) localStorage.setItem(SESSION_KEY, id);
  else localStorage.removeItem(SESSION_KEY);
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const sid = getSessionId();
  if (sid) headers.set("x-softphone-session", sid);
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);

  const res = await fetch(path, { ...init, headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = data as { error?: string; body?: string };
    const detail =
      typeof err.body === "string" && err.body.trim()
        ? ` — ${err.body.trim().slice(0, 240)}`
        : "";
    throw new Error(
      `${err.error || `Request failed (${res.status}) ${path}`}${detail}`,
    );
  }
  return data as T;
}

export const api = {
  publicConfig: () =>
    request<{ configured: boolean; url: string; anonKey: string; voiceBaseUrl: string }>(
      "/api/config",
    ),

  twilioCreds: () =>
    request<{
      twilioAccountSid: string;
      twilioApiKeySid: string;
      twilioApiKeySecret: string;
    }>("/api/twilio-creds"),

  localCreds: () =>
    request<{
      datasiftApiKey?: string;
      twilioAccountSid?: string;
      twilioApiKeySid?: string;
      twilioApiKeySecret?: string;
      publicBaseUrl?: string;
      selectedCallerId?: string;
    }>("/api/local-creds"),

  saveLocalCreds: (body: {
    datasiftApiKey?: string;
    twilioAccountSid?: string;
    twilioApiKeySid?: string;
    twilioApiKeySecret?: string;
    publicBaseUrl?: string;
    selectedCallerId?: string;
  }) =>
    request<Record<string, string>>("/api/local-creds", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  bootstrap: () =>
    request<SessionInfo>("/api/session/bootstrap", { method: "POST" }),

  status: () => request<SessionInfo>("/api/session/status"),

  disconnect: () =>
    request<{ ok: boolean }>("/api/session/disconnect", { method: "POST" }),

  demo: () => request<SessionInfo>("/api/session/demo", { method: "POST" }),

  exitDemo: () =>
    request<SessionInfo>("/api/session/exit-demo", { method: "POST" }),

  connectDatasift: (datasiftApiKey: string) =>
    request<SessionInfo>("/api/session/connect-datasift", {
      method: "POST",
      body: JSON.stringify({ datasiftApiKey }),
    }),

  disconnectDatasift: () =>
    request<SessionInfo>("/api/session/disconnect-datasift", { method: "POST" }),

  connectTwilio: (body: {
    twilioAccountSid: string;
    twilioApiKeySid: string;
    twilioApiKeySecret: string;
    publicBaseUrl?: string;
  }) =>
    request<SessionInfo>("/api/session/connect-twilio", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  selectNumber: (phoneNumber: string) =>
    request<SessionInfo>("/api/session/select-number", {
      method: "POST",
      body: JSON.stringify({ phoneNumber }),
    }),

  refreshNumbers: () =>
    request<SessionInfo>("/api/twilio/numbers/refresh", { method: "POST" }),

  searchNumbers: (body: { country: "US" | "CA"; areaCode?: string; contains?: string }) =>
    request<{
      numbers: {
        phoneNumber: string;
        friendlyName: string;
        locality: string;
        region: string;
        voice: boolean;
        sms: boolean;
      }[];
    }>("/api/twilio/numbers/search", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  buyNumber: (body: { phoneNumber: string; purpose: string }) =>
    request<SessionInfo>("/api/twilio/numbers/buy", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  renameNumber: (sid: string, friendlyName: string) =>
    request<SessionInfo>("/api/twilio/numbers/rename", {
      method: "POST",
      body: JSON.stringify({ sid, friendlyName }),
    }),

  visibleLines: () => request<{ lines: Record<string, string> | null }>("/api/team/lines"),

  teamStatus: () =>
    request<{ needsAdmin: boolean; canCreateAdmin: boolean }>("/api/team/status"),

  bootstrapAdmin: (body: { email: string; password: string; displayName: string }) =>
    request<{ ok: boolean }>("/api/team/bootstrap", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  inviteUser: (body: {
    email: string;
    password: string;
    displayName: string;
    role: string;
    allowedPurposes: string[];
  }) =>
    request<{ ok: boolean }>("/api/team/invite", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  twilioToken: () =>
    request<{ token: string; identity: string; callerId: string }>(
      "/api/twilio/token",
    ),

  smsStatus: () =>
    request<{ ok: boolean; smsInspection: SessionInfo["smsInspection"] }>(
      "/api/twilio/sms/status",
    ),

  sendSms: (body: { to: string; body: string; from?: string | null }) =>
    request<{
      sid?: string;
      to?: string;
      from?: string | null;
      status?: string;
      demo?: boolean;
      error?: string;
    }>("/api/twilio/sms/send", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  presets: (offset = 0, limit = 25) => request<{results: import("../types").FilterPreset[]; more: boolean}>(`/api/sift/presets?offset=${offset}&limit=${limit}`),

  statuses: () => request<unknown>("/api/sift/statuses"),

  phoneTags: () => request<unknown>("/api/sift/phone-tags"),

  propertyTags: () => request<unknown>("/api/sift/property-tags"),

  searchProperties: (body: Record<string, unknown>) =>
    request<unknown>("/api/sift/properties/search", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  property: (uuid: string) =>
    request<Record<string, unknown>>(`/api/sift/properties/${uuid}`),

  propertyActivity: (uuid: string) =>
    request<{
      lastTouched: string | null;
      totalCalls: number;
      truncated: boolean;
    }>(`/api/sift/properties/${uuid}/activity`),

  propertyMessages: (uuid: string, ownerUuid?: string | null) => {
    const q = ownerUuid
      ? `?ownerUuid=${encodeURIComponent(ownerUuid)}`
      : "";
    return request<{
      notes: Array<{
        uuid: string;
        created: string;
        message: string;
        authorName: string;
        board: "property" | "owner";
        pinned: boolean;
      }>;
      errors: string[];
    }>(`/api/sift/properties/${uuid}/messages${q}`);
  },

  setStatus: (uuid: string, status: string | null) =>
    request(`/api/sift/properties/${uuid}/status`, {
      method: "POST",
      body: JSON.stringify({ status }),
    }),

  addPropertyTags: (uuid: string, tags: string[]) =>
    request(`/api/sift/properties/${uuid}/tags`, {
      method: "POST",
      body: JSON.stringify({ tags }),
    }),

  addNote: (uuid: string, message: string) =>
    request(`/api/sift/properties/${uuid}/note`, {
      method: "POST",
      body: JSON.stringify({ message }),
    }),

  addOwnerNote: (ownerUuid: string, message: string) =>
    request(`/api/sift/owners/${ownerUuid}/note`, {
      method: "POST",
      body: JSON.stringify({ message }),
    }),

  upsertPhones: (ownerUuid: string, phones: unknown[]) =>
    request(`/api/sift/owners/${ownerUuid}/phones`, {
      method: "POST",
      body: JSON.stringify({ phones }),
    }),

  phoneStatus: (ownerUuid: string, payload: Record<string, unknown>) =>
    request(`/api/sift/owners/${ownerUuid}/phone-status`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  incrementCallAttempts: (uuid: string) =>
    request<{ predictivecall_attempts: number; target: string }>(
      `/api/sift/properties/${uuid}/call-attempts`,
      { method: "POST", body: JSON.stringify({}) },
    ),

  lookupPhone: (phone: string, limit = 25) =>
    request<unknown>("/api/sift/properties/lookup-phone", {
      method: "POST",
      body: JSON.stringify({ phone, limit }),
    }),
};

export function unwrapList<T extends { uuid?: string }>(data: unknown): T[] {
  let rows: unknown[] = [];
  if (Array.isArray(data)) rows = data;
  else if (data && typeof data === "object") {
    const obj = data as {
      results?: unknown[];
      data?: unknown[];
      properties?: unknown[];
    };
    if (Array.isArray(obj.results)) rows = obj.results;
    else if (Array.isArray(obj.data)) rows = obj.data;
    else if (Array.isArray(obj.properties)) rows = obj.properties;
  }

  return rows
    .map((row) => {
      if (!row || typeof row !== "object") return null;
      const r = row as Record<string, unknown>;
      const uuid = String(r.uuid ?? r.id ?? "");
      if (!uuid) return null;
      return { ...r, uuid } as T;
    })
    .filter(Boolean) as T[];
}
