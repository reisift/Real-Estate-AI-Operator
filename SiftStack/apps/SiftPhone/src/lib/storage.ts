import type { DispositionMapping } from "../types";

const PINNED = "softphone.pinnedPresets";
const MAPS = "softphone.dispositionMaps";
const CREDS_META = "softphone.credsMeta";
const MAPS_VERSION = "softphone.dispositionMaps.v";

/**
 * Default SoftPhone outcomes.
 * Phone-only: Correct / Wrong / Dead / No Answer (no property status write).
 * DNC_*: phone status values from DataSift owner/property phone payloads.
 * No disposition: advance without writing anything to Sift.
 *
 * System-default Sift property statuses are snake_case (`not_interested`).
 * @see reference/datasift-api.md §5a
 */
export const DEFAULT_DISPOSITIONS: DispositionMapping[] = [
  {
    id: "new-lead",
    name: "New Lead",
    icon: "flag",
    phoneStatus: "CORRECT",
    propertyStatus: "new_lead",
    requirePropertyNote: false,
    addOwnerNote: false,
    propertyTags: [],
    phoneTags: [],
  },
  {
    id: "not-interested",
    name: "Not Interested",
    icon: "flag",
    phoneStatus: "CORRECT",
    propertyStatus: "not_interested",
    requirePropertyNote: false,
    addOwnerNote: false,
    propertyTags: [],
    phoneTags: [],
  },
  {
    id: "follow-up-later",
    name: "Follow Up Later",
    icon: "flag",
    phoneStatus: "CORRECT",
    propertyStatus: "follow_up",
    requirePropertyNote: false,
    addOwnerNote: false,
    propertyTags: [],
    phoneTags: [],
  },
  {
    id: "correct-number",
    name: "Correct Number",
    icon: "phone",
    phoneStatus: "CORRECT",
    propertyStatus: null,
    requirePropertyNote: false,
    addOwnerNote: false,
    propertyTags: [],
    phoneTags: [],
  },
  {
    id: "wrong-number",
    name: "Wrong Number",
    icon: "phone",
    phoneStatus: "WRONG",
    propertyStatus: null,
    requirePropertyNote: false,
    addOwnerNote: false,
    propertyTags: [],
    phoneTags: [],
  },
  {
    id: "dead-number",
    name: "Dead Number",
    icon: "phone",
    phoneStatus: "DEAD",
    propertyStatus: null,
    requirePropertyNote: false,
    addOwnerNote: false,
    propertyTags: [],
    phoneTags: [],
  },
  {
    id: "no-answer",
    name: "No Answer",
    icon: "phone-missed",
    phoneStatus: "UNKNOWN",
    propertyStatus: null,
    requirePropertyNote: false,
    addOwnerNote: false,
    propertyTags: [],
    phoneTags: [],
  },
  {
    id: "dnc-correct",
    name: "DNC · Correct",
    icon: "ban",
    phoneStatus: "DNC_correct",
    propertyStatus: null,
    requirePropertyNote: false,
    addOwnerNote: false,
    propertyTags: [],
    phoneTags: [],
  },
  {
    id: "dnc-wrong",
    name: "DNC · Wrong",
    icon: "ban",
    phoneStatus: "DNC_wrong",
    propertyStatus: null,
    requirePropertyNote: false,
    addOwnerNote: false,
    propertyTags: [],
    phoneTags: [],
  },
  {
    id: "dnc-unknown",
    name: "DNC · Unknown",
    icon: "ban",
    phoneStatus: "DNC_unknown",
    propertyStatus: null,
    requirePropertyNote: false,
    addOwnerNote: false,
    propertyTags: [],
    phoneTags: [],
  },
  {
    id: "no-disposition",
    name: "No disposition",
    icon: "skip",
    phoneStatus: null,
    propertyStatus: null,
    requirePropertyNote: false,
    addOwnerNote: false,
    propertyTags: [],
    phoneTags: [],
  },
];

/** v5: DNC_* phone statuses + No disposition; drop Smarter Contact tag model. */
const CURRENT_VERSION = 5;

