import cors from "cors";
import express from "express";
import { randomUUID } from "node:crypto";
import { existsSync } from "node:fs";
import path from "node:path";
import { loadEnvFile } from "node:process";
import { fileURLToPath } from "node:url";
import {
  addOwnerNote,
  addPhoneStatus,
  addPropertyNote,
  addPropertyTags,
  getProperty,
  getPropertyActivitySummary,
  incrementCallAttempts,
  listPropertyBoards,
  listPhoneTags,
  listPropertyTags,
  listPresetsForSoftPhone,
  listStatuses,
  normalizePropertyResults,
  searchProperties,
  searchPropertiesByPhone,
  searchPropertiesByPreset,
  setPropertyStatus,
  SiftError,
  toApplyMust,
  upsertPhones,
  validateUser,
} from "./datasift.js";
import { buildExtensionZip, downloadOrigin } from "./extensionZip.js";
import { loadLocalCreds, saveLocalCreds } from "./localCreds.js";
import {
  assertNumberAllowed,
  assertTeamAdmin,
  createFirstAdmin,
  inviteTeamMember,
  LINE_PURPOSES,
  PURPOSE_LABELS,
  firstAdminAllowedHere,
  purposeForNumber,
  datasiftCallerId,
  saveUserDatasiftKey,
  supabasePublicConfig,
  teamNeedsAdmin,
  visibleLines,
  type LinePurpose,
} from "./lines.js";
import {
  assertTwilioKeys,
  CLIENT_IDENTITY,
  dialTwiml,
  ensureTwimlApp,
  evaluateVoiceChecks,
  inboundFinishedTwiml,
  inboundTwiml,
  isPublicVoiceBaseUrl,
  buyIncomingNumber,
  explainPurchaseError,
  listVoiceNumbers,
  mintVoiceToken,
  renameIncomingNumber,
  routeNumberToApp,
  routeVoiceNumbers,
  searchAvailableNumbers,
} from "./twilio.js";
import { inspectSms, sendSms } from "./twilioSms.js";
import type {
  SessionRecord,
  TwilioCreds,
  TwilioVoiceChecks,
} from "./types.js";

const envFile = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../.env");
if (existsSync(envFile)) loadEnvFile(envFile);

const PORT = Number(process.env.PORT ?? 8787);
const DEFAULT_PUBLIC_BASE =
  process.env.PUBLIC_BASE_URL?.replace(/\/$/, "") || `http://localhost:${PORT}`;

const sessions = new Map<string, SessionRecord>();

const DEMO_PROPERTIES = [
  {
    uuid: "demo-prop-1",
    full_address: "1842 Maple Ave, Columbus, OH 43215",
    status: "New Lead",
    lists: [{ title: "Tax delinquent 2025" }, { title: "Driving for dollars" }],
    predictivecall_attempts: 2,
    owner: {
      uuid: "demo-owner-1",
      full_name: "Jordan Hale",
      phones: [
        { number: "+16145550101", type: "MOBILE", status: "UNKNOWN", tags: ["Daughter", "Dial First"] },
        { number: "+16145550102", type: "LANDLINE", status: "UNKNOWN", tags: ["Owner"] },
      ],
    },
  },
  {
    uuid: "demo-prop-2",
    full_address: "902 Birch St, Dayton, OH 45402",
    status: "No Contact",
    lists: ["Absentee owners"],
    predictivecall_attempts: 0,
    owner: {
      uuid: "demo-owner-2",
      full_name: "Alex Rivera",
      phones: [
        { number: "+19375550111", type: "MOBILE", status: "CORRECT", tags: ["Brother"] },
      ],
    },
  },
  {
    uuid: "demo-prop-3",
    full_address: "44 River Rd, Cincinnati, OH 45202",
    status: "Warm Lead",
    lists: ["Follow-up"],
    predictivecall_attempts: 1,
    owner: {
      uuid: "demo-owner-3",
      full_name: "Sam Okonkwo",
      phones: [
        { number: "+15135550122", type: "MOBILE", status: "UNKNOWN", tags: ["Sister"] },
      ],
    },
  },
];

const DEMO_NOTES: Record<
  string,
  Array<{
    uuid: string;
    created: string;
    message: string;
    authorName: string;
    board: "property" | "owner";
    pinned: boolean;
  }>
> = {
  "demo-prop-1": [
    {
      uuid: "demo-note-1",
      created: new Date(Date.now() - 2 * 86400000).toISOString(),
      message:
        "Spoke with the daughter. She said Jordan Hale is the owner, but she handles the calls and wants a callback after 5.",
      authorName: "Maya Chen",
      board: "owner",
      pinned: true,
    },
    {
      uuid: "demo-note-2",
      created: new Date(Date.now() - 9 * 86400000).toISOString(),
      message: "Left a voicemail on the landline. No answer.",
      authorName: "Maya Chen",
      board: "property",
      pinned: false,
    },
  ],
  "demo-prop-2": [
    {
      uuid: "demo-note-3",
      created: new Date(Date.now() - 4 * 86400000).toISOString(),
      message:
        "Brother answered. Alex is out of state and the brother is the local contact.",
      authorName: "Jordan Hale",
      board: "owner",
      pinned: false,
    },
  ],
  "demo-prop-3": [
    {
      uuid: "demo-note-4",
      created: new Date(Date.now() - 86400000).toISOString(),
      message: "Sister said Sam is open to an offer next week.",
      authorName: "Maya Chen",
      board: "owner",
      pinned: false,
    },
  ],
};

const DEMO_ACTIVITY: Record<
  string,
  { lastTouched: string | null; totalCalls: number; truncated: boolean }
> = {
  "demo-prop-1": {
    lastTouched: new Date(Date.now() - 2 * 86400000).toISOString(),
    totalCalls: 4,
    truncated: false,
  },
  "demo-prop-2": {
    lastTouched: new Date(Date.now() - 12 * 86400000).toISOString(),
    totalCalls: 1,
    truncated: false,
  },
  "demo-prop-3": {
    lastTouched: new Date(Date.now() - 86400000).toISOString(),
    totalCalls: 3,
    truncated: false,
  },
};

const emptyChecks = (): TwilioVoiceChecks => ({
  credentialsToken: "pending",
  outboundNumber: "waiting",
  incomingRouting: "waiting",
  messages: {},
});

function createSession(partial?: Partial<SessionRecord>): SessionRecord {
  const id = randomUUID();
  const session: SessionRecord = {
    id,
    createdAt: Date.now(),
    creds: {
      datasiftApiKey: "",
      twilio: null,
      demoMode: false,
    },
    siftConnected: false,
    datasiftUserId: "",
    twilioConnected: false,
    twilioNumbers: [],
    twilioChecks: emptyChecks(),
    smsInspection: null,
    publicBaseUrl: DEFAULT_PUBLIC_BASE,
    voiceUrlConfigured: false,
    ...partial,
  };
  sessions.set(id, session);
  return session;
}

