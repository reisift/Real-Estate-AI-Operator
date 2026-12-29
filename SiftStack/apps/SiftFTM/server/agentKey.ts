import { randomBytes, timingSafeEqual } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";

export function readAgentKey(file: string): string {
  if (!existsSync(file)) return "";
  try {
    const parsed = JSON.parse(readFileSync(file, "utf8")) as { key?: string };
    return String(parsed.key ?? "").trim();
  } catch {
    return "";
  }
}

export function createAgentKey(file: string): string {
  const key = randomBytes(32).toString("hex");
  mkdirSync(path.dirname(file), { recursive: true });
  writeFileSync(file, JSON.stringify({ key }, null, 2));
  return key;
}

export function agentAuthorized(header: string | undefined, key: string): boolean {
  if (!key) return false;
  const presented = presentedKey(header);
  if (!presented || presented.length !== key.length) return false;
  return timingSafeEqual(Buffer.from(presented), Buffer.from(key));
}

function presentedKey(header: string | undefined): string {
  const value = (header ?? "").trim();
  const match = /^(?:Bearer|Api-Key)\s+(\S+)$/i.exec(value);
  return match ? match[1] : "";
}
