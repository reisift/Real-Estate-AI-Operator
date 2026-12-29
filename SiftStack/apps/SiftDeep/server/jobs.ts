import { randomUUID } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { createClient, type SupabaseClient } from "@supabase/supabase-js";

const DATA_DIR = process.env.DATA_DIR || path.join(process.cwd(), "server-data");
const FILE = path.join(DATA_DIR, "jobs.json");

export type JobFile = { name: string; dropbox: string };

export type Job = {
  id: string;
  address: string;
  status: "waiting" | "running" | "done" | "failed";
  created: string;
  started: string;
  finished: string;
  stage: string;
  detail: string;
  note: string;
  record: string;
  files: JobFile[];
};

function db(): SupabaseClient | null {
  const url = process.env.SUPABASE_URL?.trim();
  const key = process.env.SUPABASE_SERVICE_ROLE_KEY?.trim();
  if (!url || !key) return null;
  return createClient(url, key, { auth: { persistSession: false } });
}

export function storeName(): "supabase" | "local" {
  return db() ? "supabase" : "local";
}

function stamp(value: unknown): string {
  if (!value) return "";
  const date = new Date(String(value));
  return Number.isNaN(date.getTime()) ? "" : date.toISOString();
}

function asJob(row: Record<string, unknown>): Job | null {
  const id = String(row.id || "");
  const address = String(row.address || "").trim();
  if (!id || !address) return null;
  const status = String(row.status || "waiting");
  const files = Array.isArray(row.files) ? (row.files as JobFile[]) : [];
  return {
    id,
    address,
    status: status === "running" || status === "done" || status === "failed" ? status : "waiting",
    created: stamp(row.created) || new Date().toISOString(),
    started: stamp(row.started),
    finished: stamp(row.finished),
    stage: String(row.stage || "queued"),
    detail: String(row.detail || ""),
    note: String(row.note || ""),
    record: String(row.record || ""),
    files,
  };
}

function toRow(job: Job) {
  return {
    id: job.id,
    address: job.address,
    status: job.status,
    created: job.created,
    started: job.started || null,
    finished: job.finished || null,
    stage: job.stage,
    detail: job.detail,
    note: job.note,
    record: job.record,
    files: job.files,
  };
}

function readFile(): Job[] {
  try {
    const raw = JSON.parse(fs.readFileSync(FILE, "utf8")) as Job[];
    return Array.isArray(raw) ? raw : [];
  } catch {
    return [];
  }
}

function writeFile(jobs: Job[]) {
  fs.mkdirSync(DATA_DIR, { recursive: true });
  fs.writeFileSync(FILE, JSON.stringify(jobs, null, 2));
}

export async function readJobs(): Promise<Job[]> {
  const client = db();
  if (!client) return readFile();
  const { data, error } = await client.from("jobs").select("*").order("created", { ascending: false });
  if (error) throw new Error(error.message);
  return (data || []).map((row) => asJob(row)).filter((job): job is Job => job !== null);
}

export async function enqueue(addresses: string[]): Promise<Job[]> {
  const added: Job[] = [];
  for (const raw of addresses) {
    const address = raw.trim();
    if (!address) continue;
    added.push({
      id: randomUUID(),
      address,
      status: "waiting",
      created: new Date().toISOString(),
      started: "",
      finished: "",
      stage: "queued",
      detail: "",
      note: "",
      record: "",
      files: [],
    });
  }
  if (!added.length) return [];
  const client = db();
  if (!client) {
    const jobs = readFile();
    jobs.unshift(...added);
    writeFile(jobs);
    return added;
  }
  const { error } = await client.from("jobs").insert(added.map(toRow));
  if (error) throw new Error(error.message);
  return added;
}

export async function claimNext(): Promise<{ job: Job | null; busy: Job | null }> {
  const client = db();
  if (!client) {
    const jobs = readFile();
    const busy = jobs.find((job) => job.status === "running") || null;
    if (busy) return { job: null, busy };
    const waiting = [...jobs].reverse().find((job) => job.status === "waiting") || null;
    if (!waiting) return { job: null, busy: null };
    waiting.status = "running";
    waiting.started = new Date().toISOString();
    waiting.stage = "record";
    writeFile(jobs);
    return { job: waiting, busy: null };
  }
  const running = await client.from("jobs").select("*").eq("status", "running").limit(1);
  if (running.error) throw new Error(running.error.message);
  const busy = running.data?.[0] ? asJob(running.data[0]) : null;
  if (busy) return { job: null, busy };
  const waiting = await client
    .from("jobs")
    .select("*")
    .eq("status", "waiting")
    .order("created", { ascending: true })
    .limit(1);
  if (waiting.error) throw new Error(waiting.error.message);
  const next = waiting.data?.[0] ? asJob(waiting.data[0]) : null;
  if (!next) return { job: null, busy: null };
  next.status = "running";
  next.started = new Date().toISOString();
  next.stage = "record";
  const saved = await client.from("jobs").update(toRow(next)).eq("id", next.id).eq("status", "waiting").select("*");
  if (saved.error) throw new Error(saved.error.message);
  const job = saved.data?.[0] ? asJob(saved.data[0]) : null;
  if (!job) return { job: null, busy: null };
  return { job, busy: null };
}

export async function finishJob(
  id: string,
  body: { status?: "done" | "failed"; stage?: string; detail?: string; note?: string; record?: string; files?: JobFile[] },
): Promise<Job | null> {
  const client = db();
  if (!client) {
    const jobs = readFile();
    const job = jobs.find((row) => row.id === id);
    if (!job) return null;
    job.status = body.status === "failed" ? "failed" : "done";
    job.stage = body.stage || job.stage;
    job.detail = body.detail || "";
    job.note = body.note || "";
    job.record = body.record || "";
    job.files = Array.isArray(body.files) ? body.files : [];
    job.finished = new Date().toISOString();
    writeFile(jobs);
    return job;
  }
  const existing = await client.from("jobs").select("*").eq("id", id).limit(1);
  if (existing.error) throw new Error(existing.error.message);
  const job = existing.data?.[0] ? asJob(existing.data[0]) : null;
  if (!job) return null;
  job.status = body.status === "failed" ? "failed" : "done";
  job.stage = body.stage || job.stage;
  job.detail = body.detail || "";
  job.note = body.note || "";
  job.record = body.record || "";
  job.files = Array.isArray(body.files) ? body.files : [];
  job.finished = new Date().toISOString();
  const saved = await client.from("jobs").update(toRow(job)).eq("id", id).select("*");
  if (saved.error) throw new Error(saved.error.message);
  return saved.data?.[0] ? asJob(saved.data[0]) : job;
}
