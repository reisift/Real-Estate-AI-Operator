import { createClient, type SupabaseClient } from "@supabase/supabase-js";
import {
  asFolder,
  createFolder,
  downloadFile,
  dropboxConfigured,
  dropboxToken,
  folderPath,
  listFiles,
  listNames,
  readInbox,
  writeInbox,
  type InboxFolder,
  type InboxSettings,
} from "./inbox.js";
import { loadAccount } from "./account.js";
import { agentAuthorized, createAgentKey, readAgentKey } from "./agentKey.js";
import { normalize, readRules, WHENS, writeRules } from "./rules.js";
import express, { type Request, type Response, type NextFunction } from "express";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const envFile = path.join(root, ".env");
if (existsSync(envFile)) {
  process.loadEnvFile(envFile);
}

const PORT = Number(process.env.PORT ?? 8788);
const dataDir = path.join(root, "server-data");
const filePath = path.join(dataDir, "runs.json");
const webhookPath = path.join(dataDir, "webhook.json");
const rulesPath = path.join(dataDir, "rules.json");
const inboxPath = path.join(dataDir, "inbox.json");
const agentKeyPath = path.join(dataDir, "agent-key.json");
const listsFile = path.join(root, "src", "county_lists.md");

type Stage = {
  name: string;
  status: string;
  detail: string;
  records: number;
  uploaded: number;
  seconds: number;
};

type Cost = {
  listType: string;
  provider: string;
  units: number | null;
  unit: string;
  amountUsd: number;
};

type Run = {
  id: string;
  started: string;
  finished: string | null;
  committed: boolean;
  blocked: boolean;
  stages: Stage[];
  costs: Cost[];
  costUsd: number;
};

type ListRow = {
  listType: string;
  pulls: number;
  records: number;
  added: number;
  costUsd: number;
  captchaUsd: number;
  proxyUsd: number;
};

const app = express();
app.use(express.json({ limit: "1mb" }));

function supabase(): SupabaseClient | null {
  const url = process.env.SUPABASE_URL?.trim();
  const key = process.env.SUPABASE_SERVICE_ROLE_KEY?.trim();
  if (!url || !key) return null;
  return createClient(url, key, { auth: { persistSession: false } });
}

