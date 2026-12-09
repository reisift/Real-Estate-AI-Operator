import twilio from "twilio";
import type { TwilioCreds, TwilioPhoneNumber, TwilioVoiceChecks } from "./types.js";

const { AccessToken } = twilio.jwt;
const { VoiceGrant } = AccessToken;

const APP_FRIENDLY_NAME = "SiftPhone";
const LEGACY_APP_NAME = "DataSift SoftPhone";

/** Browser client the inbound TwiML dials. The access token uses the same name. */
export const CLIENT_IDENTITY = "softphone-user";

export function twilioClient(creds: Pick<TwilioCreds, "accountSid" | "apiKeySid" | "apiKeySecret">) {
  return twilio(creds.apiKeySid, creds.apiKeySecret, {
    accountSid: creds.accountSid,
  });
}

export function mintVoiceToken(creds: TwilioCreds, identity: string) {
  const token = new AccessToken(
    creds.accountSid,
    creds.apiKeySid,
    creds.apiKeySecret,
    { identity, ttl: 3600 },
  );

  const grant = new VoiceGrant({
    outgoingApplicationSid: creds.twimlAppSid,
    incomingAllow: true,
  });
  token.addGrant(grant);
  return token.toJwt();
}

export function dialTwiml(to: string, callerId: string) {
  const response = new twilio.twiml.VoiceResponse();
  const dial = response.dial({ callerId });
  const trimmed = to.trim();
  if (trimmed.startsWith("client:")) {
    dial.client(trimmed.replace(/^client:/, ""));
  } else {
    dial.number(trimmed);
  }
  return response.toString();
}

/** PSTN caller → every open softphone. Parameters name the line they dialed. */
export function inboundTwiml(
  identities: string[],
  actionUrl?: string,
  params?: Record<string, string>,
) {
  const response = new twilio.twiml.VoiceResponse();
  const dial = response.dial({
    timeout: 25,
    ...(actionUrl ? { action: actionUrl, method: "POST" as const } : {}),
  });
  const ids = identities.length ? identities : [CLIENT_IDENTITY];
  for (const id of ids) {
    const client = dial.client();
    client.identity(id);
    for (const [name, value] of Object.entries(params ?? {})) {
      if (value) client.parameter({ name, value });
    }
  }
  return response.toString();
}

export function inboundFinishedTwiml(dialCallStatus: string) {
  const response = new twilio.twiml.VoiceResponse();
  if (dialCallStatus !== "completed" && dialCallStatus !== "answered") {
    response.say("No one is available to take your call. Please try again later.");
  }
  return response.toString();
}

/** Internal name shown in the Twilio console. Not caller ID, and not who the number belongs to. */
export async function renameIncomingNumber(
  creds: Pick<TwilioCreds, "accountSid" | "apiKeySid" | "apiKeySecret">,
  numberSid: string,
  friendlyName: string,
) {
  const client = twilioClient(creds);
  await client.incomingPhoneNumbers(numberSid).update({ friendlyName });
}

export type AvailableNumber = {
  phoneNumber: string;
  friendlyName: string;
  locality: string;
  region: string;
  voice: boolean;
  sms: boolean;
};

/** US or Canada local numbers Twilio can sell. Searching does not charge the account. */
export async function searchAvailableNumbers(
  creds: Pick<TwilioCreds, "accountSid" | "apiKeySid" | "apiKeySecret">,
  input: { country: "US" | "CA"; areaCode?: string; contains?: string },
): Promise<AvailableNumber[]> {
  const client = twilioClient(creds);
  const areaDigits = (input.areaCode ?? "").replace(/\D/g, "");
  const containsDigits = (input.contains ?? "").replace(/\D/g, "");
  const rows = await client.availablePhoneNumbers(input.country).local.list({
    voiceEnabled: true,
    excludeAllAddressRequired: true,
    limit: 12,
    ...(areaDigits.length === 3 ? { areaCode: Number(areaDigits) } : {}),
    ...(containsDigits.length >= 2 ? { contains: containsDigits } : {}),
  });
  return rows.map((row) => ({
    phoneNumber: row.phoneNumber,
    friendlyName: row.friendlyName || row.phoneNumber,
    locality: row.locality || "",
    region: row.region || "",
    voice: Boolean(row.capabilities?.voice),
    sms: Boolean(row.capabilities?.sms),
  }));
}

