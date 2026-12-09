export type View = "connections" | "records" | "focus" | "settings";

/** Tabs inside the Settings page. */
export type SettingsTab =
  | "connections"
  | "profile"
  | "numbers"
  | "users"
  | "focus"
  | "dispositions"
  | "messaging"
  | "chrome";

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

export type SessionInfo = {
  sessionId: string;
  demoMode: boolean;
  siftConnected: boolean;
  twilioConnected: boolean;
  connectedCount: number;
  readyForRecords: boolean;
  siftUser: {
    uuid?: string;
    email?: string;
    first_name?: string;
    last_name?: string;
    full_name?: string;
  } | null;
  twilio: {
    accountSid: string;
    apiKeySid: string;
    twimlAppSid: string;
    callerId: string;
    hasSecret: boolean;
  } | null;
  twilioNumbers: TwilioPhoneNumber[];
  twilioChecks: TwilioVoiceChecks;
  smsInspection: TwilioSmsInspection | null;
  publicBaseUrl: string;
  voiceUrlConfigured: boolean;
  datasiftConfigured: boolean;
};

export type SiftPhone = {
  number: string;
  type?: string;
  status?: string;
  is_connected?: boolean | null;
  tags?: string[];
};

export type SiftAddress = {
  street?: string | null;
  city?: string | null;
  state?: string | null;
  postal_code?: string | null;
  county?: string | null;
  country?: string | null;
};

export type SiftOwner = {
  uuid?: string;
  full_name?: string;
  name?: string;
  first_name?: string;
  last_name?: string;
  company?: string;
  primary_phone?: string | null;
  phones?: SiftPhone[];
  address?: SiftAddress | string | null;
};

export type SiftProperty = {
  uuid: string;
  full_address?: string;
  address?: SiftAddress | string | null;
  status?: string | { title?: string } | null;
  owner?: SiftOwner | null;
  [key: string]: unknown;
};

export type FilterPreset = {
  uuid: string;
  title?: string;
  name?: string;
  folderUuid?: string | null;
  folderTitle?: string | null;
  /** Optional record count when Sift/demo provides it */
  count?: number | null;
};

/**
 * Phone status values SoftPhone can write.
 * Base verification: CORRECT | WRONG | DEAD | UNKNOWN.
 * DNC variants (from owner/property phone payloads): DNC_correct | DNC_wrong | DNC_unknown.
 */
export type PhoneResult =
  | "CORRECT"
  | "WRONG"
  | "DEAD"
  | "UNKNOWN"
  | "DNC_correct"
  | "DNC_wrong"
  | "DNC_unknown"
  | null;

export type DispositionIcon = "flag" | "phone" | "phone-missed" | "ban" | "skip";

/** A named SoftPhone outcome → what to write back to DataSift. */
export type DispositionMapping = {
  id: string;
  name: string;
  icon: DispositionIcon;
  /** Called-phone result. null = keep / don't change verification. */
  phoneStatus: PhoneResult;
  /** Exact Sift property status title, or null = don't change. */
  propertyStatus: string | null;
  /** Require a property message-board note when applying. */
  requirePropertyNote: boolean;
  /** Also post the note to the owner message board. */
  addOwnerNote: boolean;
  /** Property tags to add when applying (customizable in Sift). */
  propertyTags: string[];
  /** Phone tags to add on the dialed number (e.g. DNC). */
  phoneTags: string[];
  /** Optional canned note prefix when applying. */
  notePrefix?: string;
};

export type CallState =
  | "idle"
  | "incoming"
  | "connecting"
  | "ringing"
  | "open"
  | "closed"
  | "error";
