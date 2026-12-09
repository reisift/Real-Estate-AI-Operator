export const LINE_PURPOSES = ["cold_call", "sms", "direct_mail", "other"] as const;
export type LinePurpose = (typeof LINE_PURPOSES)[number];

export const PURPOSE_LABELS: Record<LinePurpose, string> = {
  cold_call: "Cold calling",
  sms: "SMS",
  direct_mail: "Direct mail",
  other: "Other",
};

export function purposeLabel(purpose: string | null | undefined): string {
  if (purpose && purpose in PURPOSE_LABELS) {
    return PURPOSE_LABELS[purpose as LinePurpose];
  }
  return "";
}

const PROFILE_KEY = "softphone.profile";
const LINES_KEY = "softphone.lines";

export const USER_ROLES = ["admin", "cold_caller", "lead_manager"] as const;
export type UserRole = (typeof USER_ROLES)[number];

export const ROLE_LABELS: Record<UserRole, string> = {
  admin: "Admin",
  cold_caller: "Cold caller",
  lead_manager: "Lead manager",
};

export const ROLE_DEFAULT_PURPOSES: Record<UserRole, LinePurpose[]> = {
  admin: [...LINE_PURPOSES],
  cold_caller: ["cold_call"],
  lead_manager: ["cold_call", "direct_mail"],
};

export type LocalProfile = {
  displayName: string;
  email: string;
  defaultCallerId: string;
  role: UserRole;
  allowedPurposes: LinePurpose[];
};

export type TeamMember = LocalProfile & { id: string };

export function emptyProfile(): LocalProfile {
  return {
    displayName: "",
    email: "",
    defaultCallerId: "",
    role: "admin",
    allowedPurposes: [...LINE_PURPOSES],
  };
}

export function parseRole(value: string | null | undefined): UserRole {
  return (USER_ROLES as readonly string[]).includes(value ?? "")
    ? (value as UserRole)
    : "cold_caller";
}

export function parsePurposes(value: unknown): LinePurpose[] {
  if (!Array.isArray(value)) return ["cold_call"];
  const purposes = value.filter((item): item is LinePurpose =>
    (LINE_PURPOSES as readonly string[]).includes(String(item)),
  );
  return purposes.length ? purposes : ["cold_call"];
}

export function loadLocalProfile(): LocalProfile {
  try {
    const raw = localStorage.getItem(PROFILE_KEY);
    if (!raw) return emptyProfile();
    const parsed = JSON.parse(raw) as Partial<LocalProfile>;
    return {
      displayName: parsed.displayName ?? "",
      email: parsed.email ?? "",
      defaultCallerId: parsed.defaultCallerId ?? "",
      role: parsed.role ? parseRole(parsed.role) : "admin",
      allowedPurposes: parsePurposes(parsed.allowedPurposes ?? [...LINE_PURPOSES]),
    };
  } catch {
    return emptyProfile();
  }
}

export function saveLocalProfile(profile: LocalProfile) {
  localStorage.setItem(PROFILE_KEY, JSON.stringify(profile));
}

export function loadLocalLines(): Record<string, LinePurpose> {
  try {
    const raw = localStorage.getItem(LINES_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as Record<string, string>;
    const out: Record<string, LinePurpose> = {};
    for (const [number, purpose] of Object.entries(parsed)) {
      if ((LINE_PURPOSES as readonly string[]).includes(purpose)) {
        out[number] = purpose as LinePurpose;
      }
    }
    return out;
  } catch {
    return {};
  }
}

export function saveLocalLines(lines: Record<string, LinePurpose>) {
  localStorage.setItem(LINES_KEY, JSON.stringify(lines));
}