const app = express();
app.use(
  cors({
    origin: (origin, callback) => {
      if (!origin || /^https?:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(origin)) {
        callback(null, true);
        return;
      }
      try {
        const host = new URL(origin).protocol === "https:" ? origin : "";
        const allowed = process.env.PUBLIC_BASE_URL?.replace(/\/$/, "") || "";
        if (host && (!allowed || origin.replace(/\/$/, "") === allowed || host.endsWith(".fly.dev"))) {
          callback(null, true);
          return;
        }
      } catch {
        /* fall through */
      }
      callback(null, false);
    },
    credentials: true,
  }),
);
app.use(express.json({ limit: "1mb" }));
app.use(express.urlencoded({ extended: true }));

function sessionIdFrom(req: express.Request): string | null {
  const header = req.header("x-softphone-session");
  if (header) return header;
  return null;
}

function getOrCreateSession(req: express.Request): SessionRecord {
  const id = sessionIdFrom(req);
  if (id && sessions.has(id)) return sessions.get(id)!;
  return createSession();
}

function requireSession(req: express.Request, res: express.Response) {
  const id = sessionIdFrom(req);
  if (!id || !sessions.has(id)) {
    res.status(401).json({ error: "Missing session. Connect credentials first." });
    return null;
  }
  return sessions.get(id)!;
}

function publicSession(session: SessionRecord) {
  const twilio = session.creds.twilio;
  const connectedCount =
    Number(session.siftConnected) + Number(session.twilioConnected);
  return {
    sessionId: session.id,
    demoMode: session.creds.demoMode,
    siftConnected: session.siftConnected,
    twilioConnected: session.twilioConnected,
    connectedCount,
    readyForRecords: session.siftConnected && session.twilioConnected && Boolean(twilio?.callerId),
    siftUser: session.siftUser ?? null,
    twilio: twilio
      ? {
          accountSid: twilio.accountSid,
          apiKeySid: twilio.apiKeySid,
          twimlAppSid: twilio.twimlAppSid,
          callerId: twilio.callerId,
          hasSecret: Boolean(twilio.apiKeySecret),
        }
      : null,
    twilioNumbers: session.twilioNumbers,
    twilioChecks: session.twilioChecks,
    smsInspection: session.smsInspection,
    publicBaseUrl: session.publicBaseUrl,
    voiceUrlConfigured: session.voiceUrlConfigured,
    datasiftConfigured: session.siftConnected,
  };
}

app.get("/api/extension.zip", (req, res) => {
  try {
    const origin = downloadOrigin(
      req.get("origin") || "",
      req.get("referer") || "",
      hostedVoiceBase(),
    );
    const zip = buildExtensionZip(origin);
    res.setHeader("Content-Type", "application/zip");
    res.setHeader(
      "Content-Disposition",
      'attachment; filename="siftphone-extension.zip"',
    );
    res.send(zip);
  } catch (err) {
    res.status(500).json({
      error: err instanceof Error ? err.message : "Could not build the extension",
    });
  }
});

app.get("/api/health", (_req, res) => {
  res.json({ ok: true, service: "datasift-softphone", port: PORT });
});

function hostedVoiceBase(): string {
  const fromEnv = process.env.PUBLIC_BASE_URL?.replace(/\/$/, "") || "";
  return isPublicVoiceBaseUrl(fromEnv) ? fromEnv : "";
}

app.get("/api/config", (_req, res) => {
  const cfg = supabasePublicConfig();
  res.json({
    configured: cfg.configured,
    url: cfg.url,
    anonKey: cfg.anonKey,
    voiceBaseUrl: hostedVoiceBase(),
  });
});

/** Local-only copy so a server restart or a different Vite port can refill keys. */
app.get("/api/local-creds", (_req, res) => {
  const creds = loadLocalCreds();
  if (supabasePublicConfig().configured) delete creds.datasiftApiKey;
  if (process.env.FLY_APP_NAME) delete creds.twilioApiKeySecret;
  res.json(creds);
});

app.get("/api/twilio-creds", async (req, res) => {
  const userId = await datasiftCallerId(req.header("authorization"));
  if (!userId) {
    res.status(401).json({ error: "Sign in first." });
    return;
  }
  const keys = envTwilio();
  res.json({
    twilioAccountSid: keys?.accountSid || "",
    twilioApiKeySid: keys?.apiKeySid || "",
    twilioApiKeySecret: keys?.apiKeySecret || "",
  });
});

app.post("/api/local-creds", (req, res) => {
  const body = req.body ?? {};
  const saved = saveLocalCreds({
    datasiftApiKey: supabasePublicConfig().configured
      ? ""
      : String(body.datasiftApiKey ?? ""),
    twilioAccountSid: String(body.twilioAccountSid ?? ""),
    twilioApiKeySid: String(body.twilioApiKeySid ?? ""),
    twilioApiKeySecret: String(body.twilioApiKeySecret ?? ""),
    publicBaseUrl: String(body.publicBaseUrl ?? ""),
    selectedCallerId: String(body.selectedCallerId ?? ""),
  });
  if (supabasePublicConfig().configured) delete saved.datasiftApiKey;
  res.json(saved);
});

/** Bootstrap an empty session id for stepwise Connections. */
app.post("/api/session/bootstrap", async (req, res) => {
  const existing = sessionIdFrom(req);
  const session =
    existing && sessions.has(existing) ? sessions.get(existing)! : createSession();
  await applyEnvTwilio(session);
  res.json({ ok: true, ...publicSession(session) });
});

app.get("/api/session/status", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  await applyEnvTwilio(session);
  res.json({ ok: true, ...publicSession(session) });
});

app.post("/api/session/disconnect", (req, res) => {
  const id = sessionIdFrom(req);
  if (id) sessions.delete(id);
  res.json({ ok: true });
});