function readFileRuns(): Run[] {
  if (!existsSync(filePath)) return [];
  try {
    const parsed = JSON.parse(readFileSync(filePath, "utf8")) as Run[];
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function writeFileRuns(runs: Run[]) {
  mkdirSync(dataDir, { recursive: true });
  writeFileSync(filePath, JSON.stringify(runs.slice(0, 200), null, 2));
}

function asStage(value: unknown): Stage | null {
  if (!value || typeof value !== "object") return null;
  const row = value as Record<string, unknown>;
  const name = String(row.name ?? "").trim();
  if (!name) return null;
  return {
    name,
    status: String(row.status ?? "ok"),
    detail: String(row.detail ?? ""),
    records: Number(row.records ?? 0) || 0,
    uploaded: Number(row.uploaded ?? 0) || 0,
    seconds: Number(row.seconds ?? 0) || 0,
  };
}

function money(value: unknown): number {
  const amount = Number(value);
  if (!Number.isFinite(amount)) return 0;
  return Math.round(amount * 1e6) / 1e6;
}

function asCost(value: unknown): Cost | null {
  if (!value || typeof value !== "object") return null;
  const row = value as Record<string, unknown>;
  const listType = String(row.listType ?? row.list_type ?? "").trim();
  const provider = String(row.provider ?? "").trim();
  if (!listType || !provider) return null;
  const units = row.units == null || row.units === "" ? null : Number(row.units);
  return {
    listType,
    provider,
    units: units != null && Number.isFinite(units) ? units : null,
    unit: String(row.unit ?? ""),
    amountUsd: money(row.amountUsd ?? row.amount_usd),
  };
}

function withCost(run: Omit<Run, "costUsd"> & { costUsd?: number }): Run {
  const fromLines = money(run.costs.reduce((sum, line) => sum + line.amountUsd, 0));
  const costUsd = run.costs.length ? fromLines : money(run.costUsd ?? 0);
  return { ...run, costUsd };
}

function asRun(value: unknown, id: string): Run | null {
  if (!value || typeof value !== "object") return null;
  const row = value as Record<string, unknown>;
  const stages = Array.isArray(row.stages)
    ? row.stages.map(asStage).filter((stage): stage is Stage => stage !== null)
    : [];
  const costs = Array.isArray(row.costs)
    ? row.costs.map(asCost).filter((line): line is Cost => line !== null)
    : [];
  const started = String(row.started ?? row.started_at ?? "");
  if (!started) return null;
  const finished = row.finished ?? row.finished_at;
  return withCost({
    id,
    started,
    finished: finished ? String(finished) : null,
    committed: Boolean(row.committed),
    blocked: Boolean(row.blocked),
    stages,
    costs,
    costUsd: costs.length ? undefined : money(row.costUsd ?? row.cost_usd),
  });
}

function summarize(runs: Run[]) {
  const costUsd = money(runs.reduce((sum, run) => sum + run.costUsd, 0));
  const captchaUsd = money(
    runs.reduce(
      (sum, run) =>
        sum + run.costs.filter((line) => line.provider === "2captcha").reduce((inner, line) => inner + line.amountUsd, 0),
      0,
    ),
  );
  const proxyUsd = money(
    runs.reduce(
      (sum, run) =>
        sum + run.costs.filter((line) => line.provider === "apify").reduce((inner, line) => inner + line.amountUsd, 0),
      0,
    ),
  );
  const byList = new Map<string, ListRow>();
  const rowFor = (listType: string) => {
    const existing = byList.get(listType);
    if (existing) return existing;
    const created: ListRow = {
      listType,
      pulls: 0,
      records: 0,
      added: 0,
      costUsd: 0,
      captchaUsd: 0,
      proxyUsd: 0,
    };
    byList.set(listType, created);
    return created;
  };
  for (const run of runs) {
    for (const stage of run.stages) {
      const row = rowFor(stage.name);
      row.pulls += 1;
      row.records += stage.records;
      row.added += stage.uploaded;
    }
    for (const line of run.costs) {
      const row = rowFor(line.listType);
      row.costUsd = money(row.costUsd + line.amountUsd);
      if (line.provider === "2captcha") row.captchaUsd = money(row.captchaUsd + line.amountUsd);
      if (line.provider === "apify") row.proxyUsd = money(row.proxyUsd + line.amountUsd);
    }
  }
  return {
    costUsd,
    perPullUsd: runs.length ? money(costUsd / runs.length) : 0,
    captchaUsd,
    proxyUsd,
    byList: [...byList.values()],
  };
}

async function listRuns(): Promise<Run[]> {
  const db = supabase();
  if (!db) return readFileRuns().map((run) => withCost({ ...run, costs: run.costs ?? [] }));
  const { data, error } = await db
    .from("runs")
    .select("id, started_at, finished_at, committed, blocked, stages, cost_usd")
    .order("started_at", { ascending: false })
    .limit(200);
  if (error) throw new Error(error.message);
  const rows = data ?? [];
  const ids = rows.map((row) => String(row.id));
  const costsByRun = new Map<string, Cost[]>();
  if (ids.length) {
    const costs = await db
      .from("run_costs")
      .select("run_id, list_type, provider, units, unit, amount_usd")
      .in("run_id", ids);
    if (costs.error) throw new Error(costs.error.message);
    for (const line of costs.data ?? []) {
      const runId = String(line.run_id);
      const parsed = asCost(line);
      if (!parsed) continue;
      costsByRun.set(runId, [...(costsByRun.get(runId) ?? []), parsed]);
    }
  }
  return rows.map((row) =>
    withCost({
      id: String(row.id),
      started: String(row.started_at),
      finished: row.finished_at ? String(row.finished_at) : null,
      committed: Boolean(row.committed),
      blocked: Boolean(row.blocked),
      stages: Array.isArray(row.stages) ? (row.stages as Stage[]) : [],
      costs: costsByRun.get(String(row.id)) ?? [],
      costUsd: money(row.cost_usd),
    }),
  );
}

function readWebhook(): string {
  if (!existsSync(webhookPath)) return "";
  try {
    const parsed = JSON.parse(readFileSync(webhookPath, "utf8")) as { url?: string };
    return String(parsed.url ?? "").trim();
  } catch {
    return "";
  }
}

function writeWebhook(url: string) {
  mkdirSync(dataDir, { recursive: true });
  writeFileSync(webhookPath, JSON.stringify({ url }, null, 2));
}

async function postWebhook(run: Run): Promise<void> {
  const url = readWebhook();
  if (!url || !run.committed) return;
  try {
    await fetch(url, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ event: "upload.completed", run }),
      signal: AbortSignal.timeout(5000),
    });
  } catch {
    // The run is already saved. A dead webhook does not drop it.
  }
}

