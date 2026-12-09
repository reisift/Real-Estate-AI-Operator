import { createClient } from "@supabase/supabase-js";

export const LINE_PURPOSES = ["cold_call", "sms", "direct_mail", "other"] as const;
export type LinePurpose = (typeof LINE_PURPOSES)[number];

export const PURPOSE_LABELS: Record<LinePurpose, string> = {
  cold_call: "Cold calling",
  sms: "SMS",
  direct_mail: "Direct mail",
  other: "Other",
};

export function supabasePublicConfig() {
  const url = process.env.SUPABASE_URL?.trim() || "";
  const anonKey = process.env.SUPABASE_ANON_KEY?.trim() || "";
  return {
    configured: Boolean(url && anonKey),
    url,
    anonKey,
  };
}

function admin() {
  const url = process.env.SUPABASE_URL?.trim() || "";
  const key = process.env.SUPABASE_SERVICE_ROLE_KEY?.trim() || "";
  if (!url || !key) return null;
  return createClient(url, key, {
    auth: { persistSession: false, autoRefreshToken: false },
  });
}

const USER_ROLES = ["admin", "cold_caller", "lead_manager"] as const;

function anonClient(token: string) {
  const url = process.env.SUPABASE_URL?.trim() || "";
  const anonKey = process.env.SUPABASE_ANON_KEY?.trim() || "";
  return createClient(url, anonKey, {
    auth: { persistSession: false, autoRefreshToken: false },
    global: { headers: { Authorization: `Bearer ${token}` } },
  });
}

function bearer(authorization: string | undefined): string {
  return authorization?.startsWith("Bearer ") ? authorization.slice(7).trim() : "";
}

type Denied = { ok: false; status: number; error: string };
type SignedIn = { ok: true; userId: string; role: string; allowed: string[] };
type Gate = { ok: true } | Denied;

async function signedInProfile(authorization: string | undefined): Promise<SignedIn | Denied> {
  const publicConfig = supabasePublicConfig();
  if (!publicConfig.configured) return { ok: true, userId: "", role: "admin", allowed: [...LINE_PURPOSES] };
  const token = bearer(authorization);
  if (!token) return { ok: false, status: 401, error: "Sign in first." };
  const userClient = anonClient(token);
  const { data, error } = await userClient.auth.getUser(token);
  if (error || !data.user) return { ok: false, status: 401, error: "Sign in first." };
  const { data: profile, error: profileError } = await userClient
    .from("profiles")
    .select("role, allowed_purposes")
    .eq("id", data.user.id)
    .maybeSingle();
  if (profileError || !profile) return { ok: false, status: 403, error: "No profile for this account." };
  const allowed = Array.isArray(profile.allowed_purposes)
    ? profile.allowed_purposes.map((item) => String(item))
    : ["cold_call"];
  return { ok: true, userId: data.user.id, role: String(profile.role ?? ""), allowed };
}

/** Local (no Supabase) is a single admin. Hosted mode requires a signed-in admin. */
export async function assertTeamAdmin(authorization: string | undefined): Promise<Gate> {
  const profile = await signedInProfile(authorization);
  if (!profile.ok) return profile;
  if (!supabasePublicConfig().configured) return { ok: true };
  if (profile.role !== "admin") return { ok: false, status: 403, error: "Only an admin can do that." };
  return { ok: true };
}

/** A person can dial or text from a number only when its batch is on their profile. */
export async function assertNumberAllowed(
  authorization: string | undefined,
  phoneNumber: string,
): Promise<Gate> {
  const profile = await signedInProfile(authorization);
  if (!profile.ok) return profile;
  if (!supabasePublicConfig().configured || profile.role === "admin") return { ok: true };
  const purpose = (await purposeForNumber(phoneNumber)) || "cold_call";
  if (!profile.allowed.includes(purpose)) {
    return { ok: false, status: 403, error: "That number is not in a batch this user can use." };
  }
  return { ok: true };
}

export async function teamNeedsAdmin(): Promise<boolean> {
  const client = admin();
  if (!client || !supabasePublicConfig().configured) return false;
  const { data, error } = await client.auth.admin.listUsers({ page: 1, perPage: 1 });
  if (error) throw new Error(error.message);
  return data.users.length === 0;
}

/** The first admin is created on the computer, into this same Supabase project. Fly only signs in. */
export function firstAdminAllowedHere(): boolean {
  return !process.env.FLY_APP_NAME;
}

