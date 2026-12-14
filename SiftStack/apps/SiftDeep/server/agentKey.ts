import { randomBytes, timingSafeEqual } from "node:crypto";
import fs from "node:fs";
import path from "node:path";

const DATA_DIR = process.env.DATA_DIR || path.join(process.cwd(), "server-data");
const FILE = path.join(DATA_DIR, "agent-key.json");

export type StoredKey = { key: string; hint: string; created: string };

function ensureDir() {
  fs.mkdirSync(DATA_DIR, { recursive: true });
}

export function readAgentKey(): StoredKey | null {
  try {
    const raw = JSON.parse(fs.readFileSync(FILE, "utf8")) as StoredKey;
    if (!raw.key) return null;
    return raw;
  } catch {
    return null;
  }
}

export function createAgentKey(): StoredKey {
  ensureDir();
  const key = randomBytes(32).toString("hex");
  const stored: StoredKey = {
    key,
    hint: key.slice(-4),
    created: new Date().toISOString(),
  };
  fs.writeFileSync(FILE, JSON.stringify(stored, null, 2));
  return stored;
}

export function agentAuthorized(header: string | undefined): boolean {
  const stored = readAgentKey();
  if (!stored) return false;
  const presented = (header || "").replace(/^Bearer\s+/i, "").replace(/^Api-Key\s+/i, "").trim();
  if (!presented) return false;
  const a = Buffer.from(presented);
  const b = Buffer.from(stored.key);
  if (a.length !== b.length) return false;
  return timingSafeEqual(a, b);
}