/** Map common Title Case labels → system snake_case status titles. */
const STATUS_ALIASES: Record<string, string> = {
  "new lead": "new_lead",
  "not interested": "not_interested",
  "follow up": "follow_up",
  "follow-up": "follow_up",
  "follow up later": "follow_up",
  "under contract": "under_contract",
  "lost deal": "lost_deal",
  "close out": "close_out",
  "no contact": "No Contact New Lead",
  "no contact new lead": "No Contact New Lead",
  "warm lead": "Warm Lead",
  "hot lead": "Hot Lead",
  "cold lead": "Cold Lead",
  "dead lead": "Dead Lead",
  "ghosting lead": "Ghosting Lead",
};

export function canonicalPropertyStatus(
  value: string | null | undefined,
  knownStatuses: string[] = [],
): string | null {
  if (value == null) return null;
  const trimmed = value.trim();
  if (!trimmed) return null;

  if (knownStatuses.includes(trimmed)) return trimmed;

  const lower = trimmed.toLowerCase();
  const knownHit = knownStatuses.find((s) => s.toLowerCase() === lower);
  if (knownHit) return knownHit;

  const aliased = STATUS_ALIASES[lower];
  if (aliased) {
    if (!knownStatuses.length || knownStatuses.includes(aliased)) return aliased;
    const aliasHit = knownStatuses.find(
      (s) => s.toLowerCase() === aliased.toLowerCase(),
    );
    if (aliasHit) return aliasHit;
  }

  // Last resort: spaces → underscores (New Lead → new_lead).
  const snake = lower.replace(/\s+/g, "_");
  if (knownStatuses.includes(snake)) return snake;
  if (!knownStatuses.length && snake !== lower) return snake;

  return trimmed;
}

function migrate(raw: unknown): DispositionMapping[] {
  if (!Array.isArray(raw) || !raw.length) return DEFAULT_DISPOSITIONS;
  const first = raw[0] as Record<string, unknown>;
  if ("label" in first && !("name" in first)) {
    return DEFAULT_DISPOSITIONS;
  }
  return (raw as DispositionMapping[]).map((d) => ({
    ...d,
    propertyStatus: canonicalPropertyStatus(d.propertyStatus),
    propertyTags: d.propertyTags ?? [],
    phoneTags: d.phoneTags ?? [],
    requirePropertyNote: Boolean(d.requirePropertyNote),
    addOwnerNote: Boolean(d.addOwnerNote),
    notePrefix: d.notePrefix?.trim() ? d.notePrefix : undefined,
  }));
}

export function loadPinnedPresetIds(owner = ""): string[] {
  const key = owner ? `${PINNED}.${owner}` : PINNED;
  try {
    const raw = localStorage.getItem(key);
    if (raw) return JSON.parse(raw) as string[];
    if (!owner) return [];
    const legacy = localStorage.getItem(PINNED);
    if (!legacy) return [];
    localStorage.setItem(key, legacy);
    localStorage.removeItem(PINNED);
    return JSON.parse(legacy) as string[];
  } catch {
    return [];
  }
}

export function savePinnedPresetIds(ids: string[], owner = "") {
  const key = owner ? `${PINNED}.${owner}` : PINNED;
  localStorage.setItem(key, JSON.stringify(ids));
}

export function loadDispositions(): DispositionMapping[] {
  try {
    const ver = Number(localStorage.getItem(MAPS_VERSION) || "0");
    const raw = localStorage.getItem(MAPS);
    if (!raw) {
      saveDispositions(DEFAULT_DISPOSITIONS);
      return DEFAULT_DISPOSITIONS;
    }
    // v1–v2 used a different shape — reset those.
    // v5 resets DNC model (status values, not DNC tag) + adds No disposition.
    if (ver > 0 && ver < 5) {
      saveDispositions(DEFAULT_DISPOSITIONS);
      return DEFAULT_DISPOSITIONS;
    }
    const migrated = migrate(JSON.parse(raw));
    if (ver < CURRENT_VERSION) {
      saveDispositions(migrated);
    }
    return migrated;
  } catch {
    return DEFAULT_DISPOSITIONS;
  }
}