app.post("/api/session/demo", (req, res) => {
  const session = getOrCreateSession(req);
  session.creds.demoMode = true;
  session.creds.datasiftApiKey = "demo";
  session.creds.twilio = {
    accountSid: "AC_demo",
    apiKeySid: "SK_demo",
    apiKeySecret: "demo",
    twimlAppSid: "AP_demo",
    callerId: "+15555550100",
  };
  session.siftConnected = true;
  session.twilioConnected = true;
  session.siftUser = { email: "demo@datasift.local", full_name: "Demo Operator" };
  session.smsInspection = {
    smsCapableNumbers: ["+15555550101"],
    brandCount: 1,
    brandStatuses: ["APPROVED"],
    campaigns: [
      {
        messagingServiceSid: "MG_demo",
        messagingServiceName: "Demo A2P",
        campaignSid: "QE_demo",
        campaignStatus: "VERIFIED",
        description: "Demo campaign",
        phoneNumbers: ["+15555550101"],
      },
    ],
    a2pReady: true,
    selectedSmsNumber: "+15555550101",
    selectedOnCampaign: true,
    summary: "Demo SMS ready · +15555550101 on verified campaign.",
  };
  session.twilioNumbers = [
    {
      sid: "PN_demo_1",
      phoneNumber: "+15555550100",
      friendlyName: "Demo SiftPhone",
      capabilities: { voice: true, sms: false, mms: false },
      voiceUrl: null,
      voiceApplicationSid: "AP_demo",
    },
    {
      sid: "PN_demo_2",
      phoneNumber: "+15555550101",
      friendlyName: "Demo secondary",
      capabilities: { voice: true, sms: true, mms: false },
      voiceUrl: null,
      voiceApplicationSid: null,
    },
  ];
  session.voiceUrlConfigured = true;
  session.twilioChecks = {
    credentialsToken: "pass",
    outboundNumber: "pass",
    incomingRouting: "pass",
    messages: {
      credentialsToken: "Demo token path",
      outboundNumber: "+15555550100",
      incomingRouting: "Demo routing",
    },
  };
  res.json({ ok: true, ...publicSession(session) });
});

app.post("/api/session/connect-datasift", async (req, res) => {
  try {
    const session = getOrCreateSession(req);
    const apiKey = String(req.body.datasiftApiKey ?? "").trim();
    if (!apiKey) {
      res.status(400).json({ error: "DataSift Open API key is required." });
      return;
    }
    const user = await validateUser(apiKey);
    const u = user as Record<string, unknown>;
    if (supabasePublicConfig().configured) {
      session.datasiftUserId = await saveUserDatasiftKey(req.header("authorization"), apiKey);
    } else {
      session.datasiftUserId = "";
      saveLocalCreds({ datasiftApiKey: apiKey });
    }
    session.creds.datasiftApiKey = apiKey;
    session.creds.demoMode = false;
    session.siftConnected = true;
    session.siftUser = {
      uuid: typeof u.uuid === "string" ? u.uuid : undefined,
      email: typeof u.email === "string" ? u.email : undefined,
      first_name: typeof u.first_name === "string" ? u.first_name : undefined,
      last_name: typeof u.last_name === "string" ? u.last_name : undefined,
      full_name:
        typeof u.full_name === "string"
          ? u.full_name
          : [u.first_name, u.last_name].filter(Boolean).join(" ") || undefined,
    };
    res.json({ ok: true, ...publicSession(session) });
  } catch (err) {
    const message = err instanceof Error ? err.message : "DataSift connect failed";
    const body = err instanceof SiftError ? err.body : undefined;
    res.status(err instanceof SiftError ? err.status : 400).json({ error: message, body });
  }
});

app.post("/api/session/disconnect-datasift", (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  if (session.creds.demoMode) {
    res.json({ ok: true, ...publicSession(session) });
    return;
  }
  session.creds.datasiftApiKey = "";
  session.siftConnected = false;
  session.siftUser = undefined;
  session.datasiftUserId = "";
  res.json({ ok: true, ...publicSession(session) });
});

type ConnectedTwilio = {
  twilio: TwilioCreds;
  numbers: SessionRecord["twilioNumbers"];
  publicBaseUrl: string;
  voiceUrlConfigured: boolean;
  twilioChecks: TwilioVoiceChecks;
  smsInspection: SessionRecord["smsInspection"];
  twilioConnected: boolean;
  twimlAppSid: string;
};

function envTwilio() {
  const accountSid = process.env.TWILIO_ACCOUNT_SID?.trim() || "";
  const apiKeySid = process.env.TWILIO_API_KEY_SID?.trim() || "";
  const apiKeySecret = process.env.TWILIO_API_KEY_SECRET?.trim() || "";
  const callerId = process.env.TWILIO_CALLER_ID?.trim() || "";
  if (!accountSid || !apiKeySid || !apiKeySecret) return null;
  return { accountSid, apiKeySid, apiKeySecret, callerId };
}

function copyTwilio(session: SessionRecord, state: ConnectedTwilio) {
  session.creds.twilio = state.twilio;
  session.creds.demoMode = false;
  session.twilioConnected = state.twilioConnected;
  session.twilioNumbers = state.numbers;
  session.publicBaseUrl = state.publicBaseUrl;
  session.voiceUrlConfigured = state.voiceUrlConfigured;
  session.twilioChecks = state.twilioChecks;
  session.smsInspection = state.smsInspection;
}

async function connectTwilioAccount(
  accountSid: string,
  apiKeySid: string,
  apiKeySecret: string,
  publicBaseUrl: string,
  callerHint: string,
): Promise<ConnectedTwilio> {
  assertTwilioKeys({ accountSid, apiKeySid, apiKeySecret });
  const numbers = await listVoiceNumbers({ accountSid, apiKeySid, apiKeySecret });
  const voiceNumbers = numbers.filter((n) => n.capabilities.voice);
  const appInfo = await ensureTwimlApp(
    { accountSid, apiKeySid, apiKeySecret },
    publicBaseUrl,
  );
  const preferred =
    voiceNumbers.find((n) => n.phoneNumber === callerHint)?.phoneNumber || "";
  const twilio: TwilioCreds = {
    accountSid,
    apiKeySid,
    apiKeySecret,
    twimlAppSid: appInfo.sid,
    callerId: preferred,
  };
  let tokenOk = false;
  try {
    mintVoiceToken(twilio, "softphone-probe");
    tokenOk = true;
  } catch {
    tokenOk = false;
  }
  let inboundRouteError = "";
  if (appInfo.voiceUrlConfigured) {
    inboundRouteError = await routeVoiceNumbers(twilio, numbers, appInfo.sid);
  }
  const twilioChecks = evaluateVoiceChecks({
    tokenOk,
    numbers,
    selectedCallerId: preferred,
    twimlAppSid: appInfo.sid,
    voiceUrlConfigured: appInfo.voiceUrlConfigured,
  });
  if (inboundRouteError) {
    twilioChecks.incomingRouting = "pending";
    twilioChecks.messages.incomingRouting = inboundRouteError;
  }
  let smsInspection: SessionRecord["smsInspection"] = null;
  if (tokenOk) {
    try {
      smsInspection = await inspectSms(twilio, numbers, preferred);
    } catch {
      smsInspection = null;
    }
  }
  return {
    twilio,
    numbers,
    publicBaseUrl,
    voiceUrlConfigured: appInfo.voiceUrlConfigured,
    twilioChecks,
    smsInspection,
    twilioConnected: tokenOk,
    twimlAppSid: appInfo.sid,
  };
}