/** Buys the number on the Twilio account. Twilio bills that account. This app does not. */
export async function buyIncomingNumber(
  creds: Pick<TwilioCreds, "accountSid" | "apiKeySid" | "apiKeySecret">,
  input: { phoneNumber: string; friendlyName: string; twimlAppSid?: string },
) {
  const client = twilioClient(creds);
  const created = await client.incomingPhoneNumbers.create({
    phoneNumber: input.phoneNumber,
    friendlyName: input.friendlyName.slice(0, 64),
    ...(input.twimlAppSid ? { voiceApplicationSid: input.twimlAppSid } : {}),
  });
  return created.phoneNumber;
}

export function explainPurchaseError(err: unknown): string {
  const code = (err as { code?: number })?.code;
  const message = err instanceof Error ? err.message : "Could not buy that number";
  if (code === 21422) return "That number was just taken. Search again.";
  if (/insufficient|balance|fund|recharge|not active/i.test(message)) {
    return "Twilio declined the purchase. Add credit or turn on auto recharge in the Twilio console. This app does not take payment.";
  }
  return message;
}

/** Point every voice number at the SoftPhone TwiML app. There is no account-wide outbound number. */
export async function routeVoiceNumbers(
  creds: Pick<TwilioCreds, "accountSid" | "apiKeySid" | "apiKeySecret">,
  numbers: TwilioPhoneNumber[],
  twimlAppSid: string,
): Promise<string> {
  for (const number of numbers) {
    if (!number.capabilities.voice || number.voiceApplicationSid === twimlAppSid) continue;
    try {
      await routeNumberToApp(creds, number.sid, twimlAppSid);
      number.voiceApplicationSid = twimlAppSid;
    } catch (err) {
      return err instanceof Error ? err.message : "Could not point a number at SiftPhone.";
    }
  }
  return "";
}

/** Point a Twilio number at the SoftPhone TwiML app so inbound hits /twiml/voice. */
export async function routeNumberToApp(
  creds: Pick<TwilioCreds, "accountSid" | "apiKeySid" | "apiKeySecret">,
  numberSid: string,
  twimlAppSid: string,
) {
  const client = twilioClient(creds);
  await client.incomingPhoneNumbers(numberSid).update({
    voiceApplicationSid: twimlAppSid,
  });
}

export function assertTwilioKeys(
  creds: Pick<TwilioCreds, "accountSid" | "apiKeySid" | "apiKeySecret">,
) {
  if (!creds.accountSid.startsWith("AC")) {
    throw new Error("Twilio Account SID should start with AC");
  }
  if (!creds.apiKeySid.startsWith("SK")) {
    throw new Error("Twilio API Key SID should start with SK");
  }
  if (!creds.apiKeySecret) {
    throw new Error("Twilio API Key Secret is required");
  }
}

/** Twilio rejects localhost / private URLs for VoiceUrl. Needs public https. */
export function isPublicVoiceBaseUrl(url: string): boolean {
  try {
    const u = new URL(url);
    if (u.protocol !== "https:") return false;
    const host = u.hostname.toLowerCase();
    if (
      host === "localhost" ||
      host === "127.0.0.1" ||
      host === "0.0.0.0" ||
      host.endsWith(".local") ||
      host.startsWith("192.168.") ||
      host.startsWith("10.")
    ) {
      return false;
    }
    return true;
  } catch {
    return false;
  }
}

export async function listVoiceNumbers(
  creds: Pick<TwilioCreds, "accountSid" | "apiKeySid" | "apiKeySecret">,
): Promise<TwilioPhoneNumber[]> {
  const client = twilioClient(creds);
  const numbers = await client.incomingPhoneNumbers.list({ limit: 100 });
  return numbers.map((n) => ({
    sid: n.sid,
    phoneNumber: n.phoneNumber,
    friendlyName: n.friendlyName || n.phoneNumber,
    capabilities: {
      voice: Boolean(n.capabilities?.voice),
      sms: Boolean(n.capabilities?.sms),
      mms: Boolean(n.capabilities?.mms),
    },
    voiceUrl: n.voiceUrl || null,
    voiceApplicationSid: n.voiceApplicationSid || null,
  }));
}

export type TwimlAppResult = {
  sid: string;
  voiceUrl: string | null;
  created: boolean;
  /** False when public URL was localhost / missing — app exists but webhook not set yet. */
  voiceUrlConfigured: boolean;
};

/**
 * Find or create SoftPhone TwiML App.
 * Only sets VoiceUrl when publicBaseUrl is a Twilio-accepted public https URL.
 */