export function saveDispositions(maps: DispositionMapping[]) {
  localStorage.setItem(MAPS, JSON.stringify(maps));
  localStorage.setItem(MAPS_VERSION, String(CURRENT_VERSION));
}

export function dispositionWritesNothing(d: DispositionMapping): boolean {
  return (
    !d.phoneStatus &&
    !d.propertyStatus &&
    !d.propertyTags.length &&
    !d.phoneTags.length &&
    !d.requirePropertyNote &&
    !d.addOwnerNote &&
    !d.notePrefix
  );
}

export function dispositionSummary(d: DispositionMapping): string {
  if (dispositionWritesNothing(d)) {
    return "Advance · no Sift write";
  }
  const phone = phoneResultLabel(d.phoneStatus);
  if (d.phoneStatus && d.propertyStatus) {
    return `${phone} + ${d.propertyStatus}`;
  }
  if (d.phoneStatus && !d.propertyStatus) {
    return `${phone} · Phone only`;
  }
  if (d.propertyStatus) {
    return `Property → ${d.propertyStatus}`;
  }
  return "Custom mapping";
}

export function phoneResultLabel(status: string | null): string {
  if (!status) return "";
  switch (status) {
    case "CORRECT":
      return "Correct";
    case "WRONG":
      return "Wrong";
    case "DEAD":
      return "Dead";
    case "UNKNOWN":
      return "Unknown / no answer";
    case "DNC_correct":
      return "DNC · Correct";
    case "DNC_wrong":
      return "DNC · Wrong";
    case "DNC_unknown":
      return "DNC · Unknown";
    default:
      return status;
  }
}

/** Local-browser only. SoftPhone MVP remembers keys so refresh doesn't wipe setup. */
export type CredsMeta = {
  datasiftApiKey?: string;
  twilioAccountSid?: string;
  twilioApiKeySid?: string;
  twilioApiKeySecret?: string;
  publicBaseUrl?: string;
  selectedCallerId?: string;
};

export function loadCredsMeta(): CredsMeta {
  try {
    const raw = localStorage.getItem(CREDS_META);
    return raw ? (JSON.parse(raw) as CredsMeta) : {};
  } catch {
    return {};
  }
}

export function saveCredsMeta(meta: CredsMeta) {
  localStorage.setItem(CREDS_META, JSON.stringify(meta));
}

export function patchCredsMeta(patch: Partial<CredsMeta>) {
  saveCredsMeta({ ...loadCredsMeta(), ...patch });
}

/** Fill blanks from the API's on-disk copy, and push browser keys up so another port can see them. */
export async function syncCredsWithServer(
  read: () => Promise<CredsMeta>,
  write: (body: CredsMeta) => Promise<unknown>,
): Promise<CredsMeta> {
  const local = loadCredsMeta();
  let disk: CredsMeta = {};
  try {
    disk = await read();
  } catch {
    return local;
  }
  const merged: CredsMeta = { ...disk, ...stripEmpty(local) };
  const localMissing = (Object.keys(merged) as (keyof CredsMeta)[]).some(
    (key) => merged[key] && !local[key],
  );
  const diskMissing = (Object.keys(merged) as (keyof CredsMeta)[]).some(
    (key) => merged[key] && !disk[key],
  );
  if (localMissing) saveCredsMeta(merged);
  if (diskMissing) {
    try {
      await write(merged);
    } catch {
      /* server copy updates on the next successful connect */
    }
  }
  return loadCredsMeta();
}

const BLUR_PII = "softphone.blurPii";

export function loadBlurPii(): boolean {
  try {
    return localStorage.getItem(BLUR_PII) === "1";
  } catch {
    return false;
  }
}

export function saveBlurPii(on: boolean): void {
  try {
    localStorage.setItem(BLUR_PII, on ? "1" : "0");
  } catch {
    /* private mode */
  }
}

function stripEmpty(meta: CredsMeta): CredsMeta {
  const next: CredsMeta = {};
  for (const [key, value] of Object.entries(meta) as [keyof CredsMeta, string | undefined][]) {
    if (value?.trim()) next[key] = value.trim();
  }
  return next;
}
