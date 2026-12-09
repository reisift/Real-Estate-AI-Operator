import type { SiftAddress, SiftOwner, SiftProperty } from "../types";

export function digitsOnly(value: string): string {
  return value.replace(/\D/g, "");
}

/** Titles from Sift tags/lists, whether the payload uses strings or {title}. */
export function labelList(raw: unknown): string[] {
  if (!Array.isArray(raw)) return [];
  const out: string[] = [];
  for (const item of raw) {
    let label = "";
    if (typeof item === "string") label = item.trim();
    else if (item && typeof item === "object") {
      const row = item as Record<string, unknown>;
      label = String(row.title ?? row.name ?? row.label ?? "").trim();
    }
    if (label && !out.some((x) => x.toLowerCase() === label.toLowerCase())) {
      out.push(label);
    }
  }
  return out;
}

export function formatPhone(value: string): string {
  const d = digitsOnly(value);
  if (d.length === 11 && d.startsWith("1")) {
    return `+1 (${d.slice(1, 4)}) ${d.slice(4, 7)}-${d.slice(7)}`;
  }
  if (d.length === 10) {
    return `(${d.slice(0, 3)}) ${d.slice(3, 6)}-${d.slice(6)}`;
  }
  return value;
}

/**
 * Show a formatted number once. Append a friendly name only when it is not
 * just another formatting of the same digits.
 */
export function formatPhoneWithLabel(
  phoneNumber: string,
  friendlyName?: string | null,
): string {
  const formatted = formatPhone(phoneNumber);
  const name = friendlyName?.trim();
  if (!name) return formatted;
  if (digitsOnly(name) === digitsOnly(phoneNumber)) return formatted;
  if (name === formatted || name === phoneNumber) return formatted;
  return `${formatted} · ${name}`;
}

/** E.164-ish for Twilio US numbers */
export function toE164(value: string): string {
  const d = digitsOnly(value);
  if (d.length === 10) return `+1${d}`;
  if (d.length === 11 && d.startsWith("1")) return `+${d}`;
  if (value.trim().startsWith("+")) return `+${d}`;
  return value.trim();
}

export function formatSiftAddress(
  address: SiftAddress | string | null | undefined,
): string {
  if (!address) return "";
  if (typeof address === "string") return address.trim();
  const street = (address.street || "").trim();
  const city = (address.city || "").trim();
  const state = (address.state || "").trim();
  const zip = (address.postal_code || "").trim();
  const cityState = [city, state].filter(Boolean).join(", ");
  const locality = [cityState, zip].filter(Boolean).join(" ");
  return [street, locality].filter(Boolean).join(", ");
}

export function propertyAddress(p: SiftProperty): string {
  if (p.full_address && typeof p.full_address === "string") {
    return p.full_address;
  }
  const formatted = formatSiftAddress(p.address);
  return formatted || "Unknown address";
}

/** Street-only line for compact Focus queue rows. */
export function propertyStreet(p: SiftProperty): string {
  const addr = p.address;
  if (addr && typeof addr === "object" && addr.street?.trim()) {
    return addr.street.trim();
  }
  const full = propertyAddress(p);
  if (!full || full === "Unknown address") return "—";
  return full.split(",")[0]?.trim() || full;
}

export function mailingAddress(p: SiftProperty): string {
  return formatSiftAddress(p.owner?.address) || "—";
}

export function propertyStatusLabel(
  status: string | { title?: string } | null | undefined,
): string {
  if (!status) return "—";
  if (typeof status === "string") return status;
  return status.title || "—";
}

export function ownerName(owner?: SiftOwner | null): string {
  if (!owner) return "—";
  if (owner.full_name) return owner.full_name;
  if (owner.name) return owner.name;
  const person = [owner.first_name, owner.last_name].filter(Boolean).join(" ");
  if (person) return person;
  if (owner.company) return owner.company;
  return "—";
}

export function primaryPhone(p: SiftProperty): string {
  const fromList = p.owner?.phones?.[0]?.number;
  if (fromList) return formatPhone(fromList);
  if (p.owner?.primary_phone) return formatPhone(p.owner.primary_phone);
  return "—";
}