async function saveRun(run: Run): Promise<void> {
  const db = supabase();
  if (!db) {
    writeFileRuns([run, ...readFileRuns().filter((row) => row.id !== run.id)]);
    return;
  }
  const { error } = await db.from("runs").insert({
    id: run.id,
    started_at: run.started,
    finished_at: run.finished,
    committed: run.committed,
    blocked: run.blocked,
    stages: run.stages,
    cost_usd: run.costUsd,
  });
  if (error) throw new Error(error.message);
  if (!run.costs.length) return;
  const { error: costError } = await db.from("run_costs").insert(
    run.costs.map((line) => ({
      run_id: run.id,
      list_type: line.listType,
      provider: line.provider,
      units: line.units,
      unit: line.unit,
      amount_usd: line.amountUsd,
    })),
  );
  if (costError) throw new Error(costError.message);
}

app.get("/api/health", (_req, res) => {
  res.json({
    ok: true,
    service: "siftftm",
    port: PORT,
    store: supabase() ? "supabase" : "local",
  });
});

app.get("/api/runs", async (_req, res) => {
  try {
    const runs = await listRuns();
    const found = runs.reduce(
      (sum, run) => sum + run.stages.reduce((inner, stage) => inner + stage.records, 0),
      0,
    );
    const added = runs.reduce(
      (sum, run) => sum + run.stages.reduce((inner, stage) => inner + stage.uploaded, 0),
      0,
    );
    const spent = summarize(runs);
    res.json({
      runs,
      totals: {
        runs: runs.length,
        found,
        added,
        costUsd: spent.costUsd,
        perPullUsd: spent.perPullUsd,
        captchaUsd: spent.captchaUsd,
        proxyUsd: spent.proxyUsd,
      },
      byList: spent.byList,
    });
  } catch (err) {
    res.status(500).json({ error: err instanceof Error ? err.message : "Could not read runs" });
  }
});

function requireAgent(req: Request, res: Response, next: NextFunction) {
  const key = readAgentKey(agentKeyPath);
  if (!key) {
    res.status(401).json({ error: "No agent key yet. Create one on the SiftFTM page." });
    return;
  }
  if (!agentAuthorized(req.header("authorization"), key)) {
    res.status(401).json({ error: "The agent key was rejected." });
    return;
  }
  next();
}

app.get("/api/agent-key", (_req, res) => {
  const key = readAgentKey(agentKeyPath);
  res.json({ set: Boolean(key), hint: key ? key.slice(-4) : "" });
});

app.post("/api/agent-key", (_req, res) => {
  const key = createAgentKey(agentKeyPath);
  res.json({ key, hint: key.slice(-4) });
});

app.get("/api/webhook", (_req, res) => {
  res.json({ url: readWebhook() });
});

app.put("/api/webhook", (req, res) => {
  const url = String(req.body?.url ?? "").trim();
  if (url && !/^https?:\/\//i.test(url)) {
    res.status(400).json({ error: "The webhook needs an http or https URL." });
    return;
  }
  writeWebhook(url);
  res.json({ url });
});

app.get("/api/account", async (_req, res) => {
  try {
    res.json(await loadAccount());
  } catch (err) {
    const message = err instanceof Error ? err.message : "DataSift did not answer.";
    res.status(502).json({ connected: false, reason: message });
  }
});

app.get("/api/rules", (_req, res) => {
  res.json({ ...readRules(rulesPath), whens: WHENS });
});

app.put("/api/rules", (req, res) => {
  const saved = normalize(req.body);
  writeRules(rulesPath, saved);
  res.json({ ...saved, whens: WHENS });
});

app.get("/api/inbox", (_req, res) => {
  const settings = readInbox(inboxPath);
  res.json({ ...settings, lists: listNames(listsFile), connected: dropboxConfigured() });
});

app.put("/api/inbox", (req, res) => {
  const known = new Set(listNames(listsFile).map((name) => name.toLowerCase()));
  const folders: InboxFolder[] = [];
  const seen = new Set<string>();
  for (const row of Array.isArray(req.body?.folders) ? req.body.folders : []) {
    const folder = asFolder(row);
    if (!folder) continue;
    if (!known.has(folder.list.toLowerCase())) {
      res.status(400).json({ error: `${folder.list} is not a list in this app.` });
      return;
    }
    const key = `${folder.county.toLowerCase()}/${folder.list.toLowerCase()}`;
    if (seen.has(key)) continue;
    seen.add(key);
    folders.push(folder);
  }
  const settings: InboxSettings = {
    root: typeof req.body?.root === "string" ? req.body.root.trim().replace(/^\/+|\/+$/g, "") : "",
    folders,
  };
  const stored = readInbox(inboxPath);
  stored.root = settings.root;
  stored.folders = folders;
  writeInbox(inboxPath, stored);
  res.json({ ...readInbox(inboxPath), lists: listNames(listsFile), connected: dropboxConfigured() });
});

