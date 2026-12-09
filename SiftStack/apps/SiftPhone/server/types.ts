export type TwilioCreds = {
  accountSid: string;
  apiKeySid: string;
  apiKeySecret: string;
  twimlAppSid: string;
  callerId: string;
};

export type TwilioPhoneNumber = {
  sid: string;
  phoneNumber: string;
  friendlyName: string;
  capabilities: {
    voice: boolean;
    sms: boolean;
    mms: boolean;
  };
  voiceUrl: string | null;
  voiceApplicationSid: string | null;
};

export type TwilioVoiceChecks = {
  credentialsToken: "pass" | "fail" | "pending";
  outboundNumber: "pass" | "fail" | "pending" | "waiting";
  incomingRouting: "pass" | "fail" | "pending" | "waiting";
  messages: {
    credentialsToken?: string;
    outboundNumber?: string;
    incomingRouting?: string;
  };
};

export type TwilioSmsInspection = {
  smsCapableNumbers: string[];
  brandCount: number;
  brandStatuses: string[];
  campaigns: Array<{
    messagingServiceSid: string;
    messagingServiceName: string;
    campaignSid: string | null;
    campaignStatus: string | null;
    description: string | null;
    phoneNumbers: string[];
  }>;
  a2pReady: boolean;
  selectedSmsNumber: string | null;
  selectedOnCampaign: boolean;
  summary: string;
};

export type SessionCreds = {
  datasiftApiKey: string;
  twilio: TwilioCreds | null;
  demoMode: boolean;
};

export type SessionRecord = {
  id: string;
  createdAt: number;
  creds: SessionCreds;
  siftUser?: {
    uuid?: string;
    email?: string;
    first_name?: string;
    last_name?: string;
    full_name?: string;
  };
  siftConnected: boolean;
  /** Supabase user id that owns creds.datasiftApiKey. Empty when Supabase is off. */
  datasiftUserId: string;
  twilioConnected: boolean;
  twilioNumbers: TwilioPhoneNumber[];
  twilioChecks: TwilioVoiceChecks;
  smsInspection: TwilioSmsInspection | null;
  publicBaseUrl: string;
  /** True when SoftPhone TwiML App has a public https VoiceUrl (not localhost). */
  voiceUrlConfigured: boolean;
};

export type DispositionIcon = "flag" | "phone" | "phone-missed" | "ban";

export type DispositionMapping = {
  id: string;
  name: string;
  icon: DispositionIcon;
  phoneStatus: string | null;
  propertyStatus: string | null;
  requirePropertyNote: boolean;
  addOwnerNote: boolean;
  propertyTags: string[];
  phoneTags: string[];
  notePrefix?: string;
};