let envTwilioState: ConnectedTwilio | null = null;
let envTwilioAttempted = false;

async function applyEnvTwilio(session: SessionRecord) {
  if (session.twilioConnected || session.creds.demoMode) return;
  const keys = envTwilio();
  if (!keys) return;
  if (!envTwilioState && !envTwilioAttempted) {
    envTwilioAttempted = true;
    try {
      envTwilioState = await connectTwilioAccount(
        keys.accountSid,
        keys.apiKeySid,
        keys.apiKeySecret,
        hostedVoiceBase() || DEFAULT_PUBLIC_BASE,
        keys.callerId,
      );
      if (!envTwilioState.twilioConnected) {
        console.error("Twilio env keys listed numbers, but the voice token failed.");
      }
    } catch (err) {
      console.error(
        "Twilio env connect failed:",
        err instanceof Error ? err.message : "unknown",
      );
      return;
    }
  }
  if (!envTwilioState?.twilioConnected) return;
  copyTwilio(session, envTwilioState);
}

app.post("/api/session/connect-twilio", async (req, res) => {
  try {
    const session = getOrCreateSession(req);
    const accountSid = String(req.body.twilioAccountSid ?? "").trim();
    const apiKeySid = String(req.body.twilioApiKeySid ?? "").trim();
    const apiKeySecret = String(req.body.twilioApiKeySecret ?? "").trim();
    const hosted = hostedVoiceBase();
    const publicBaseUrl = (
      hosted ||
      String(req.body.publicBaseUrl ?? session.publicBaseUrl ?? "")
    )
      .trim()
      .replace(/\/$/, "");
    const callerHint = session.creds.twilio?.callerId || envTwilio()?.callerId || "";
    const state = await connectTwilioAccount(
      accountSid,
      apiKeySid,
      apiKeySecret,
      publicBaseUrl,
      callerHint,
    );
    copyTwilio(session, state);
    saveLocalCreds({
      twilioAccountSid: accountSid,
      twilioApiKeySid: apiKeySid,
      twilioApiKeySecret: apiKeySecret,
      publicBaseUrl,
    });

    if (!state.twilioConnected) {
      res.status(400).json({
        error: "Keys looked up numbers, but Voice token mint failed. Check API Key permissions.",
        ...publicSession(session),
      });
      return;
    }

    res.json({
      ok: true,
      twimlApp: { sid: state.twimlAppSid, voiceUrlConfigured: state.voiceUrlConfigured },
      ...publicSession(session),
    });
  } catch (err) {
    const code = (err as { code?: number })?.code;
    const error =
      code === 70051 || code === 20003
        ? "Twilio rejected these keys. Check that the Client Secret belongs to this SK… key, " +
          "the key wasn't deleted, and your Twilio account isn't suspended (e.g. negative balance)."
        : err instanceof Error
          ? err.message
          : "Twilio connect failed";
    res.status(400).json({ error });
  }
});

app.post("/api/session/select-number", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  if (!session.creds.twilio) {
    res.status(400).json({ error: "Connect Twilio first." });
    return;
  }
  const phoneNumber = String(req.body.phoneNumber ?? "").trim();
  const match = session.twilioNumbers.find((n) => n.phoneNumber === phoneNumber);
  if (!match) {
    res.status(400).json({ error: "Number is not on this Twilio account." });
    return;
  }
  if (!match.capabilities.voice) {
    res.status(400).json({ error: "Selected number is not voice-capable." });
    return;
  }
  const allowed = await assertNumberAllowed(req.header("authorization"), phoneNumber);
  if (!allowed.ok) {
    res.status(allowed.status).json({ error: allowed.error });
    return;
  }
  session.creds.twilio.callerId = phoneNumber;
  if (
    session.voiceUrlConfigured &&
    match.voiceApplicationSid !== session.creds.twilio.twimlAppSid
  ) {
    try {
      await routeNumberToApp(
        session.creds.twilio,
        match.sid,
        session.creds.twilio.twimlAppSid,
      );
      match.voiceApplicationSid = session.creds.twilio.twimlAppSid;
    } catch (err) {
      res.status(400).json({
        error:
          err instanceof Error
            ? err.message
            : "Could not point this number at SiftPhone.",
      });
      return;
    }
  }
  session.twilioChecks = evaluateVoiceChecks({
    tokenOk: true,
    numbers: session.twilioNumbers,
    selectedCallerId: phoneNumber,
    twimlAppSid: session.creds.twilio.twimlAppSid,
    voiceUrlConfigured: session.voiceUrlConfigured,
  });
  if (session.smsInspection) {
    const smsCapable = session.twilioNumbers
      .filter((n) => n.capabilities.sms)
      .map((n) => n.phoneNumber);
    const selectedSmsNumber = smsCapable.includes(phoneNumber)
      ? phoneNumber
      : session.smsInspection.selectedSmsNumber;
    session.smsInspection = {
      ...session.smsInspection,
      selectedSmsNumber,
      selectedOnCampaign: Boolean(
        selectedSmsNumber &&
          session.smsInspection.campaigns.some((c) =>
            c.phoneNumbers.includes(selectedSmsNumber),
          ),
      ),
    };
  }
  res.json({ ok: true, ...publicSession(session) });
});

/** Re-fetch incoming numbers from Twilio without re-entering API keys. */
app.post("/api/twilio/sms/send", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  const to = String(req.body.to ?? "").trim();
  const body = String(req.body.body ?? "").trim();
  const fromOverride = String(req.body.from ?? "").trim() || null;
  if (!to || !body) {
    res.status(400).json({ error: "to and body are required" });
    return;
  }
  if (session.creds.demoMode) {
    res.json({
      demo: true,
      sid: "SM_demo",
      to,
      from:
        fromOverride ||
        session.smsInspection?.selectedSmsNumber ||
        session.creds.twilio?.callerId ||
        null,
      body,
      status: "queued",
    });
    return;
  }
  const twilio = session.creds.twilio;
  if (!twilio) {
    res.status(400).json({ error: "Connect Twilio first." });
    return;
  }
  try {
    const from =
      fromOverride ||
      session.smsInspection?.selectedSmsNumber ||
      (session.twilioNumbers.find(
        (n) => n.phoneNumber === twilio.callerId && n.capabilities.sms,
      )?.phoneNumber ??
        session.twilioNumbers.find((n) => n.capabilities.sms)?.phoneNumber) ||
      twilio.callerId;
    const smsAllowed = await assertNumberAllowed(req.header("authorization"), from);
    if (!smsAllowed.ok) {
      res.status(smsAllowed.status).json({ error: smsAllowed.error });
      return;
    }
    const msg = await sendSms(twilio, { to, body, from });
    res.json({
      sid: msg.sid,
      to: msg.to,
      from: msg.from,
      status: msg.status,
      body: msg.body,
    });
  } catch (err) {
    res.status(400).json({
      error: err instanceof Error ? err.message : "SMS send failed",
    });
  }
});