app.post("/api/inbox/folders", async (_req, res) => {
  if (!dropboxConfigured()) {
    res.status(400).json({ error: "Dropbox is not connected. The three DROPBOX lines in .env have to be set." });
    return;
  }
  const settings = readInbox(inboxPath);
  if (!settings.folders.length) {
    res.status(400).json({ error: "Add a county and a list first." });
    return;
  }
  try {
    const token = await dropboxToken();
    const made = [];
    for (const folder of settings.folders) {
      const target = folderPath(settings.root, folder);
      made.push({ path: target, status: await createFolder(token, target) });
    }
    res.json({ folders: made });
  } catch (err) {
    res.status(502).json({ error: err instanceof Error ? err.message : "Dropbox did not create the folders." });
  }
});

app.post("/api/inbox/check", requireAgent, async (req, res) => {
  const folder = asFolder(req.body);
  if (!folder) {
    res.status(400).json({ error: "A check needs a county and a list." });
    return;
  }
  const settings = readInbox(inboxPath);
  const known = settings.folders.some(
    (row) => row.county.toLowerCase() === folder.county.toLowerCase() && row.list.toLowerCase() === folder.list.toLowerCase(),
  );
  if (!known) {
    res.status(404).json({ error: `${folder.county}/${folder.list} is not a folder this app set up.` });
    return;
  }
  if (!dropboxConfigured()) {
    res.status(400).json({ error: "Dropbox is not connected." });
    return;
  }
  const target = folderPath(settings.root, folder);
  try {
    const token = await dropboxToken();
    const files = await listFiles(token, target);
    const sheets = files.filter((row) => row.kind === "sheet").length;
    res.json({
      folder: target,
      files,
      note: sheets
        ? "Sheets in this folder can be saved with src/sheet_drop.py. Photos and PDFs are listed and not read."
        : "One look. Photos and PDFs are listed and not read. A csv, tsv, or xlsx in this folder is a sheet.",
    });
  } catch (err) {
    res.status(502).json({ error: err instanceof Error ? err.message : "Dropbox did not list the folder." });
  }
});

app.post("/api/inbox/file", requireAgent, async (req, res) => {
  const folder = asFolder(req.body);
  const name = String(req.body?.name ?? "").trim();
  if (!folder || !name || name.includes("/") || name.includes("\\") || name.includes("..")) {
    res.status(400).json({ error: "A download needs a county, a list, and a file name." });
    return;
  }
  if (!/\.(csv|tsv|xlsx)$/i.test(name)) {
    res.status(400).json({ error: "Only a csv, tsv, or xlsx can be downloaded. A photo or PDF is listed and not read." });
    return;
  }
  const settings = readInbox(inboxPath);
  const known = settings.folders.some(
    (row) => row.county.toLowerCase() === folder.county.toLowerCase() && row.list.toLowerCase() === folder.list.toLowerCase(),
  );
  if (!known) {
    res.status(404).json({ error: `${folder.county}/${folder.list} is not a folder this app set up.` });
    return;
  }
  if (!dropboxConfigured()) {
    res.status(400).json({ error: "Dropbox is not connected." });
    return;
  }
  const target = `${folderPath(settings.root, folder)}/${name}`;
  try {
    const token = await dropboxToken();
    const bytes = await downloadFile(token, target);
    if (bytes.length > 8_000_000) {
      res.status(400).json({ error: "That file is over 8 MB." });
      return;
    }
    res.setHeader("content-type", "application/octet-stream");
    res.setHeader("x-file-name", name);
    res.send(bytes);
  } catch (err) {
    res.status(502).json({ error: err instanceof Error ? err.message : "Dropbox did not download that file." });
  }
});

app.post("/api/runs", async (req, res) => {
  const run = asRun(req.body, crypto.randomUUID());
  if (!run) {
    res.status(400).json({ error: "A run needs a started time." });
    return;
  }
  try {
    await saveRun(run);
    await postWebhook(run);
    res.status(201).json(run);
  } catch (err) {
    res.status(500).json({ error: err instanceof Error ? err.message : "Could not save the run" });
  }
});

const distDir = path.join(root, "dist");
if (existsSync(path.join(distDir, "index.html"))) {
  app.use(express.static(distDir));
  app.use((req, res, next) => {
    if (req.method !== "GET" || req.path.startsWith("/api")) {
      next();
      return;
    }
    res.sendFile(path.join(distDir, "index.html"));
  });
}

app.listen(PORT, () => {
  console.log(`SiftFTM on http://localhost:${PORT}`);
});
