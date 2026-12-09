import { labelList } from "./phone";
import type { SiftPhone } from "../types";

export type CallAttemptRule =
  | "all_eligible"
  | "first_correct"
  | "manual";

/** Canonical phone-status values you can hide in Focus mode. */
export const FOCUS_HIDE_STATUS_OPTIONS = [
  { value: "WRONG", label: "Wrong" },
  { value: "DEAD", label: "Dead" },
  { value: "CORRECT", label: "Correct" },
  { value: "UNKNOWN", label: "Unknown / no answer" },
  { value: "DNC_correct", label: "DNC · Correct" },
  { value: "DNC_wrong", label: "DNC · Wrong" },
  { value: "DNC_unknown", label: "DNC · Unknown" },
] as const;

export type FocusHideStatus =
  (typeof FOCUS_HIDE_STATUS_OPTIONS)[number]["value"];

export type CallAttemptSettings = {
  /** When true, SoftPhone may auto-increment without prompting. */
  enabled: boolean;
  rule: CallAttemptRule;
  /**
   * Phone statuses hidden in Focus mode.
   * Attempt completion uses only the numbers still shown.
   */
  hideStatuses: FocusHideStatus[];
  /** Offer / include property status after dialing through. */
  afterDialStatusEnabled: boolean;
  afterDialStatus: string | null;
  /** When true, apply status without asking (still skipped if unchanged). */
  afterDialStatusAuto: boolean;
  /** Offer / include property tag after dialing through. */
  afterDialTagEnabled: boolean;
  afterDialTag: string | null;
  /** When true, add the tag without asking. */
  afterDialTagAuto: boolean;
  /**
   * Rotate outbound caller ID while working Focus.
   * Whichever threshold hits first triggers a rotate, then both counters reset.
   */
  callerRotateEnabled: boolean;
  callerRotateEveryProperties: number;
  callerRotateEveryDials: number;
  /** E.164 numbers to cycle through. Empty = all voice-capable Twilio numbers. */
  callerRotatePool: string[];
};

const KEY = "softphone.callAttemptSettings";

export const DEFAULT_HIDE_STATUSES: FocusHideStatus[] = [
  "WRONG",
  "DEAD",
  "DNC_correct",
  "DNC_wrong",
  "DNC_unknown",
];

export const DEFAULT_CALL_ATTEMPT_SETTINGS: CallAttemptSettings = {
  enabled: false,
  rule: "all_eligible",
  hideStatuses: [...DEFAULT_HIDE_STATUSES],
  afterDialStatusEnabled: false,
  afterDialStatus: null,
  afterDialStatusAuto: false,
  afterDialTagEnabled: false,
  afterDialTag: null,
  afterDialTagAuto: false,
  callerRotateEnabled: true,
  callerRotateEveryProperties: 5,
  callerRotateEveryDials: 25,
  callerRotatePool: [],
};

function normalizeStatus(raw: string | null | undefined): string {
  return String(raw ?? "")
    .trim()
    .replace(/\s+/g, "_");
}

function statusKey(raw: string | null | undefined): string {
  return normalizeStatus(raw).toUpperCase();
}

/** Compare hide-list values case-insensitively (DNC_correct vs DNC_CORRECT). */
function hideSet(hideStatuses: string[]): Set<string> {
  return new Set(hideStatuses.map((s) => statusKey(s)));
}

export function loadCallAttemptSettings(): CallAttemptSettings {
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) {
      return {
        ...DEFAULT_CALL_ATTEMPT_SETTINGS,
        hideStatuses: [...DEFAULT_HIDE_STATUSES],
      };
    }
    const parsed = JSON.parse(raw) as Partial<CallAttemptSettings>;
    const hideStatuses = Array.isArray(parsed.hideStatuses)
      ? (parsed.hideStatuses
          .map((s) => String(s))
          .filter((s): s is FocusHideStatus =>
            FOCUS_HIDE_STATUS_OPTIONS.some((o) => o.value === s),
          ) as FocusHideStatus[])
      : [...DEFAULT_HIDE_STATUSES];
    const afterDialStatus =
      typeof parsed.afterDialStatus === "string" &&
      parsed.afterDialStatus.trim()
        ? parsed.afterDialStatus.trim()
        : null;
    const afterDialTag =
      typeof parsed.afterDialTag === "string" && parsed.afterDialTag.trim()
        ? parsed.afterDialTag.trim()
        : null;
    return {
      enabled: Boolean(parsed.enabled),
      rule:
        parsed.rule === "first_correct" ||
        parsed.rule === "manual" ||
        parsed.rule === "all_eligible"
          ? parsed.rule
          : "all_eligible",
      hideStatuses,
      afterDialStatusEnabled: Boolean(parsed.afterDialStatusEnabled),
      afterDialStatus,
      afterDialStatusAuto: Boolean(parsed.afterDialStatusAuto),
      afterDialTagEnabled: Boolean(parsed.afterDialTagEnabled),
      afterDialTag,
      afterDialTagAuto: Boolean(parsed.afterDialTagAuto),
      callerRotateEnabled:
        typeof parsed.callerRotateEnabled === "boolean"
          ? parsed.callerRotateEnabled
          : true,
      callerRotateEveryProperties: Math.max(
        1,
        Number(parsed.callerRotateEveryProperties) || 5,
      ),
      callerRotateEveryDials: Math.max(
        1,
        Number(parsed.callerRotateEveryDials) || 25,
      ),
      callerRotatePool: Array.isArray(parsed.callerRotatePool)
        ? parsed.callerRotatePool.map((n) => String(n).trim()).filter(Boolean)
        : [],
    };
  } catch {
    return {
      ...DEFAULT_CALL_ATTEMPT_SETTINGS,
      hideStatuses: [...DEFAULT_HIDE_STATUSES],
    };
  }
}

export function saveCallAttemptSettings(settings: CallAttemptSettings) {
  localStorage.setItem(KEY, JSON.stringify(settings));
}

/**
 * Phones Focus mode should show — and that count toward
 * “all numbers dialed” for call-attempt completion.
 */
export function visibleFocusPhones(
  phones: SiftPhone[],
  hideStatuses: string[],
): SiftPhone[] {
  const hidden = hideSet(hideStatuses);
  const hideAnyDnc = [...hidden].some((s) => s.startsWith("DNC_"));
  return phones.filter((ph) => {
    const status = statusKey(ph.status);
    if (hidden.has(status)) return false;
    if (hideAnyDnc) {
      const tags = labelList(ph.tags).map((t) => t.toUpperCase());
      if (tags.some((t) => t === "DNC" || t.includes("DNC"))) return false;
    }
    const tags = labelList(ph.tags).map((t) => t.toUpperCase());
    if (tags.some((t) => t === "DROP")) return false;
    return true;
  });
}

/** @deprecated Prefer visibleFocusPhones with settings.hideStatuses */
export function isEligiblePhone(ph: SiftPhone): boolean {
  return visibleFocusPhones([ph], DEFAULT_HIDE_STATUSES).length === 1;
}

export function phoneDigits(value: string): string {
  return value.replace(/\D/g, "");
}