app.get("/api/twilio/sms/status", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  if (session.creds.demoMode) {
    res.json({ ok: true, smsInspection: session.smsInspection });
    return;
  }
  const twilio = session.creds.twilio;
  if (!twilio) {
    res.status(400).json({ error: "Connect Twilio first." });
    return;
  }
  try {
    session.smsInspection = await inspectSms(
      twilio,
      session.twilioNumbers,
      twilio.callerId,
    );
    res.json({ ok: true, smsInspection: session.smsInspection });
  } catch (err) {
    res.status(400).json({
      error: err instanceof Error ? err.message : "Could not inspect SMS / A2P",
    });
  }
});

app.post("/api/twilio/numbers/refresh", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  if (session.creds.demoMode) {
    res.json({ ok: true, ...publicSession(session) });
    return;
  }
  const twilio = session.creds.twilio;
  if (!twilio) {
    res.status(400).json({ error: "Connect Twilio first." });
    return;
  }
  try {
    const numbers = await listVoiceNumbers(twilio);
    const voiceNumbers = numbers.filter((n) => n.capabilities.voice);
    const previous = twilio.callerId;
    const preferred =
      voiceNumbers.find((n) => n.phoneNumber === previous)?.phoneNumber || "";
    twilio.callerId = preferred;
    session.twilioNumbers = numbers;
    if (session.voiceUrlConfigured) {
      await routeVoiceNumbers(twilio, numbers, twilio.twimlAppSid);
    }
    session.twilioChecks = evaluateVoiceChecks({
      tokenOk: true,
      numbers,
      selectedCallerId: preferred,
      twimlAppSid: twilio.twimlAppSid,
      voiceUrlConfigured: session.voiceUrlConfigured,
    });
    try {
      session.smsInspection = await inspectSms(twilio, numbers, preferred);
    } catch {
      session.smsInspection = null;
    }
    res.json({ ok: true, ...publicSession(session) });
  } catch (err) {
    res.status(400).json({
      error: err instanceof Error ? err.message : "Could not refresh numbers",
    });
  }
});

app.post("/api/twilio/numbers/search", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  const gate = await assertTeamAdmin(req.header("authorization"));
  if (!gate.ok) {
    res.status(gate.status).json({ error: gate.error });
    return;
  }
  const twilio = session.creds.twilio;
  if (!twilio || session.creds.demoMode) {
    res.status(400).json({ error: "Connect Twilio first." });
    return;
  }
  const country = String(req.body?.country ?? "US").toUpperCase();
  if (country !== "US" && country !== "CA") {
    res.status(400).json({ error: "Search US or Canada local numbers." });
    return;
  }
  try {
    const numbers = await searchAvailableNumbers(twilio, {
      country,
      areaCode: String(req.body?.areaCode ?? ""),
      contains: String(req.body?.contains ?? ""),
    });
    res.json({ numbers });
  } catch (err) {
    res.status(400).json({
      error: err instanceof Error ? err.message : "Could not search Twilio numbers",
    });
  }
});

app.post("/api/twilio/numbers/buy", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  const gate = await assertTeamAdmin(req.header("authorization"));
  if (!gate.ok) {
    res.status(gate.status).json({ error: gate.error });
    return;
  }
  const twilio = session.creds.twilio;
  if (!twilio || session.creds.demoMode) {
    res.status(400).json({ error: "Connect Twilio first." });
    return;
  }
  const phoneNumber = String(req.body?.phoneNumber ?? "").trim();
  if (!phoneNumber.startsWith("+")) {
    res.status(400).json({ error: "Pick a number from the search results." });
    return;
  }
  const rawPurpose = String(req.body?.purpose ?? "cold_call");
  const purpose = (LINE_PURPOSES as readonly string[]).includes(rawPurpose)
    ? (rawPurpose as LinePurpose)
    : "cold_call";
  try {
    await buyIncomingNumber(twilio, {
      phoneNumber,
      friendlyName: PURPOSE_LABELS[purpose],
      twimlAppSid: twilio.twimlAppSid,
    });
    session.twilioNumbers = await listVoiceNumbers(twilio);
    if (session.voiceUrlConfigured) {
      await routeVoiceNumbers(twilio, session.twilioNumbers, twilio.twimlAppSid);
    }
    res.json({ ok: true, phoneNumber, purpose, ...publicSession(session) });
  } catch (err) {
    res.status(400).json({ error: explainPurchaseError(err) });
  }
});

app.post("/api/twilio/numbers/rename", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  const gate = await assertTeamAdmin(req.header("authorization"));
  if (!gate.ok) {
    res.status(gate.status).json({ error: gate.error });
    return;
  }
  const sid = String(req.body?.sid ?? "").trim();
  const friendlyName = String(req.body?.friendlyName ?? "").trim();
  if (!sid || !friendlyName) {
    res.status(400).json({ error: "Need a number and a name." });
    return;
  }
  const match = session.twilioNumbers.find((n) => n.sid === sid);
  if (!match) {
    res.status(404).json({ error: "That number is not on this Twilio account." });
    return;
  }
  const twilio = session.creds.twilio;
  if (!twilio) {
    res.status(400).json({ error: "Connect Twilio first." });
    return;
  }
  try {
    await renameIncomingNumber(twilio, sid, friendlyName);
    session.twilioNumbers = await listVoiceNumbers(twilio);
    res.json({ ok: true, ...publicSession(session) });
  } catch (err) {
    res.status(400).json({
      error: err instanceof Error ? err.message : "Could not rename the number",
    });
  }
});

app.get("/api/team/lines", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  const result = await visibleLines(
    req.header("authorization"),
    session.twilioNumbers.map((n) => n.phoneNumber),
  );
  if (!result.ok) {
    res.status(result.status).json({ error: result.error });
    return;
  }
  res.json({ lines: "lines" in result ? result.lines : null });
});

app.get("/api/team/status", async (_req, res) => {
  try {
    const needsAdmin = await teamNeedsAdmin();
    res.json({ needsAdmin, canCreateAdmin: needsAdmin && firstAdminAllowedHere() });
  } catch (err) {
    res.status(400).json({
      error: err instanceof Error ? err.message : "Could not check the team",
    });
  }
});

app.post("/api/team/bootstrap", async (req, res) => {
  try {
    await createFirstAdmin({
      email: String(req.body?.email ?? ""),
      password: String(req.body?.password ?? ""),
      displayName: String(req.body?.displayName ?? ""),
    });
    res.json({ ok: true });
  } catch (err) {
    res.status(400).json({
      error: err instanceof Error ? err.message : "Could not create the admin",
    });
  }
});