export async function ensureTwimlApp(
  creds: Pick<TwilioCreds, "accountSid" | "apiKeySid" | "apiKeySecret">,
  publicBaseUrl: string,
): Promise<TwimlAppResult> {
  const client = twilioClient(creds);
  const apps = await client.applications.list({ limit: 50 });
  const existing =
    apps.find((a) => a.friendlyName === APP_FRIENDLY_NAME) ||
    apps.find((a) => a.friendlyName === LEGACY_APP_NAME);
  const canSetVoiceUrl = isPublicVoiceBaseUrl(publicBaseUrl);
  const voiceUrl = canSetVoiceUrl
    ? `${publicBaseUrl.replace(/\/$/, "")}/twiml/voice`
    : null;

  if (existing) {
    const patch: { friendlyName?: string; voiceUrl?: string; voiceMethod?: string } = {};
    if (existing.friendlyName !== APP_FRIENDLY_NAME) patch.friendlyName = APP_FRIENDLY_NAME;
    if (voiceUrl && existing.voiceUrl !== voiceUrl) {
      patch.voiceUrl = voiceUrl;
      patch.voiceMethod = "POST";
    }
    if (Object.keys(patch).length) {
      await client.applications(existing.sid).update(patch);
    }
    return {
      sid: existing.sid,
      voiceUrl: voiceUrl || existing.voiceUrl || null,
      created: false,
      voiceUrlConfigured: Boolean(voiceUrl || isPublicVoiceBaseUrl(existing.voiceUrl || "")),
    };
  }

  // Create without VoiceUrl when we only have localhost — Twilio rejects local URLs.
  const created = voiceUrl
    ? await client.applications.create({
        friendlyName: APP_FRIENDLY_NAME,
        voiceUrl,
        voiceMethod: "POST",
      })
    : await client.applications.create({
        friendlyName: APP_FRIENDLY_NAME,
      });

  return {
    sid: created.sid,
    voiceUrl,
    created: true,
    voiceUrlConfigured: Boolean(voiceUrl),
  };
}

export function evaluateVoiceChecks(input: {
  tokenOk: boolean;
  numbers: TwilioPhoneNumber[];
  selectedCallerId: string;
  twimlAppSid: string;
  voiceUrlConfigured: boolean;
}): TwilioVoiceChecks {
  const voiceCapable = input.numbers.filter((n) => n.capabilities.voice);
  const selected = voiceCapable.find((n) => n.phoneNumber === input.selectedCallerId);

  const checks: TwilioVoiceChecks = {
    credentialsToken: input.tokenOk ? "pass" : "fail",
    outboundNumber: "waiting",
    incomingRouting: "waiting",
    messages: {},
  };

  if (!input.tokenOk) {
    checks.messages.credentialsToken = "Could not mint a Voice access token with these keys.";
  }

  if (!voiceCapable.length) {
    checks.outboundNumber = "fail";
    checks.messages.outboundNumber =
      "No voice-capable numbers on this account. Buy a number in Twilio Console → Phone Numbers.";
  } else {
    checks.outboundNumber = "pass";
    checks.messages.outboundNumber = selected
      ? `${voiceCapable.length} voice number(s). This person calls from ${selected.phoneNumber}.`
      : `${voiceCapable.length} voice number(s). Each person calls from the number on their profile.`;
  }

  if (!input.twimlAppSid) {
    checks.incomingRouting = "fail";
    checks.messages.incomingRouting = "TwiML App missing.";
  } else if (!input.voiceUrlConfigured) {
    checks.incomingRouting = "pending";
    checks.messages.incomingRouting =
      "Keys OK. Inbound rings from this phone's Fly address. Until that is set, a temporary public URL on this page is enough. Twilio rejects localhost.";
  } else if (
    voiceCapable.length > 0 &&
    voiceCapable.every((n) => n.voiceApplicationSid === input.twimlAppSid)
  ) {
    checks.incomingRouting = "pass";
    checks.messages.incomingRouting =
      "Calls to these numbers ring SiftPhone while this page is open.";
  } else if (voiceCapable.length) {
    checks.incomingRouting = "pending";
    checks.messages.incomingRouting =
      "Outbound works. Validate again after the Fly address is set so these numbers ring SiftPhone.";
  } else {
    checks.incomingRouting = "waiting";
    checks.messages.incomingRouting = "Buy a voice number to review routing.";
  }

  return checks;
}
