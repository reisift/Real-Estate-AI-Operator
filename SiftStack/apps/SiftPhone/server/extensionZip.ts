import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { crc32 } from "node:zlib";

const EXTENSION_DIR = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "../extension",
);

function u16(value: number): Buffer {
  const buf = Buffer.alloc(2);
  buf.writeUInt16LE(value);
  return buf;
}

function u32(value: number): Buffer {
  const buf = Buffer.alloc(4);
  buf.writeUInt32LE(value >>> 0);
  return buf;
}

/** Zip entries sit at the archive root so unzip does not hide manifest.json one folder down. */
function zipStore(files: { name: string; data: Buffer }[]): Buffer {
  const locals: Buffer[] = [];
  const centrals: Buffer[] = [];
  let offset = 0;
  for (const file of files) {
    const name = Buffer.from(file.name, "utf8");
    const crc = crc32(file.data);
    const local = Buffer.concat([
      u32(0x04034b50),
      u16(20),
      u16(0),
      u16(0),
      u16(0),
      u16(0),
      u32(crc),
      u32(file.data.length),
      u32(file.data.length),
      u16(name.length),
      u16(0),
      name,
      file.data,
    ]);
    locals.push(local);
    centrals.push(
      Buffer.concat([
        u32(0x02014b50),
        u16(20),
        u16(20),
        u16(0),
        u16(0),
        u16(0),
        u16(0),
        u32(crc),
        u32(file.data.length),
        u32(file.data.length),
        u16(name.length),
        u16(0),
        u16(0),
        u16(0),
        u16(0),
        u32(0),
        u32(offset),
        name,
      ]),
    );
    offset += local.length;
  }
  const centralDir = Buffer.concat(centrals);
  return Buffer.concat([
    ...locals,
    centralDir,
    Buffer.concat([
      u32(0x06054b50),
      u16(0),
      u16(0),
      u16(files.length),
      u16(files.length),
      u32(centralDir.length),
      u32(offset),
      u16(0),
    ]),
  ]);
}

function headerOrigin(value: string): string {
  if (!value) return "";
  try {
    return new URL(value).origin;
  } catch {
    return "";
  }
}

/** The phone that served the download. On Fly that is this app's public address, whatever the app was named. */
export function downloadOrigin(originHeader: string, refererHeader: string, publicBase: string): string {
  const hosted = headerOrigin(publicBase);
  if (hosted.startsWith("https:") && allowedOrigin(hosted)) return hosted;
  const fromBrowser = headerOrigin(originHeader) || headerOrigin(refererHeader);
  if (fromBrowser && allowedOrigin(fromBrowser)) return fromBrowser;
  const flyApp = process.env.FLY_APP_NAME?.trim();
  if (flyApp) return `https://${flyApp}.fly.dev`;
  return "http://localhost:5173";
}

function allowedOrigin(origin: string): boolean {
  let url: URL;
  try {
    url = new URL(origin);
  } catch {
    return false;
  }
  const local = url.hostname === "localhost" || url.hostname === "127.0.0.1";
  if (url.protocol === "http:") return local;
  return url.protocol === "https:";
}

function withOrigin(manifestText: string, origin: string): string {
  const manifest = JSON.parse(manifestText) as {
    host_permissions: string[];
    content_scripts: { matches: string[]; js: string[] }[];
  };
  const pattern = `${origin}/*`;
  if (!manifest.host_permissions.includes(pattern)) manifest.host_permissions.push(pattern);
  for (const script of manifest.content_scripts) {
    if (script.js.includes("softphone.js") && !script.matches.includes(pattern)) {
      script.matches.push(pattern);
    }
  }
  return JSON.stringify(manifest, null, 2);
}

export function buildExtensionZip(origin: string): Buffer {
  const names = readdirSync(EXTENSION_DIR).filter(
    (name) => name.endsWith(".js") || name.endsWith(".json"),
  );
  if (!names.includes("manifest.json")) {
    throw new Error("extension/manifest.json is missing.");
  }
  return zipStore(
    names.map((name) => {
      if (name === "manifest.json") {
        return {
          name,
          data: Buffer.from(withOrigin(readFileSync(path.join(EXTENSION_DIR, name), "utf8"), origin)),
        };
      }
      if (name === "config.json") {
        return { name, data: Buffer.from(JSON.stringify({ softphoneOrigin: origin })) };
      }
      return { name, data: readFileSync(path.join(EXTENSION_DIR, name)) };
    }),
  );
}