app.post("/api/team/invite", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  const gate = await assertTeamAdmin(req.header("authorization"));
  if (!gate.ok) {
    res.status(gate.status).json({ error: gate.error });
    return;
  }
  try {
    await inviteTeamMember({
      email: String(req.body?.email ?? ""),
      password: String(req.body?.password ?? ""),
      displayName: String(req.body?.displayName ?? ""),
      role: String(req.body?.role ?? ""),
      allowedPurposes: Array.isArray(req.body?.allowedPurposes)
        ? req.body.allowedPurposes.map((item: unknown) => String(item))
        : [],
    });
    res.json({ ok: true });
  } catch (err) {
    res.status(400).json({
      error: err instanceof Error ? err.message : "Could not invite that person",
    });
  }
});

app.get("/api/twilio/token", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  if (session.creds.demoMode) {
    res.status(400).json({
      error: "Demo mode has no live Twilio token. Connect real Twilio credentials to place calls.",
    });
    return;
  }
  const twilio = session.creds.twilio;
  if (!twilio?.callerId || !twilio.twimlAppSid) {
    res.status(400).json({ error: "Set the number you call from on your profile." });
    return;
  }
  const tokenAllowed = await assertNumberAllowed(req.header("authorization"), twilio.callerId);
  if (!tokenAllowed.ok) {
    res.status(tokenAllowed.status).json({ error: tokenAllowed.error });
    return;
  }
  try {
    const token = mintVoiceToken(twilio, CLIENT_IDENTITY);
    res.json({
      token,
      identity: CLIENT_IDENTITY,
      callerId: twilio.callerId,
    });
  } catch (err) {
    res.status(400).json({
      error: err instanceof Error ? err.message : "Token mint failed",
    });
  }
});

app.get("/api/twilio/numbers", (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  res.json({
    numbers: session.twilioNumbers,
    selected: session.creds.twilio?.callerId ?? null,
    checks: session.twilioChecks,
  });
});

function publicVoiceBase(): string {
  const fromEnv = process.env.PUBLIC_BASE_URL?.replace(/\/$/, "") || "";
  if (fromEnv && isPublicVoiceBaseUrl(fromEnv)) return fromEnv;
  for (const s of sessions.values()) {
    const base = s.publicBaseUrl?.replace(/\/$/, "") ?? "";
    if (base && isPublicVoiceBaseUrl(base)) return base;
  }
  return "";
}

/** Twilio hits this publicly — SoftPhone TwiML App Voice URL. */
app.post("/twiml/voice", async (req, res) => {
  const fromLeg = String(req.body.From ?? "");
  const to = String(req.body.To ?? req.body.to ?? "").trim();
  const callerIdParam = String(req.body.callerId ?? "").trim();

  // A PSTN caller. From is client:… only when this browser placed the call.
  if (!fromLeg.startsWith("client:")) {
    const base = publicVoiceBase();
    const action = base ? `${base}/twiml/inbound-done` : undefined;
    const called = String(req.body.Called ?? req.body.To ?? "").trim();
    const purpose = await purposeForNumber(called);
    res.type("text/xml").send(
      inboundTwiml([CLIENT_IDENTITY], action, {
        Called: called,
        Purpose: purpose,
      }),
    );
    return;
  }

  let from = callerIdParam;
  if (!from) {
    for (const s of sessions.values()) {
      if (s.creds.twilio?.callerId) {
        from = s.creds.twilio.callerId;
        break;
      }
    }
  }

  if (!to || !from) {
    res
      .type("text/xml")
      .status(200)
      .send(
        `<?xml version="1.0" encoding="UTF-8"?><Response><Say>SiftPhone is missing caller ID or destination.</Say></Response>`,
      );
    return;
  }

  res.type("text/xml").send(dialTwiml(to, from));
});

/** Runs after an inbound Dial ends. The spoken fallback plays only on a miss. */
app.post("/twiml/inbound-done", (req, res) => {
  const status = String(req.body.DialCallStatus ?? "");
  res.type("text/xml").send(inboundFinishedTwiml(status));
});

app.use("/api/sift", async (req, res, next) => {
  const session = requireSession(req, res);
  if (!session) return;
  if (!supabasePublicConfig().configured || !session.siftConnected || session.creds.demoMode) {
    next();
    return;
  }
  const caller = await datasiftCallerId(req.header("authorization"));
  if (!caller || caller !== session.datasiftUserId) {
    session.creds.datasiftApiKey = "";
    session.siftConnected = false;
    session.siftUser = undefined;
    session.datasiftUserId = "";
    res.status(401).json({ error: "Connect your DataSift key." });
    return;
  }
  next();
});

app.get("/api/sift/user", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  if (session.creds.demoMode) {
    res.json({ results: session.siftUser });
    return;
  }
  if (!session.siftConnected) {
    res.status(400).json({ error: "Connect DataSift first." });
    return;
  }
  try {
    res.json(await validateUser(session.creds.datasiftApiKey));
  } catch (err) {
    sendSiftError(res, err);
  }
});

app.get("/api/sift/presets", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  const offset = Number(req.query.offset ?? 0);
  const limit = Number(req.query.limit ?? 25);
  if (!Number.isSafeInteger(offset) || offset < 0 || !Number.isInteger(limit) || limit < 1 || limit > 25) {
    res.status(400).json({error: "Invalid preset page."});
    return;
  }
  if (session.creds.demoMode) {
    res.json({
      count: 9, more: offset + limit < 9,
      source: "demo",
      results: [
        {
          uuid: "demo-preset-1",
          title: "New lead follow-up",
          folderUuid: "demo-folder-1",
          folderTitle: "Calling presets",
          count: 128,
        },
        {
          uuid: "demo-preset-2",
          title: "Follow-up calls",
          folderUuid: "demo-folder-1",
          folderTitle: "Calling presets",
          count: 94,
        },
        {
          uuid: "demo-preset-3",
          title: "Cold lead follow-up",
          folderUuid: "demo-folder-1",
          folderTitle: "Calling presets",
          count: 56,
        },
        {
          uuid: "demo-preset-4",
          title: "Absentee owners",
          folderUuid: "demo-folder-2",
          folderTitle: "Ownership",
          count: 342,
        },
        {
          uuid: "demo-preset-5",
          title: "Corporate owners",
          folderUuid: "demo-folder-2",
          folderTitle: "Ownership",
          count: 87,
        },
        {
          uuid: "demo-preset-6",
          title: "Verified mobile numbers",
          folderUuid: "demo-folder-3",
          folderTitle: "Skiptrace & verification",
          count: 216,
        },
        {
          uuid: "demo-preset-7",
          title: "Needs phone verification",
          folderUuid: "demo-folder-3",
          folderTitle: "Skiptrace & verification",
          count: 73,
        },
        {
          uuid: "demo-preset-8",
          title: "High equity prospects",
          folderUuid: "demo-folder-4",
          folderTitle: "List membership",
          count: 412,
        },
        {
          uuid: "demo-preset-9",
          title: "Driving for dollars",
          folderUuid: "demo-folder-4",
          folderTitle: "List membership",
          count: 65,
        },
      ].slice(offset, offset + limit),
    });
    return;
  }
  if (!session.siftConnected) {
    res.status(400).json({ error: "Connect DataSift first." });
    return;
  }
  try {
    res.json(await listPresetsForSoftPhone(session.creds.datasiftApiKey, offset, limit));
  } catch (err) {
    if (err instanceof SiftError && err.status === 429) res.set("Retry-After", String(err.retryAfter));
    sendSiftError(res, err);
  }
});

