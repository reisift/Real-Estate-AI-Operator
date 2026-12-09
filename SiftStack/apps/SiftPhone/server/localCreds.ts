import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export type LocalCreds = {
  datasiftApiKey?: string;
  twilioAccountSid?: string;
  twilioApiKeySid?: string;
  twilioApiKeySecret?: string;
  publicBaseUrl?: string;
  selectedCallerId?: string;
};

const dir = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "server-data");
const file = path.join(dir, "creds.json");

export function loadLocalCreds(): LocalCreds {
  try {
    const raw = readFileSync(file, "utf8");
    const parsed = JSON.parse(raw) as LocalCreds;
    return parsed && typeof parsed === "object" ? parsed : {};
  } catch {
    return {};
  }
}

export function saveLocalCreds(next: LocalCreds) {
  mkdirSync(dir, { recursive: true });
  const current = loadLocalCreds();
  const merged: LocalCreds = { ...current };
  for (const [key, value] of Object.entries(next) as [keyof LocalCreds, string | undefined][]) {
    if (typeof value === "string" && value.trim()) merged[key] = value.trim();
  }
  writeFileSync(file, JSON.stringify(merged, null, 2), "utf8");
  return merged;
}
