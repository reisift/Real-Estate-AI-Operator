/**If this, do that. A row set to Off does nothing. The upload does not run these yet. */

import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";

export type PickKind = "" | "status" | "tag" | "phone" | "preset";

export type DoOption = { id: string; label: string; pick: PickKind };

export type WhenOption = { id: string; label: string; dos: DoOption[] };

const off: DoOption = { id: "off", label: "Off", pick: "" };
const leave: DoOption = { id: "leave", label: "Leave it", pick: "" };
const flag: DoOption = { id: "flag", label: "Flag the row", pick: "" };
const stop: DoOption = { id: "stop", label: "Stop the row", pick: "" };
const setStatus: DoOption = { id: "set_status", label: "Set status", pick: "status" };
const addTag: DoOption = { id: "add_tag", label: "Add tag", pick: "tag" };
const phoneTag: DoOption = { id: "phone_tag", label: "Phone tag", pick: "phone" };
const task: DoOption = { id: "task", label: "Task preset", pick: "preset" };
const keepStatus: DoOption = { id: "leave", label: "Leave the status", pick: "status" };
const updateMailing: DoOption = { id: "update_mailing", label: "Update the mailing", pick: "" };

export const WHENS: WhenOption[] = [
  { id: "status_keep", label: "Status is one to keep", dos: [off, keepStatus] },
  { id: "listed", label: "Record shows listed", dos: [off, setStatus] },
  { id: "lead_correct", label: "Lead with a Correct phone", dos: [off, task] },
  { id: "lead_no_phone", label: "Lead with no Correct phone", dos: [off, setStatus, addTag, flag] },
  { id: "correct_not_lead", label: "Correct phone, not a lead", dos: [off, setStatus, phoneTag] },
  { id: "owner_current", label: "Owner name already matches", dos: [leave] },
  { id: "owner_mailing", label: "Same owner, mailing is new and free", dos: [off, leave, updateMailing, flag] },
  { id: "owner_swap", label: "Name is not on the deed, mailing is free", dos: [off, leave, flag, stop] },
  { id: "owner_modal", label: "Mailing already belongs to another owner", dos: [off, leave, flag, stop] },
  { id: "owner_lookup", label: "Owner needs a mailing lookup first", dos: [off, flag, stop] },
];

const WHEN_IDS = new Set(WHENS.map((row) => row.id));

export type Rule = { id: string; when: string; do: string; value: string };

type Legacy = {
  keep?: unknown;
  leadCorrectPreset?: unknown;
  leadMissingStatus?: unknown;
  leadMissingTag?: unknown;
  correctPhoneStatus?: unknown;
  correctPhoneTag?: unknown;
  listedStatus?: unknown;
};

function text(value: unknown, max = 80): string {
  return String(value ?? "").trim().slice(0, max);
}

function whenOf(id: string): WhenOption | undefined {
  return WHENS.find((row) => row.id === id);
}

function cleanDo(when: string, action: string): { do: string; pick: PickKind } {
  const found = whenOf(when)?.dos.find((row) => row.id === action);
  return found ? { do: found.id, pick: found.pick } : { do: "off", pick: "" };
}

export function defaults(): Rule[] {
  return WHENS.map((row) => ({
    id: row.id,
    when: row.id,
    do: row.id === "owner_current" ? "leave" : "off",
    value: "",
  }));
}

function fromLegacy(body: Legacy): Rule[] {
  const rules = defaults().filter((row) => row.when !== "status_keep");
  const keep = Array.isArray(body.keep) ? body.keep.map((item) => text(item)).filter(Boolean) : [];
  keep.forEach((name, index) => {
    rules.unshift({ id: `status_keep-${index + 1}`, when: "status_keep", do: "leave", value: name });
  });
  if (!keep.length) rules.unshift({ id: "status_keep", when: "status_keep", do: "off", value: "" });
  const set = (id: string, action: string, value: string) => {
    const row = rules.find((item) => item.id === id);
    if (row && value) {
      row.do = action;
      row.value = value;
    }
  };
  set("listed", "set_status", text(body.listedStatus));
  set("lead_correct", "task", text(body.leadCorrectPreset));
  set("lead_no_phone", "set_status", text(body.leadMissingStatus));
  if (text(body.leadMissingTag)) {
    rules.push({ id: "lead_no_phone-tag", when: "lead_no_phone", do: "add_tag", value: text(body.leadMissingTag) });
  }
  set("correct_not_lead", "set_status", text(body.correctPhoneStatus));
  if (text(body.correctPhoneTag)) {
    rules.push({
      id: "correct_not_lead-phone",
      when: "correct_not_lead",
      do: "phone_tag",
      value: text(body.correctPhoneTag),
    });
  }
  return rules;
}

export function normalize(body: unknown): { rules: Rule[] } {
  if (!body || typeof body !== "object") return { rules: defaults() };
  const record = body as { rules?: unknown } & Legacy;
  const source = Array.isArray(record.rules) ? record.rules : "keep" in record ? fromLegacy(record) : null;
  if (!source) return { rules: defaults() };
  const rules: Rule[] = [];
  for (const raw of source.slice(0, 40)) {
    if (!raw || typeof raw !== "object") continue;
    const row = raw as Partial<Rule>;
    const when = text(row.when, 40);
    if (!WHEN_IDS.has(when)) continue;
    const action = cleanDo(when, text(row.do, 40));
    rules.push({
      id: text(row.id, 40) || `${when}-${rules.length + 1}`,
      when,
      do: action.do,
      value: action.pick ? text(row.value) : "",
    });
  }
  return { rules };
}

export function readRules(file: string): { rules: Rule[] } {
  if (!existsSync(file)) return { rules: defaults() };
  try {
    return normalize(JSON.parse(readFileSync(file, "utf8")));
  } catch {
    return { rules: defaults() };
  }
}

export function writeRules(file: string, rules: { rules: Rule[] }) {
  mkdirSync(path.dirname(file), { recursive: true });
  writeFileSync(file, JSON.stringify(rules, null, 2));
}