export async function inviteTeamMember(input: {
  email: string;
  password: string;
  displayName: string;
  role: string;
  allowedPurposes: string[];
}) {
  const client = admin();
  if (!client) throw new Error("Set SUPABASE_SERVICE_ROLE_KEY on the server before inviting people.");
  const email = input.email.trim();
  const displayName = input.displayName.trim();
  const role = (USER_ROLES as readonly string[]).includes(input.role) ? input.role : "cold_caller";
  const allowed = input.allowedPurposes.filter((item) =>
    (LINE_PURPOSES as readonly string[]).includes(item),
  );
  if (!email || !displayName) throw new Error("Name and email are required.");
  if (!allowed.length) throw new Error("Pick at least one batch of numbers.");
  if (input.password.length < 8) throw new Error("Password needs at least 8 characters.");
  const { data, error } = await client.auth.admin.createUser({
    email,
    password: input.password,
    email_confirm: true,
    user_metadata: { display_name: displayName },
  });
  if (error) throw new Error(error.message);
  const id = data.user?.id;
  if (!id) throw new Error("Supabase did not return the invited user.");
  const { error: upsertError } = await client.from("profiles").upsert({
    id,
    email,
    display_name: displayName,
    role,
    allowed_purposes: allowed,
  });
  if (upsertError) throw new Error(upsertError.message);
}

/** First login only. No email is sent. The person chooses the password on the landing page. */
export async function createFirstAdmin(input: {
  email: string;
  password: string;
  displayName: string;
}) {
  if (!firstAdminAllowedHere()) {
    throw new Error("Create the admin on your computer. This hosted phone only signs people in.");
  }
  if (!(await teamNeedsAdmin())) throw new Error("An admin already exists. Sign in.");
  await inviteTeamMember({
    email: input.email,
    password: input.password,
    displayName: input.displayName,
    role: "admin",
    allowedPurposes: [...LINE_PURPOSES],
  });
}

type LinesResult =
  | { ok: true; lines?: Record<string, LinePurpose> }
  | { ok: false; status: number; error: string };

/** Saves this signed-in person's DataSift key. Other people cannot read the row. */
export async function saveUserDatasiftKey(
  authorization: string | undefined,
  apiKey: string,
): Promise<string> {
  if (!supabasePublicConfig().configured) return "";
  const token = bearer(authorization);
  if (!token) throw new Error("Sign in first.");
  const userClient = anonClient(token);
  const { data, error: userError } = await userClient.auth.getUser(token);
  if (userError || !data.user) throw new Error("Sign in first.");
  const { error } = await userClient.from("user_datasift_keys").upsert({
    user_id: data.user.id,
    api_key: apiKey,
    updated_at: new Date().toISOString(),
  });
  if (error) throw new Error(error.message);
  return data.user.id;
}

export async function datasiftCallerId(authorization: string | undefined): Promise<string> {
  if (!supabasePublicConfig().configured) return "";
  const token = bearer(authorization);
  if (!token) return "";
  const { data, error } = await anonClient(token).auth.getUser(token);
  if (error || !data.user) return "";
  return data.user.id;
}

/** Lines this person may see. No `lines` field when Supabase is off. */
export async function visibleLines(
  authorization: string | undefined,
  phoneNumbers: string[],
): Promise<LinesResult> {
  const profile = await signedInProfile(authorization);
  if (!profile.ok) return profile;
  if (!supabasePublicConfig().configured) return { ok: true };
  const token = bearer(authorization);
  if (!token) return { ok: false, status: 401, error: "Sign in first." };
  const { data, error } = await anonClient(token).from("twilio_lines").select("phone_number, purpose");
  if (error) return { ok: false, status: 400, error: error.message };
  const known = new Map<string, string>();
  for (const row of data ?? []) known.set(String(row.phone_number), String(row.purpose));
  const lines: Record<string, LinePurpose> = {};
  for (const phone of phoneNumbers) {
    const raw = known.get(phone) ?? "cold_call";
    const purpose = (LINE_PURPOSES as readonly string[]).includes(raw) ? (raw as LinePurpose) : "cold_call";
    if (profile.role === "admin" || profile.allowed.includes(purpose)) lines[phone] = purpose;
  }
  return { ok: true, lines };
}

/** What the called Twilio number is for. Empty when Supabase is not configured. */
export async function purposeForNumber(phoneNumber: string): Promise<string> {
  const client = admin();
  if (!client || !phoneNumber) return "";
  const { data, error } = await client
    .from("twilio_lines")
    .select("purpose")
    .eq("phone_number", phoneNumber)
    .maybeSingle();
  if (error || !data) return "";
  const purpose = String(data.purpose ?? "");
  return (LINE_PURPOSES as readonly string[]).includes(purpose) ? purpose : "";
}
