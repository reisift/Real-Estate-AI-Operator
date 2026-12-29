import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";

export type InboxFolder = { county: string; list: string };

export type InboxSettings = { root: string; folders: InboxFolder[] };

const IMAGE = /\.(jpe?g|png|webp|heic|tif|pdf)$/i;
const SHEET = /\.(csv|tsv|xlsx)$/i;

export type DropboxFile = { name: string; path: string; size: number; kind: "image" | "sheet" };

export function listNames(listsFile: string): string[] {
  if (!existsSync(listsFile)) return [];
  const names: string[] = [];
  for (const line of readFileSync(listsFile, "utf8").split(/\r?\n/)) {
    const match = /^##\s+(.+)$/.exec(line.trim());
    if (!match) continue;
    const name = match[1].trim();
    if (name && name.toLowerCase() !== "shared") names.push(name);
  }
  return names;
}

export function readInbox(file: string): InboxSettings {
  if (!existsSync(file)) return { root: "", folders: [] };
  try {
    const parsed = JSON.parse(readFileSync(file, "utf8")) as Partial<InboxSettings>;
    const folders = Array.isArray(parsed.folders) ? parsed.folders.map(asFolder).filter(Boolean) as InboxFolder[] : [];
    return { root: cleanRoot(String(parsed.root ?? "")), folders };
  } catch {
    return { root: "", folders: [] };
  }
}

export function writeInbox(file: string, settings: InboxSettings) {
  mkdirSync(path.dirname(file), { recursive: true });
  writeFileSync(file, JSON.stringify(settings, null, 2));
}

export function asFolder(value: unknown): InboxFolder | null {
  if (!value || typeof value !== "object") return null;
  const row = value as Record<string, unknown>;
  const county = cleanSegment(String(row.county ?? ""));
  const list = cleanSegment(String(row.list ?? ""));
  if (!county || !list) return null;
  return { county, list };
}

export function folderPath(root: string, folder: InboxFolder): string {
  const parts = [root, folder.county, folder.list].filter(Boolean);
  return `/${parts.join("/")}`;
}

export function dropboxConfigured(): boolean {
  return Boolean(process.env.DROPBOX_APP_KEY && process.env.DROPBOX_APP_SECRET && process.env.DROPBOX_REFRESH_TOKEN);
}

export async function dropboxToken(): Promise<string> {
  const body = new URLSearchParams({
    grant_type: "refresh_token",
    refresh_token: process.env.DROPBOX_REFRESH_TOKEN ?? "",
    client_id: process.env.DROPBOX_APP_KEY ?? "",
    client_secret: process.env.DROPBOX_APP_SECRET ?? "",
  });
  const res = await fetch("https://api.dropbox.com/oauth2/token", {
    method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded" },
    body,
    signal: AbortSignal.timeout(15000),
  });
  if (!res.ok) throw new Error("Dropbox did not accept the app token.");
  const parsed = (await res.json()) as { access_token?: string };
  if (!parsed.access_token) throw new Error("Dropbox did not return a token.");
  return parsed.access_token;
}

export async function createFolder(token: string, folder: string): Promise<string> {
  const res = await fetch("https://api.dropboxapi.com/2/files/create_folder_v2", {
    method: "POST",
    headers: { authorization: `Bearer ${token}`, "content-type": "application/json" },
    body: JSON.stringify({ path: folder, autorename: false }),
    signal: AbortSignal.timeout(15000),
  });
  if (res.status === 409) return "exists";
  if (!res.ok) throw new Error(`Dropbox did not create ${folder}.`);
  return "created";
}

export async function listFiles(token: string, folder: string): Promise<DropboxFile[]> {
  const res = await fetch("https://api.dropboxapi.com/2/files/list_folder", {
    method: "POST",
    headers: { authorization: `Bearer ${token}`, "content-type": "application/json" },
    body: JSON.stringify({ path: folder, recursive: false, limit: 200 }),
    signal: AbortSignal.timeout(20000),
  });
  if (res.status === 409) return [];
  if (!res.ok) throw new Error(`Dropbox did not list ${folder}.`);
  const parsed = (await res.json()) as { entries?: Array<Record<string, unknown>> };
  return (parsed.entries ?? [])
    .filter((entry) => entry[".tag"] === "file")
    .map((entry) => {
      const name = String(entry.name ?? "");
      const kind = SHEET.test(name) ? "sheet" : IMAGE.test(name) ? "image" : "";
      if (!kind) return null;
      return {
        name,
        path: String(entry.path_display ?? entry.path_lower ?? ""),
        size: Number(entry.size ?? 0) || 0,
        kind,
      } as DropboxFile;
    })
    .filter((row): row is DropboxFile => row !== null);
}

export async function downloadFile(token: string, filePath: string): Promise<Buffer> {
  const res = await fetch("https://content.dropboxapi.com/2/files/download", {
    method: "POST",
    headers: {
      authorization: `Bearer ${token}`,
      "Dropbox-API-Arg": JSON.stringify({ path: filePath }),
    },
    signal: AbortSignal.timeout(60000),
  });
  if (!res.ok) throw new Error("Dropbox did not download that file.");
  return Buffer.from(await res.arrayBuffer());
}

function cleanRoot(value: string): string {
  const text = value.trim().replace(/^\/+|\/+$/g, "").replace(/[\\]+/g, "/");
  if (!text || text.includes("..")) return "";
  return text
    .split("/")
    .map((part) => part.trim())
    .filter(Boolean)
    .join("/");
}

function cleanSegment(value: string): string {
  const text = value.trim().replace(/^\/+|\/+$/g, "").replace(/[\\]+/g, "/");
  if (!text || text.includes("..") || text.includes("/")) return "";
  return text;
}
