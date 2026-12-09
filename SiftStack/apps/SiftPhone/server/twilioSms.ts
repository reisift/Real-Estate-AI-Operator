import { twilioClient } from "./twilio.js";
import type { TwilioCreds, TwilioPhoneNumber } from "./types.js";

export type SmsCampaignInfo = {
  messagingServiceSid: string;
  messagingServiceName: string;
  campaignSid: string | null;
  campaignStatus: string | null;
  description: string | null;
  phoneNumbers: string[];
};

export type SmsInspection = {
  smsCapableNumbers: string[];
  brandCount: number;
  brandStatuses: string[];
  campaigns: SmsCampaignInfo[];
  a2pReady: boolean;
  selectedSmsNumber: string | null;
  selectedOnCampaign: boolean;
  summary: string;
};

/**
 * Inspect Twilio Messaging / 10DLC (A2P) state for SoftPhone SMS readiness.
 * Best-effort — missing Messaging permissions still return a useful summary.
 */
export async function inspectSms(
  creds: Pick<TwilioCreds, "accountSid" | "apiKeySid" | "apiKeySecret">,
  numbers: TwilioPhoneNumber[],
  preferredSmsNumber: string | null,
): Promise<SmsInspection> {
  const client = twilioClient(creds);
  const smsCapableNumbers = numbers
    .filter((n) => n.capabilities.sms)
    .map((n) => n.phoneNumber);

  const brandStatuses: string[] = [];
  let brandCount = 0;
  try {
    const brands = await client.messaging.v1.brandRegistrations.list({
      limit: 20,
    });
    brandCount = brands.length;
    for (const b of brands) {
      brandStatuses.push(String(b.status ?? "unknown"));
    }
  } catch {
    /* account may lack Messaging / Brand API access */
  }

  const campaigns: SmsCampaignInfo[] = [];
  try {
    const services = await client.messaging.v1.services.list({ limit: 30 });
    for (const svc of services) {
      let usApps: Array<{
        sid?: string;
        campaignStatus?: string;
        description?: string;
      }> = [];
      try {
        usApps = await client.messaging.v1
          .services(svc.sid)
          .usAppToPerson.list({ limit: 20 });
      } catch {
        usApps = [];
      }

      let servicePhones: string[] = [];
      try {
        const linked = await client.messaging.v1
          .services(svc.sid)
          .phoneNumbers.list({ limit: 50 });
        servicePhones = linked
          .map((p) => String(p.phoneNumber ?? ""))
          .filter(Boolean);
      } catch {
        servicePhones = [];
      }

      if (!usApps.length) {
        campaigns.push({
          messagingServiceSid: svc.sid,
          messagingServiceName: svc.friendlyName || svc.sid,
          campaignSid: null,
          campaignStatus: null,
          description: "Messaging Service with no UsAppToPerson campaign listed",
          phoneNumbers: servicePhones,
        });
        continue;
      }

      for (const camp of usApps) {
        campaigns.push({
          messagingServiceSid: svc.sid,
          messagingServiceName: svc.friendlyName || svc.sid,
          campaignSid: camp.sid ?? null,
          campaignStatus: camp.campaignStatus ?? null,
          description: camp.description ?? null,
          phoneNumbers: servicePhones,
        });
      }
    }
  } catch {
    /* messaging services unavailable */
  }

  const approvedCampaign = campaigns.some((c) =>
    String(c.campaignStatus ?? "")
      .toUpperCase()
      .includes("VERIFIED") ||
      String(c.campaignStatus ?? "")
        .toUpperCase()
        .includes("APPROVED"),
  );

  const selectedSmsNumber =
    preferredSmsNumber && smsCapableNumbers.includes(preferredSmsNumber)
      ? preferredSmsNumber
      : smsCapableNumbers[0] ?? null;

  const selectedOnCampaign = Boolean(
    selectedSmsNumber &&
      campaigns.some((c) => c.phoneNumbers.includes(selectedSmsNumber)),
  );

  const a2pReady = Boolean(
    smsCapableNumbers.length &&
      (approvedCampaign || selectedOnCampaign || brandCount > 0),
  );

  let summary: string;
  if (!smsCapableNumbers.length) {
    summary = "No SMS-capable numbers on this Twilio account.";
  } else if (approvedCampaign && selectedOnCampaign) {
    summary = `SMS ready · ${selectedSmsNumber} is on an A2P campaign.`;
  } else if (approvedCampaign) {
    summary =
      "A2P campaign found — pick/link an SMS number on that Messaging Service.";
  } else if (brandCount > 0) {
    summary =
      "Brand registration found, but no approved UsAppToPerson campaign detected yet.";
  } else if (selectedSmsNumber) {
    summary = `SMS-capable number ${selectedSmsNumber} found. Could not confirm A2P campaign via API — verify in Twilio Console → Messaging → Regulatory Compliance.`;
  } else {
    summary = "SMS not ready.";
  }

  return {
    smsCapableNumbers,
    brandCount,
    brandStatuses,
    campaigns,
    a2pReady,
    selectedSmsNumber,
    selectedOnCampaign,
    summary,
  };
}

export async function sendSms(
  creds: TwilioCreds,
  input: { to: string; body: string; from?: string | null },
) {
  const client = twilioClient(creds);
  const from = (input.from || creds.callerId || "").trim();
  if (!from) {
    throw new Error("No SMS From number selected.");
  }
  const to = input.to.trim();
  const body = input.body.trim();
  if (!to || !body) {
    throw new Error("To and body are required.");
  }
  return client.messages.create({ to, from, body });
}