app.get("/api/sift/property-tags", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  if (session.creds.demoMode) {
    res.json({
      results: [
        { uuid: "demo-tag-1", title: "Called through" },
        { uuid: "demo-tag-2", title: "SEND MAIL" },
      ],
    });
    return;
  }
  try {
    res.json(await listPropertyTags(session.creds.datasiftApiKey));
  } catch (err) {
    sendSiftError(res, err);
  }
});

app.get("/api/sift/phone-tags", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  if (session.creds.demoMode) {
    res.json({
      results: [
        { title: "DNC" },
        { title: "Relative" },
        { title: "Wife" },
        { title: "Husband" },
        { title: "Spanish Speaking" },
      ],
    });
    return;
  }
  if (!session.siftConnected) {
    res.status(400).json({ error: "Connect DataSift first." });
    return;
  }
  try {
    res.json(await listPhoneTags(session.creds.datasiftApiKey));
  } catch (err) {
    sendSiftError(res, err);
  }
});

/** Leave demo mode and clear the in-memory demo session flag. */
app.post("/api/session/exit-demo", async (req, res) => {
  const session = getOrCreateSession(req);
  session.creds.demoMode = false;
  session.siftConnected = false;
  session.twilioConnected = false;
  session.creds.datasiftApiKey = "";
  session.creds.twilio = null;
  session.twilioNumbers = [];
  session.twilioChecks = emptyChecks();
  session.voiceUrlConfigured = false;
  session.siftUser = undefined;
  res.json({ ok: true, ...publicSession(session) });
});

app.get("/api/sift/statuses", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  if (session.creds.demoMode) {
    res.json({
      results: [
        { title: "New Lead" },
        { title: "No Contact" },
        { title: "Warm Lead" },
        { title: "Not Interested" },
        { title: "Wrong Number" },
      ],
    });
    return;
  }
  try {
    res.json(await listStatuses(session.creds.datasiftApiKey));
  } catch (err) {
    sendSiftError(res, err);
  }
});

app.post("/api/sift/properties/search", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  const presetUuid = req.body?.presetUuid
    ? String(req.body.presetUuid)
    : null;
  const limit = Number(req.body?.limit ?? 50);
  const offset = Number(req.body?.offset ?? 0);
  const ordering = req.body?.ordering;
  const search =
    typeof req.body?.search === "string" ? req.body.search.trim() : "";

  console.log(
    `[softphone] properties/search session=${session.id.slice(0, 8)} demo=${session.creds.demoMode} preset=${presetUuid ?? "(none)"} search=${search ? "yes" : "no"}`,
  );

  if (session.creds.demoMode) {
    const q = search.toLowerCase();
    const filtered = q
      ? DEMO_PROPERTIES.filter((p) => {
          const hay = [p.full_address, p.owner?.full_name]
            .filter(Boolean)
            .join(" ")
            .toLowerCase();
          return hay.includes(q);
        })
      : DEMO_PROPERTIES;
    const page = filtered.slice(offset, offset + limit);
    res.json({
      count: filtered.length,
      total: filtered.length,
      results: page,
      source: "demo",
      presetUuid,
      search: search || null,
    });
    return;
  }

  if (!session.siftConnected || !session.creds.datasiftApiKey) {
    res.status(400).json({
      error: "Connect DataSift before loading preset properties.",
    });
    return;
  }

  try {
    const apiKey = session.creds.datasiftApiKey;

    // Ensure we have the authenticated user uuid (needed to resolve "me" in task filters).
    if (!session.siftUser?.uuid) {
      try {
        const user = (await validateUser(apiKey)) as Record<string, unknown>;
        if (typeof user.uuid === "string") {
          session.siftUser = {
            ...(session.siftUser ?? {}),
            uuid: user.uuid,
            email:
              typeof user.email === "string"
                ? user.email
                : session.siftUser?.email,
            first_name:
              typeof user.first_name === "string"
                ? user.first_name
                : session.siftUser?.first_name,
            last_name:
              typeof user.last_name === "string"
                ? user.last_name
                : session.siftUser?.last_name,
            full_name:
              typeof user.full_name === "string"
                ? user.full_name
                : session.siftUser?.full_name,
          };
        }
      } catch {
        /* continue without uuid */
      }
    }

    const data = presetUuid
      ? await searchPropertiesByPreset(apiKey, presetUuid, {
          limit,
          offset,
          ordering,
          userUuid: session.siftUser?.uuid ?? null,
          search: search || null,
        })
      : await searchProperties(apiKey, {
          limit,
          offset,
          ordering,
          query: {
            must: toApplyMust({
              ...((req.body.query?.must ?? req.body.must ?? {}) as Record<
                string,
                unknown
              >),
              ...(search ? { search } : {}),
            }),
          },
        });

    const { results, total } = normalizePropertyResults(data);
    const softphoneMeta =
      data && typeof data === "object"
        ? (data as { _softphone?: unknown })._softphone
        : undefined;
    console.log(
      `[softphone] properties/search done preset=${presetUuid ?? "(none)"} results=${results.length} total=${total} user=${session.siftUser?.uuid ?? "unknown"}`,
    );
    res.json({
      results,
      total,
      count: total,
      presetUuid,
      ...(softphoneMeta ? { _softphone: softphoneMeta } : {}),
    });
  } catch (err) {
    console.error("[softphone] properties/search failed", err);
    sendSiftError(res, err);
  }
});

app.get("/api/sift/properties/:uuid", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  if (session.creds.demoMode) {
    const found = DEMO_PROPERTIES.find((p) => p.uuid === req.params.uuid);
    if (!found) {
      res.status(404).json({ error: "Demo property not found" });
      return;
    }
    res.json(found);
    return;
  }
  try {
    res.json(await getProperty(session.creds.datasiftApiKey, req.params.uuid));
  } catch (err) {
    sendSiftError(res, err);
  }
});

