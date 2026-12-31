import { createHash } from "node:crypto";
const SIFT_BASE = "https://apiv2.reisift.io";

export class SiftError extends Error {
  status: number;
  body: string;
  constructor(status: number, message: string, body = "", public retryAfter = 60) {
    super(message);
    this.status = status;
    this.body = body;
  }
}

export async function siftFetch<T = unknown>(
  apiKey: string,
  path: string,
  init: RequestInit & { methodOverride?: string } = {},
): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Api-Key ${apiKey}`);
  headers.set("Accept", "application/json");
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (init.methodOverride) {
    headers.set("x-http-method-override", init.methodOverride);
  }

  const res = await fetch(`${SIFT_BASE}${path}`, {
    ...init,
    headers,
  });

  const text = await res.text();
  if (!res.ok) {
    const snippet = text.slice(0, 400).replace(/\s+/g, " ").trim();
    throw new SiftError(
      res.status,
      `DataSift ${init.method ?? "GET"} ${path.split("?")[0]} → ${res.status}${snippet ? `: ${snippet}` : ""}`,
      text.slice(0, 600),
      Math.max(1, Number(res.headers.get("Retry-After")) || 60),
    );
  }
  if (!text) return {} as T;
  try {
    return JSON.parse(text) as T;
  } catch {
    return text as unknown as T;
  }
}

export async function validateUser(apiKey: string) {
  return siftFetch<Record<string, unknown>>(apiKey, "/api/internal/user/");
}

type RawRow = Record<string, unknown>;
type Page = { count?: number; next?: string | null; results?: RawRow[] };

export function presetPage(data: RawRow[] | Page, offset: number, limit: number) {
  const rows = Array.isArray(data) ? data.slice(offset, offset + limit) : data.results;
  const total = Array.isArray(data) ? data.length : data.count;
  const end = offset + (rows?.length ?? 0);
  const more = (total != null && total > end) || (!Array.isArray(data) && !!data.next);
  if (!rows || rows.length > limit || (!rows.length && more)) throw new Error("Invalid preset page.");
  return {
    count: total ?? end,
    more,
    results: rows.map((row) => {
      if (!row.uuid) throw new Error("Missing preset ID.");
      const folder = row.folder as RawRow | string | null;
      const id = typeof folder === "string" ? folder : folder?.uuid;
      const name = typeof folder === "object" ? folder?.title : undefined;
      const rawCount = row.count ?? row.properties_count ?? row.total;
      return {
        uuid: String(row.uuid),
        title: String(row.title ?? row.name ?? "Untitled"),
        folderUuid: id ? String(id) : null,
        folderTitle: String(name ?? row.folder_title ?? (id ? "Folder " + id : "Default")),
        count: rawCount != null && Number.isFinite(Number(rawCount)) ? Number(rawCount) : null,
      };
    }),
  };
}

const pageRequests = new Map<string, Promise<ReturnType<typeof presetPage>>>();
const nextRead = new Map<string, number>();

export async function listPresetsForSoftPhone(apiKey: string, offset = 0, limit = 25) {
  // Coalesce simultaneous drawer opens. Never share a response across keys.
  const account = createHash("sha256").update(apiKey).digest("hex");
  const key = account + ":" + offset + ":" + limit;
  const existing = pageRequests.get(key);
  if (existing) return existing;
  const pending = (async () => {
    const now = Date.now();
    for (const [id, until] of nextRead) if (until <= now) nextRead.delete(id);
    const delay = (nextRead.get(account) ?? 0) - now;
    if (delay > 800) throw new SiftError(429, "Preset requests paused. Try again in " + Math.ceil(delay / 1000) + " seconds.");
    nextRead.set(account, now + Math.max(delay, 0) + 800);
    if (delay > 0) await new Promise(resolve => setTimeout(resolve, delay));
    const query = new URLSearchParams({offset: String(offset), limit: String(limit), type: "properties", ordering: "title"});
    try {
      const data = await siftFetch<RawRow[] | Page>(apiKey, "/api/internal/filter-preset/?" + query);
      return presetPage(data, offset, limit);
    } catch (error) {
      if (error instanceof SiftError && error.status === 429) {
        nextRead.set(account, Date.now() + error.retryAfter * 1000);
        throw new SiftError(429, "Preset requests paused. Try again in " + error.retryAfter + " seconds.", "", error.retryAfter);
      }
      throw error;
    }
  })();
  pageRequests.set(key, pending);
  try { return await pending; }
  finally { pageRequests.delete(key); }
}

export async function listPhoneTags(apiKey: string) {
  return siftFetch<unknown>(apiKey, "/api/internal/phone/tag/");
}

export async function listPropertyTags(apiKey: string) {
  return siftFetch<unknown>(
    apiKey,
    "/api/internal/tag/?offset=0&limit=10000&ordering=title",
  );
}

export async function addPropertyTags(
  apiKey: string,
  uuid: string,
  tags: string[],
) {
  return siftFetch(apiKey, `/api/internal/property/${uuid}/`, {
    method: "PATCH",
    body: JSON.stringify({ tags_add: tags }),
  });
}

export async function getPreset(apiKey: string, uuid: string) {
  return siftFetch<Record<string, unknown>>(
    apiKey,
    `/api/internal/filter-preset/${uuid}/`,
  );
}

/**
 * Pull the apply-time `must` block out of a filter-preset payload.
 * Real Sift responses vary slightly; be defensive.
 *
 * CRITICAL: ReiSift nests `must_not` **inside** `must`. Some saved payloads
 * also store `must_not` as a sibling under `filters` — merge that in or
 * "no status" / exclusion filters silently disappear and you get the wrong set.
 */
export function extractPresetMust(
  preset: Record<string, unknown> | null | undefined,
): Record<string, unknown> {
  if (!preset) return {};

  let filters: unknown = preset.filters ?? preset.filter_data ?? preset.query;
  if (typeof filters === "string") {
    try {
      filters = JSON.parse(filters);
    } catch {
      return {};
    }
  }
  if (!filters || typeof filters !== "object" || Array.isArray(filters)) {
    return {};
  }

  const f = filters as Record<string, unknown>;
  let must: Record<string, unknown> | null = null;

  if (f.must && typeof f.must === "object" && !Array.isArray(f.must)) {
    must = { ...(f.must as Record<string, unknown>) };
  } else {
    const query = f.query;
    if (query && typeof query === "object" && !Array.isArray(query)) {
      const q = query as Record<string, unknown>;
      if (q.must && typeof q.must === "object" && !Array.isArray(q.must)) {
        must = { ...(q.must as Record<string, unknown>) };
        // Sibling must_not under query
        if (
          q.must_not &&
          typeof q.must_not === "object" &&
          !Array.isArray(q.must_not) &&
          must.must_not == null
        ) {
          must.must_not = q.must_not;
        }
      }
    }
  }

  if (!must) {
    // filters itself looks like a must block
    if (
      f.property_type != null ||
      f.any_lists != null ||
      f.all_lists != null ||
      f.any_tags != null ||
      f.all_tags != null ||
      f.search != null ||
      f.any_property_status != null ||
      f.must_not != null
    ) {
      must = { ...f };
      delete must.account;
      delete must.query;
    }
  }

  if (!must) return {};

  // Sibling must_not under filters → nest inside must (apply-time shape).
  if (
    f.must_not &&
    typeof f.must_not === "object" &&
    !Array.isArray(f.must_not) &&
    must.must_not == null
  ) {
    must.must_not = f.must_not;
  }

  return must;
}

/**
 * Convert a saved filter-preset `filters.must` into the apply-time
 * `query.must` shape expected by property search.
 *
 * Save shape nests show_properties under ownerPropertiesOwned;
 * apply shape wants it flat. Always include property_type=clean.
 */
export function toApplyMust(
  savedMust: Record<string, unknown> | null | undefined,
): Record<string, unknown> {
  const must: Record<string, unknown> = { ...(savedMust ?? {}) };

  // Never send account uuid inside must — it's save-only metadata.
  delete must.account;

  const owned = must.ownerPropertiesOwned;
  if (owned && typeof owned === "object" && !Array.isArray(owned)) {
    const show = (owned as Record<string, unknown>).show_properties;
    if (show != null && must.show_properties == null) {
      must.show_properties = show;
    }
    delete must.ownerPropertiesOwned;
  }

  if (must.property_type == null) {
    must.property_type = "clean";
  }

  return must;
}

export function normalizePropertyResults(data: unknown): {
  results: Record<string, unknown>[];
  total: number;
  rawKeys: string[];
} {
  const rawKeys =
    data && typeof data === "object" ? Object.keys(data as object) : [];
  let rows: unknown[] = [];
  if (Array.isArray(data)) {
    rows = data;
  } else if (data && typeof data === "object") {
    const obj = data as Record<string, unknown>;
    // Prefer `results` when present — even if empty. Sift sometimes also
    // returns a broader `data` array; grabbing the first non-empty candidate
    // previously overrode a correct empty/narrow `results` set.
    if (Array.isArray(obj.results)) {
      rows = obj.results;
    } else if (Array.isArray(obj.data)) {
      rows = obj.data;
    } else if (Array.isArray(obj.properties)) {
      rows = obj.properties;
    }
  }

  const results = rows
    .map((row) => {
      if (!row || typeof row !== "object") return null;
      const r = row as Record<string, unknown>;
      const uuid = String(r.uuid ?? r.id ?? "");
      if (!uuid) return null;
      return { ...r, uuid };
    })
    .filter(Boolean) as Record<string, unknown>[];

  const obj =
    data && typeof data === "object"
      ? (data as Record<string, unknown>)
      : ({} as Record<string, unknown>);
  const totalRaw = obj.total ?? obj.count;
  const total =
    typeof totalRaw === "number"
      ? totalRaw
      : Number.isFinite(Number(totalRaw))
        ? Number(totalRaw)
        : results.length;

  return { results, total, rawKeys };
}

/**
 * Saved filters often use any_assigned_to_role: ["me"].
 * Under Api-Key auth that token sometimes matches nothing — rewrite to the
 * authenticated user's UUID when we have it.
 */
export function resolveMeAssignee(
  must: Record<string, unknown>,
  userUuid: string | null | undefined,
): Record<string, unknown> {
  if (!userUuid) return must;
  const clone = JSON.parse(JSON.stringify(must)) as Record<string, unknown>;
  const tasks = clone.tasks;
  if (!Array.isArray(tasks)) return clone;

  clone.tasks = tasks.map((task) => {
    if (!task || typeof task !== "object" || Array.isArray(task)) return task;
    const t = { ...(task as Record<string, unknown>) };
    const roles = t.any_assigned_to_role;
    if (!Array.isArray(roles) || !roles.map(String).includes("me")) return t;

    const existing = Array.isArray(t.any_assigned_to_user)
      ? (t.any_assigned_to_user as unknown[]).map(String)
      : [];
    if (!existing.includes(userUuid)) existing.push(userUuid);
    t.any_assigned_to_user = existing;
    // Drop the role token so we don't AND an unresolved "me" with the uuid.
    delete t.any_assigned_to_role;
    return t;
  });
  return clone;
}

function mustHasMeRole(must: Record<string, unknown>): boolean {
  if (!Array.isArray(must.tasks)) return false;
  return must.tasks.some((task) => {
    if (!task || typeof task !== "object" || Array.isArray(task)) return false;
    const roles = (task as Record<string, unknown>).any_assigned_to_role;
    return Array.isArray(roles) && roles.map(String).includes("me");
  });
}

/**
 * Apply a saved preset exactly as Reisift would.
 * Never loosen filters (no status exclusions, task constraints, etc.) just to
 * get a non-empty page — that produced wrong rows + wrong counts.
 */
export async function searchPropertiesByPreset(
  apiKey: string,
  presetUuid: string,
  opts: {
    limit?: number;
    offset?: number;
    ordering?: string;
    userUuid?: string | null;
    /** Narrow results within the preset (DataSift `must.search`). */
    search?: string | null;
  } = {},
) {
  const preset = await getPreset(apiKey, presetUuid);
  const extracted = toApplyMust(extractPresetMust(preset));

  // Expand status sentinel ["all"] → every status title (UI does this on apply).
  let statusTitles: string[] = [];
  try {
    statusTitles = await listStatusTitles(apiKey, { includeInactive: true });
  } catch (err) {
    console.warn("[sift] could not load status titles for sentinel expand", err);
  }
  let rawMust = expandStatusSentinel(extracted, statusTitles);
  const searchTerm = opts.search?.trim();
  if (searchTerm) {
    rawMust = { ...rawMust, search: searchTerm };
  }
  const withMe = JSON.parse(JSON.stringify(rawMust)) as Record<string, unknown>;
  const withUuid = resolveMeAssignee(rawMust, opts.userUuid);

  // Prefer explicit client ordering, then preset-saved ordering, then Reisift default.
  const presetOrdering =
    typeof preset.ordering === "string" && preset.ordering
      ? preset.ordering
      : typeof (preset as { order_by?: unknown }).order_by === "string"
        ? String((preset as { order_by?: string }).order_by)
        : undefined;
  const ordering = opts.ordering || presetOrdering || "-list_count";

  const mustNotStatuses = (
    rawMust.must_not &&
    typeof rawMust.must_not === "object" &&
    !Array.isArray(rawMust.must_not)
      ? (rawMust.must_not as Record<string, unknown>).any_property_status
      : null
  );
  console.log(
    `[sift] preset ${presetUuid} title=${String(preset.title ?? "")} ordering=${ordering} hasMustNot=${Boolean(rawMust.must_not)} statusTitles=${statusTitles.length} mustNotStatuses=${Array.isArray(mustNotStatuses) ? mustNotStatuses.length : 0} sampleMustNot=${JSON.stringify(Array.isArray(mustNotStatuses) ? mustNotStatuses.slice(0, 8) : mustNotStatuses)}`,
  );

  // Exact saved shape first (including nested must_not).
  let data = await searchProperties(apiKey, {
    limit: opts.limit,
    offset: opts.offset,
    ordering,
    query: { must: withMe },
  });
  let foundNorm = normalizePropertyResults(data);
  let applied = "saved";

  // Api-Key auth sometimes fails to resolve role "me" — only then rewrite to uuid.
  if (
    foundNorm.results.length === 0 &&
    mustHasMeRole(rawMust) &&
    opts.userUuid &&
    JSON.stringify(withUuid) !== JSON.stringify(withMe)
  ) {
    console.log(`[sift] preset ${presetUuid} empty with "me"; retrying with user uuid`);
    data = await searchProperties(apiKey, {
      limit: opts.limit,
      offset: opts.offset,
      ordering,
      query: { must: withUuid },
    });
    foundNorm = normalizePropertyResults(data);
    applied = "saved+user-uuid";
  }

  if (foundNorm.results.length > 0) {
    const statused = foundNorm.results.filter(rowHasPropertyStatus).length;
    const first = foundNorm.results[0] ?? {};
    const firstOwner =
      first.owner && typeof first.owner === "object"
        ? String(
            (first.owner as { full_name?: string; name?: string }).full_name ??
              (first.owner as { name?: string }).name ??
              "",
          )
        : "";
    console.log(
      `[sift] preset ${presetUuid} applied=${applied} rows=${foundNorm.results.length} total=${foundNorm.total} statusedOnPage=${statused} firstOwner=${firstOwner || "?"} firstAddr=${String(first.full_address ?? "").slice(0, 80)}`,
    );
    if (
      statused > 0 &&
      Array.isArray(mustNotStatuses) &&
      mustNotStatuses.length > 0
    ) {
      console.warn(
        `[sift] preset ${presetUuid} still returned ${statused} statused rows after must_not status exclusion — check status title list`,
      );
    }
    return data;
  }

  // Smoke test: can this Api-Key see ANY properties? (diagnostics only — do not return smoke rows)
  const smoke = await searchProperties(apiKey, {
    limit: 3,
    offset: 0,
    ordering,
    query: { must: { property_type: "clean" } },
  });
  const smokeNorm = normalizePropertyResults(smoke);
  console.log(
    `[sift] smoke clean-properties → ${smokeNorm.results.length} (preset still empty)`,
  );

  const empty: Record<string, unknown> =
    data && typeof data === "object"
      ? { ...(data as Record<string, unknown>) }
      : { results: [], count: 0 };
  empty.results = [];
  empty.count = 0;
  empty.total = 0;
  empty._softphone = {
    presetTitle: preset.title ?? null,
    presetUuid,
    applied,
    apiKeyCanReadProperties: smokeNorm.results.length > 0,
    smokeCount: smokeNorm.total,
    mustNot: rawMust.must_not ?? null,
  };
  return empty;
}

export async function listStatuses(apiKey: string) {
  // Authoritative account status list (titles used in filter DSL + property.status).
  try {
    return await siftFetch<unknown>(
      apiKey,
      "/api/internal/properties/status/?offset=0&limit=999",
    );
  } catch {
    return siftFetch<unknown>(
      apiKey,
      "/api/internal/properties/global-status/",
    );
  }
}

/**
 * Status titles for filter DSL. For must_not "all" we include inactive/legacy
 * titles too — properties can still carry them, and "no status" means none.
 */
export async function listStatusTitles(
  apiKey: string,
  opts: { includeInactive?: boolean } = {},
): Promise<string[]> {
  const includeInactive = opts.includeInactive ?? true;
  const data = await listStatuses(apiKey);
  const rows = Array.isArray(data)
    ? data
    : ((data as { results?: unknown[] })?.results ?? []);
  const titles: string[] = [];
  for (const row of rows) {
    if (!row || typeof row !== "object") continue;
    const r = row as Record<string, unknown>;
    if (!includeInactive && r.is_active === false) continue;
    const title = String(r.title ?? r.name ?? "").trim();
    if (title && title.toLowerCase() !== "all") titles.push(title);
  }
  return Array.from(new Set(titles));
}

/** System defaults from datasift-api.md — used only if the status list call fails. */
const FALLBACK_STATUS_TITLES = [
  "new_lead",
  "not_interested",
  "under_contract",
  "closed",
  "lost_deal",
  "sold",
  "listed",
  "follow_up",
  "close_out",
  "lead",
  "underwrite",
  "Cold Lead",
  "Warm Lead",
  "Hot Lead",
  "No Contact New Lead",
  "Dead Lead",
  "Ghosting Lead",
  "Long Term Follow up",
];

/**
 * Reisift UI expands must_not.any_property_status: ["all"] to every status title
 * before apply. The API treats the literal "all" as a no-op — which is why Ready
 * to Call Obits was returning sold / not_interested / listed rows.
 */
export function expandStatusSentinel(
  must: Record<string, unknown>,
  statusTitles: string[],
): Record<string, unknown> {
  const titles = statusTitles.length ? statusTitles : FALLBACK_STATUS_TITLES;
  const clone = JSON.parse(JSON.stringify(must)) as Record<string, unknown>;

  const expand = (block: Record<string, unknown> | null | undefined) => {
    if (!block) return false;
    const raw = block.any_property_status;
    if (!Array.isArray(raw)) return false;
    const values = raw.map(String);
    if (!values.some((v) => v.toLowerCase() === "all")) return false;
    block.any_property_status = titles;
    return true;
  };

  const hitMust = expand(clone);
  const hitNot =
    clone.must_not &&
    typeof clone.must_not === "object" &&
    !Array.isArray(clone.must_not)
      ? expand(clone.must_not as Record<string, unknown>)
      : false;

  if (hitMust || hitNot) {
    console.log(
      `[sift] expanded status sentinel "all" → ${titles.length} titles (fallback=${!statusTitles.length})`,
    );
  }
  return clone;
}

/** True if any returned row still has a property status (sentinel expand failed). */
export function rowHasPropertyStatus(row: Record<string, unknown>): boolean {
  const status = row.status;
  if (status == null || status === "") return false;
  if (typeof status === "string") return status.trim().length > 0;
  if (typeof status === "object" && !Array.isArray(status)) {
    const title = (status as { title?: unknown }).title;
    return typeof title === "string" && title.trim().length > 0;
  }
  return true;
}

export async function searchProperties(
  apiKey: string,
  body: {
    limit?: number;
    offset?: number;
    ordering?: string;
    query?: { must?: Record<string, unknown> };
  },
) {
  // Callers should pass an already-normalized must (via toApplyMust).
  const must = { ...(body.query?.must ?? {}) };
  const limit = body.limit ?? 50;
  const offset = body.offset ?? 0;
  const ordering = body.ordering ?? "-list_count";

  // Prefer POST-as-GET — same path the Reisift records page uses. Nested
  // must_not payloads are more reliable here than a long GET query string.
  try {
    const data = await siftFetch<unknown>(apiKey, "/api/internal/property/", {
      method: "POST",
      methodOverride: "GET",
      body: JSON.stringify({
        limit,
        offset,
        ordering,
        query: { must },
      }),
    });
    const normalized = normalizePropertyResults(data);
    console.log(
      `[sift] POST-as-GET property search → ${normalized.results.length} rows (total=${normalized.total}) keys=${normalized.rawKeys.join(",")}`,
    );
    return data;
  } catch (err) {
    console.warn(
      `[sift] POST-as-GET property search failed, falling back to GET`,
      err instanceof SiftError ? `${err.status} ${err.body}` : err,
    );
    const getPath = `/api/internal/property/?query=${encodeURIComponent(JSON.stringify({ must }))}&limit=${limit}&offset=${offset}&ordering=${encodeURIComponent(ordering)}`;
    const data = await siftFetch<unknown>(apiKey, getPath, { method: "GET" });
    const normalized = normalizePropertyResults(data);
    console.log(
      `[sift] GET property search → ${normalized.results.length} rows (total=${normalized.total})`,
    );
    return data;
  }
}

export async function getProperty(apiKey: string, uuid: string) {
  return siftFetch<Record<string, unknown>>(
    apiKey,
    `/api/internal/property/${uuid}/`,
  );
}

export type PropertyActivitySummary = {
  /** Newest non-auto-update activity, ISO-8601. */
  lastTouched: string | null;
  /** Unique inbound + outbound calls. Each call logs more than one event. */
  totalCalls: number;
  truncated: boolean;
};

const CALL_EVENT_TYPES = [
  "owner.call.made",
  "owner.call.received",
  "owner.call.answered",
  "owner.call.missed",
  "owner.call.noanswer",
  "owner.call.ended",
  "owner.voicemail.left",
];

function logRows(body: unknown): Array<Record<string, unknown>> {
  if (!body || typeof body !== "object") return [];
  const obj = body as { results?: unknown; data?: unknown };
  const rows = Array.isArray(obj.results)
    ? obj.results
    : Array.isArray(obj.data)
      ? obj.data
      : [];
  return rows.filter(
    (row): row is Record<string, unknown> =>
      Boolean(row) && typeof row === "object",
  );
}

function logCount(body: unknown, fallback: number): number {
  if (!body || typeof body !== "object") return fallback;
  const count = (body as { count?: unknown }).count;
  const n = typeof count === "number" ? count : Number(count);
  return Number.isFinite(n) ? n : fallback;
}

/** Nightly data refreshes sit on top of every file and are not a person touching it. */
function isAutoUpdate(ev: Record<string, unknown>): boolean {
  const type = String(ev.event_type ?? "");
  const source = String(ev.source ?? "");
  return source === "auto-update" || type.startsWith("property.autoupdated");
}

function activityStamp(raw: unknown): string | null {
  if (typeof raw !== "string") return null;
  const s = raw.trim();
  if (!s) return null;
  if (/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(s)) {
    return `${s.replace(" ", "T")}Z`;
  }
  return s;
}

/**
 * Last time the file was actually worked, plus unique inbound+outbound calls.
 * `property.autoupdated` is excluded — Sift writes that on a schedule for every record.
 */
export async function getPropertyActivitySummary(
  apiKey: string,
  uuid: string,
): Promise<PropertyActivitySummary> {
  const touchQuery = encodeURIComponent(
    JSON.stringify({
      must_not: { any_event_type: ["property.autoupdated"] },
    }),
  );
  const callQuery = encodeURIComponent(
    JSON.stringify({ must: { any_event_type: CALL_EVENT_TYPES } }),
  );

  const [lastTouched, calls] = await Promise.all([
    latestRealTouch(apiKey, uuid, touchQuery),
    uniqueCallCount(apiKey, uuid, callQuery),
  ]);

  return { lastTouched, totalCalls: calls.total, truncated: calls.truncated };
}

async function latestRealTouch(
  apiKey: string,
  uuid: string,
  query: string,
): Promise<string | null> {
  const pageSize = 40;
  let offset = 0;
  for (let page = 0; page < 4; page++) {
    const body = await siftFetch<unknown>(
      apiKey,
      `/api/internal/property/${uuid}/logs/?offset=${offset}&limit=${pageSize}&query=${query}`,
    );
    const rows = logRows(body);
    if (!rows.length) return null;
    for (const ev of rows) {
      if (isAutoUpdate(ev)) continue;
      return activityStamp(ev.timestamp);
    }
    offset += rows.length;
    if (offset >= logCount(body, offset)) return null;
    if (rows.length < pageSize) return null;
  }
  return null;
}

async function uniqueCallCount(
  apiKey: string,
  uuid: string,
  query: string,
): Promise<{ total: number; truncated: boolean }> {
  const pageSize = 100;
  const ids = new Set<string>();
  let offset = 0;
  let truncated = false;

  for (let page = 0; page < 8; page++) {
    const body = await siftFetch<unknown>(
      apiKey,
      `/api/internal/property/${uuid}/logs/?offset=${offset}&limit=${pageSize}&query=${query}`,
    );
    const rows = logRows(body);
    const total = logCount(body, rows.length);
    for (const ev of rows) {
      const type = String(ev.event_type ?? "");
      if (!CALL_EVENT_TYPES.includes(type)) continue;
      const call = (ev.payload as { call?: { uuid?: unknown } } | undefined)
        ?.call;
      const id =
        call && typeof call.uuid === "string" && call.uuid
          ? call.uuid
          : `${type}:${String(ev.timestamp ?? "")}:${offset}`;
      ids.add(id);
    }
    if (!rows.length) break;
    offset += rows.length;
    if (offset >= total || rows.length < pageSize) {
      truncated = false;
      break;
    }
    if (page === 7) truncated = offset < total;
  }

  return { total: ids.size, truncated };
}

export async function setPropertyStatus(
  apiKey: string,
  uuid: string,
  status: string | null,
) {
  return siftFetch(apiKey, `/api/internal/property/${uuid}/status/`, {
    method: "POST",
    body: JSON.stringify({ status }),
  });
}

function unwrapRows(data: unknown): Record<string, unknown>[] {
  if (Array.isArray(data)) {
    return data.filter(
      (row): row is Record<string, unknown> =>
        Boolean(row) && typeof row === "object",
    );
  }
  if (!data || typeof data !== "object") return [];
  const obj = data as Record<string, unknown>;
  for (const key of ["results", "data", "messages"]) {
    const rows = obj[key];
    if (Array.isArray(rows)) {
      return rows.filter(
        (row): row is Record<string, unknown> =>
          Boolean(row) && typeof row === "object",
      );
    }
  }
  return [];
}

export type BoardNote = {
  uuid: string;
  created: string;
  message: string;
  authorName: string;
  board: "property" | "owner";
  pinned: boolean;
};

function mapNote(
  row: Record<string, unknown>,
  board: "property" | "owner",
): BoardNote | null {
  const message = String(row.message ?? row.text ?? row.body ?? "").trim();
  if (!message) return null;
  const author = row.author;
  let authorName = "Team";
  if (author && typeof author === "object") {
    const a = author as Record<string, unknown>;
    const full = String(a.full_name ?? "").trim();
    const parts = [a.first_name, a.last_name]
      .map((p) => String(p ?? "").trim())
      .filter(Boolean)
      .join(" ");
    authorName = full || parts || String(a.email ?? "Team");
  } else if (typeof author === "string" && author.trim()) {
    authorName = author.trim();
  }
  return {
    uuid: String(row.uuid ?? `${board}-${row.created ?? message.slice(0, 12)}`),
    created: String(row.created ?? row.created_at ?? ""),
    message,
    authorName,
    board,
    pinned: Boolean(row.pinned),
  };
}

async function readBoard(
  apiKey: string,
  path: string,
  board: "property" | "owner",
): Promise<BoardNote[]> {
  const data = await siftFetch<unknown>(apiKey, path);
  return unwrapRows(data)
    .map((row) => mapNote(row, board))
    .filter((row): row is BoardNote => Boolean(row));
}

/** Property board and owner board are separate. Read both, newest-friendly. */
export async function listPropertyBoards(
  apiKey: string,
  propertyUuid: string,
  ownerUuid: string | null,
): Promise<{ notes: BoardNote[]; errors: string[] }> {
  const jobs: Array<Promise<BoardNote[]>> = [
    readBoard(
      apiKey,
      `/api/internal/property/${propertyUuid}/message/?offset=0&limit=40&ordering=-created`,
      "property",
    ),
  ];
  if (ownerUuid) {
    jobs.push(
      readBoard(
        apiKey,
        `/api/internal/owner/${ownerUuid}/message/?offset=0&limit=40&ordering=-created`,
        "owner",
      ),
    );
  }
  const settled = await Promise.allSettled(jobs);
  const notes: BoardNote[] = [];
  const errors: string[] = [];
  for (const result of settled) {
    if (result.status === "fulfilled") notes.push(...result.value);
    else {
      errors.push(
        result.reason instanceof Error
          ? result.reason.message
          : "Could not load a message board",
      );
    }
  }
  notes.sort((a, b) => Date.parse(b.created || "") - Date.parse(a.created || ""));
  return { notes, errors };
}

export async function addPropertyNote(
  apiKey: string,
  uuid: string,
  message: string,
) {
  return siftFetch(apiKey, `/api/internal/property/${uuid}/message/`, {
    method: "POST",
    body: JSON.stringify({ message }),
  });
}

export async function addOwnerNote(
  apiKey: string,
  ownerUuid: string,
  message: string,
) {
  return siftFetch(apiKey, `/api/internal/owner/${ownerUuid}/message/`, {
    method: "POST",
    body: JSON.stringify({ message }),
  });
}

export async function upsertPhones(
  apiKey: string,
  ownerUuid: string,
  phones: Array<Record<string, unknown>>,
) {
  return siftFetch(apiKey, `/api/internal/owner/${ownerUuid}/upsert-phones/`, {
    method: "POST",
    body: JSON.stringify({ phones }),
  });
}

export async function addPhoneStatus(
  apiKey: string,
  ownerUuid: string,
  payload: Record<string, unknown>,
) {
  return siftFetch(
    apiKey,
    `/api/internal/owner/${ownerUuid}/add-phone-status/`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

/**
 * Increment property-level predictive call attempts (record session counter).
 * Falls back to owner if the property field is missing.
 */
export async function incrementCallAttempts(
  apiKey: string,
  propertyUuid: string,
): Promise<{
  predictivecall_attempts: number;
  target: "property" | "owner";
}> {
  const property = await getProperty(apiKey, propertyUuid);
  const currentProp = Number(property.predictivecall_attempts ?? 0);
  const nextProp = (Number.isFinite(currentProp) ? currentProp : 0) + 1;

  try {
    await siftFetch(apiKey, `/api/internal/property/${propertyUuid}/`, {
      method: "PATCH",
      body: JSON.stringify({ predictivecall_attempts: nextProp }),
    });
    return { predictivecall_attempts: nextProp, target: "property" };
  } catch (err) {
    console.warn(
      "[sift] property attempt PATCH failed, trying owner",
      err instanceof SiftError ? `${err.status} ${err.body}` : err,
    );
  }

  const owner = property.owner as Record<string, unknown> | null | undefined;
  const ownerUuid = owner && typeof owner.uuid === "string" ? owner.uuid : null;
  if (!ownerUuid) {
    throw new SiftError(
      400,
      "Could not increment call attempts — property PATCH failed and no owner uuid",
    );
  }
  const currentOwner = Number(owner?.predictivecall_attempts ?? 0);
  const nextOwner = (Number.isFinite(currentOwner) ? currentOwner : 0) + 1;
  await siftFetch(apiKey, `/api/internal/owner/${ownerUuid}/`, {
    method: "PATCH",
    body: JSON.stringify({ predictivecall_attempts: nextOwner }),
  });
  return { predictivecall_attempts: nextOwner, target: "owner" };
}

function phoneDigits(value: unknown): string {
  return String(value ?? "").replace(/\D/g, "");
}

function lastTen(digits: string): string {
  if (digits.length === 11 && digits.startsWith("1")) return digits.slice(1);
  return digits.length > 10 ? digits.slice(-10) : digits;
}

function rowHasPhone(row: Record<string, unknown>, needle: string): boolean {
  const owner = row.owner as Record<string, unknown> | null | undefined;
  const phones = Array.isArray(owner?.phones) ? owner.phones : [];
  const representative = row.phone as { number?: string } | string | null | undefined;
  const candidates = [
    ...phones.map((p) =>
      p && typeof p === "object" ? String((p as { number?: string }).number ?? "") : "",
    ),
    typeof owner?.primary_phone === "string" ? owner.primary_phone : "",
    typeof representative === "string"
      ? representative
      : String(representative?.number ?? ""),
  ];
  return candidates.some((n) => {
    const d = phoneDigits(n);
    if (!d) return false;
    return d.endsWith(needle) || lastTen(d) === needle;
  });
}

/** Find properties whose owner phones match the typed digits. */
export async function searchPropertiesByPhone(
  apiKey: string,
  phone: string,
  opts: { limit?: number } = {},
) {
  const needle = lastTen(phoneDigits(phone));
  if (needle.length < 7) {
    return { results: [], total: 0, count: 0, query: needle };
  }

  // Same search the records page uses for a phone: the digits, nothing else.
  // `phone: 1` is not a phone filter and returns no rows.
  const data = await searchProperties(apiKey, {
    limit: opts.limit ?? 10,
    offset: 0,
    ordering: "-list_count",
    query: { must: { search: needle } },
  });
  const { results } = normalizePropertyResults(data);
  const matched: Record<string, unknown>[] = [];

  for (const row of results) {
    if (rowHasPhone(row, needle)) {
      matched.push(row);
      continue;
    }
    const uuid = String(row.uuid ?? "");
    if (!uuid) continue;
    try {
      const full = await getProperty(apiKey, uuid);
      if (rowHasPhone(full, needle)) matched.push(full);
    } catch (err) {
      console.warn(
        "[sift] phone lookup could not open record",
        uuid,
        err instanceof SiftError ? `${err.status} ${err.body}` : err,
      );
    }
  }

  console.log(
    `[sift] phone lookup ${needle} → ${results.length} search hits, ${matched.length} with that number`,
  );
  return {
    results: matched,
    total: matched.length,
    count: matched.length,
    query: needle,
  };
}
