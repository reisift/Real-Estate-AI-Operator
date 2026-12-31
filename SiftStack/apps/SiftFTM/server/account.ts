/**What this DataSift key can pair on Settings. Reads only. */

const BASE = "https://apiv2.reisift.io";

export type StatusOption = { name: string; group: string };
export type PresetOption = { uuid: string; title: string; user: string; userName: string; role: string };
export type UserOption = { uuid: string; name: string; role: string; active: boolean | null; source: "key" | "preset" };
export type TagOption = { uuid: string; title: string };

export type AccountOptions = {
  connected: boolean;
  reason: string;
  statuses: StatusOption[];
  presets: PresetOption[];
  users: UserOption[];
  tags: TagOption[];
  phoneTags: TagOption[];
};

type Page = { results?: unknown[]; next?: string | null };

function apiKey(): string {
  return process.env.DATASIFT_API_KEY?.trim() || "";
}

function personName(row: { first_name?: unknown; last_name?: unknown }): string {
  const name = [row.first_name, row.last_name]
    .map((part) => String(part ?? "").trim())
    .filter(Boolean)
    .join(" ");
  return name || "Unnamed";
}

let nextRead = 0;
let pausedUntil = 0;
async function getJson(url: string, key: string): Promise<unknown> {
  const now = Date.now();
  const start = Math.max(nextRead, now);
  if (pausedUntil > now || start - now > 5000) throw new Error("DataSift reads paused. Retry later.");
  nextRead = start + 800;
  if (start > now) await new Promise(resolve => setTimeout(resolve, start - now));
  if (pausedUntil > Date.now()) throw new Error("DataSift reads paused. Retry later.");
  const res = await fetch(url, {
    headers: { Authorization: `Api-Key ${key}`, Accept: "application/json" },
  });
  if (!res.ok) {
    if (res.status === 429) {
      const delay = Math.max(1, Number(res.headers.get("Retry-After")) || 60);
      pausedUntil = Date.now() + delay * 1000;
      throw new Error("DataSift rate limit. Retry in " + delay + " seconds.");
    }
    const path = new URL(url).pathname;
    throw new Error(`DataSift answered ${res.status} on ${path}`);
  }
  return res.json();
}

async function pages(start: string, key: string): Promise<unknown[]> {
  const rows: unknown[] = [];
  let url: string | null = start;
  for (let i = 0; i < 20 && url; i += 1) {
    const body = (await getJson(url, key)) as Page;
    if (Array.isArray(body.results)) rows.push(...body.results);
    const next = typeof body.next === "string" ? body.next : "";
    const following: URL | null = next ? new URL(next, BASE) : null;
    if (following && (following.origin !== BASE || following.pathname !== new URL(start).pathname)) {
      throw new Error("Invalid DataSift page. Reload the account.");
    }
    url = following?.href ?? null;
  }
  if (url) throw new Error("DataSift returned more than 20 pages. Settings did not load a partial list.");
  return rows;
}

function asRecord(row: unknown): Record<string, unknown> {
  return row && typeof row === "object" ? (row as Record<string, unknown>) : {};
}

function tagsOf(rows: unknown[]): TagOption[] {
  const out: TagOption[] = [];
  const seen = new Set<string>();
  for (const row of rows) {
    const item = asRecord(row);
    const uuid = String(item.uuid ?? "").trim();
    const title = String(item.title ?? "").trim();
    if (!uuid || !title || seen.has(uuid)) continue;
    seen.add(uuid);
    out.push({ uuid, title });
  }
  out.sort((a, b) => a.title.localeCompare(b.title));
  return out;
}

export async function loadAccount(): Promise<AccountOptions> {
  const empty: AccountOptions = {
    connected: false,
    reason: "",
    statuses: [],
    presets: [],
    users: [],
    tags: [],
    phoneTags: [],
  };
  const key = apiKey();
  if (!key) {
    return { ...empty, reason: "DATASIFT_API_KEY is not set on this app." };
  }
  const [statusRows, presetRows, tagRows, phoneRows, me] = await Promise.all([
    pages(`${BASE}/api/internal/global-status/`, key),
    pages(`${BASE}/api/internal/task-preset/?limit=100`, key),
    pages(`${BASE}/api/internal/tag/?limit=100`, key),
    pages(`${BASE}/api/internal/phone/tag/?limit=100`, key),
    getJson(`${BASE}/api/internal/user/`, key),
  ]);

  const statuses: StatusOption[] = [];
  const seenStatus = new Set<string>();
  for (const row of statusRows) {
    const item = asRecord(row);
    const group = String(item.title ?? "").trim();
    const names = Array.isArray(item.statuses) ? item.statuses : [];
    for (const raw of names) {
      const name = String(raw ?? "").trim();
      const keyName = `${group}\0${name}`.toLowerCase();
      if (!name || seenStatus.has(keyName)) continue;
      seenStatus.add(keyName);
      statuses.push({ name, group });
    }
  }

  const users: UserOption[] = [];
  const seenUsers = new Set<string>();
  const owner = asRecord(me);
  const ownerId = String(owner.uuid ?? "").trim();
  if (ownerId) {
    seenUsers.add(ownerId);
    users.push({
      uuid: ownerId,
      name: personName(owner),
      role: String(owner.role ?? ""),
      active: typeof owner.is_active === "boolean" ? owner.is_active : null,
      source: "key",
    });
  }

  const presets: PresetOption[] = [];
  for (const row of presetRows) {
    const item = asRecord(row);
    const uuid = String(item.uuid ?? "").trim();
    const title = String(item.title ?? "").trim();
    if (!uuid || !title) continue;
    const assigned = asRecord(item.assigned_to_user);
    const user = String(assigned.uuid ?? "").trim();
    const userName = user ? personName(assigned) : "";
    if (user && !seenUsers.has(user)) {
      seenUsers.add(user);
      users.push({ uuid: user, name: userName, role: "", active: null, source: "preset" });
    }
    presets.push({
      uuid,
      title,
      user,
      userName,
      role: String(item.assigned_to_role ?? ""),
    });
  }
  presets.sort((a, b) => a.title.localeCompare(b.title));
  users.sort((a, b) => a.name.localeCompare(b.name));

  return {
    connected: true,
    reason: "",
    statuses,
    presets,
    users,
    tags: tagsOf(tagRows),
    phoneTags: tagsOf(phoneRows),
  };
}