app.get("/api/sift/properties/:uuid/activity", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  if (session.creds.demoMode) {
    res.json(
      DEMO_ACTIVITY[req.params.uuid] ?? {
        lastTouched: null,
        totalCalls: 0,
        truncated: false,
      },
    );
    return;
  }
  if (!session.siftConnected || !session.creds.datasiftApiKey) {
    res.status(400).json({ error: "Connect DataSift first." });
    return;
  }
  try {
    res.json(
      await getPropertyActivitySummary(
        session.creds.datasiftApiKey,
        req.params.uuid,
      ),
    );
  } catch (err) {
    sendSiftError(res, err);
  }
});

app.get("/api/sift/properties/:uuid/messages", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  if (session.creds.demoMode) {
    res.json({
      notes: DEMO_NOTES[req.params.uuid] ?? [],
      errors: [],
      source: "demo",
    });
    return;
  }
  if (!session.siftConnected || !session.creds.datasiftApiKey) {
    res.status(400).json({ error: "Connect DataSift first." });
    return;
  }
  const ownerUuid =
    typeof req.query.ownerUuid === "string" && req.query.ownerUuid.trim()
      ? req.query.ownerUuid.trim()
      : null;
  try {
    const boards = await listPropertyBoards(
      session.creds.datasiftApiKey,
      req.params.uuid,
      ownerUuid,
    );
    res.json(boards);
  } catch (err) {
    sendSiftError(res, err);
  }
});

app.post("/api/sift/properties/:uuid/status", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  if (session.creds.demoMode) {
    res.json({ error: null, status: 1, demo: true, applied: req.body.status });
    return;
  }
  try {
    res.json(
      await setPropertyStatus(
        session.creds.datasiftApiKey,
        req.params.uuid,
        req.body.status ?? null,
      ),
    );
  } catch (err) {
    sendSiftError(res, err);
  }
});

app.post("/api/sift/properties/:uuid/tags", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  const tags = Array.isArray(req.body.tags)
    ? req.body.tags.map((t: unknown) => String(t).trim()).filter(Boolean)
    : [];
  if (!tags.length) {
    res.status(400).json({ error: "tags array is required" });
    return;
  }
  if (session.creds.demoMode) {
    res.json({ demo: true, tags_add: tags });
    return;
  }
  try {
    res.json(
      await addPropertyTags(
        session.creds.datasiftApiKey,
        req.params.uuid,
        tags,
      ),
    );
  } catch (err) {
    sendSiftError(res, err);
  }
});

app.post("/api/sift/properties/:uuid/note", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  const message = String(req.body.message ?? "").trim();
  if (!message) {
    res.status(400).json({ error: "message is required" });
    return;
  }
  if (session.creds.demoMode) {
    res.status(201).json({ demo: true, message });
    return;
  }
  try {
    res
      .status(201)
      .json(
        await addPropertyNote(
          session.creds.datasiftApiKey,
          req.params.uuid,
          message,
        ),
      );
  } catch (err) {
    sendSiftError(res, err);
  }
});

app.post("/api/sift/owners/:uuid/note", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  const message = String(req.body.message ?? "").trim();
  if (!message) {
    res.status(400).json({ error: "message is required" });
    return;
  }
  if (session.creds.demoMode) {
    res.status(201).json({ demo: true, message, board: "owner" });
    return;
  }
  try {
    res
      .status(201)
      .json(
        await addOwnerNote(
          session.creds.datasiftApiKey,
          req.params.uuid,
          message,
        ),
      );
  } catch (err) {
    sendSiftError(res, err);
  }
});

app.post("/api/sift/owners/:uuid/phones", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  if (session.creds.demoMode) {
    res.json({ demo: true, phones: req.body.phones ?? [] });
    return;
  }
  try {
    res.json(
      await upsertPhones(
        session.creds.datasiftApiKey,
        req.params.uuid,
        req.body.phones ?? [],
      ),
    );
  } catch (err) {
    sendSiftError(res, err);
  }
});

app.post("/api/sift/owners/:uuid/phone-status", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  if (session.creds.demoMode) {
    res.json({ demo: true, ...req.body });
    return;
  }
  try {
    res.json(
      await addPhoneStatus(
        session.creds.datasiftApiKey,
        req.params.uuid,
        req.body,
      ),
    );
  } catch (err) {
    sendSiftError(res, err);
  }
});

app.post("/api/sift/properties/:uuid/call-attempts", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  if (session.creds.demoMode) {
    res.json({
      demo: true,
      predictivecall_attempts: 1,
      target: "property",
    });
    return;
  }
  try {
    res.json(
      await incrementCallAttempts(
        session.creds.datasiftApiKey,
        req.params.uuid,
      ),
    );
  } catch (err) {
    sendSiftError(res, err);
  }
});

app.post("/api/sift/properties/lookup-phone", async (req, res) => {
  const session = requireSession(req, res);
  if (!session) return;
  const phone = String(req.body?.phone ?? "").trim();
  if (session.creds.demoMode) {
    res.json({
      results: DEMO_PROPERTIES.filter((p) =>
        (p.owner?.phones ?? []).some((ph) =>
          String(ph.number ?? "").includes(phone.replace(/\D/g, "").slice(-4)),
        ),
      ),
      total: 0,
      query: phone,
      source: "demo",
    });
    return;
  }
  if (!session.siftConnected || !session.creds.datasiftApiKey) {
    res.status(400).json({ error: "Connect DataSift first." });
    return;
  }
  try {
    res.json(
      await searchPropertiesByPhone(session.creds.datasiftApiKey, phone, {
        limit: Number(req.body?.limit ?? 25),
      }),
    );
  } catch (err) {
    sendSiftError(res, err);
  }
});

function sendSiftError(res: express.Response, err: unknown) {
  if (err instanceof SiftError) {
    res.status(err.status).json({ error: err.message, body: err.body });
    return;
  }
  res.status(500).json({
    error: err instanceof Error ? err.message : "Unexpected DataSift error",
  });
}

const distDir = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "dist");
if (existsSync(path.join(distDir, "index.html"))) {
  app.use(express.static(distDir));
  app.use((req, res, next) => {
    if (req.method !== "GET") {
      next();
      return;
    }
    if (req.path.startsWith("/api") || req.path.startsWith("/twiml")) {
      next();
      return;
    }
    res.sendFile(path.join(distDir, "index.html"));
  });
}

app.listen(PORT, () => {
  console.log(`SiftPhone server on http://localhost:${PORT}`);
  console.log(`TwiML Voice URL should be ${DEFAULT_PUBLIC_BASE}/twiml/voice`);
});
