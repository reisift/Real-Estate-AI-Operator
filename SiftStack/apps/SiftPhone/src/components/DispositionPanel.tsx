import { useMemo, useState } from "react";
import { api } from "../lib/api";
import {
  canonicalPropertyStatus,
  dispositionWritesNothing,
  phoneResultLabel,
} from "../lib/storage";
import { ownerName, propertyAddress } from "../lib/phone";
import type { DispositionMapping, SiftPhone, SiftProperty } from "../types";
import { useStore } from "../state/store";
import { SmsCompose } from "./SmsCompose";

type Props = {
  property: SiftProperty;
  dialedNumber: string | null;
  /** Called after a successful save. May receive a locally-updated property. */
  onSavedNext: (updatedProperty?: SiftProperty) => void;
  onPropertyUpdated?: (property: SiftProperty) => void;
  disabled?: boolean;
  /** Button label — Focus uses "Save & next number"; softphone popup uses "Save". */
  saveLabel?: string;
  compact?: boolean;
};

export function DispositionPanel({
  property,
  dialedNumber,
  onSavedNext,
  onPropertyUpdated,
  disabled,
  saveLabel = "Save & next",
  compact,
}: Props) {
  const { dispositions, statuses } = useStore();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showSms, setShowSms] = useState(false);

  const selected: DispositionMapping | null =
    dispositions.find((d) => d.id === selectedId) ?? null;

  const resolvedPropertyStatus = useMemo(
    () =>
      selected
        ? canonicalPropertyStatus(selected.propertyStatus, statuses)
        : null,
    [selected, statuses],
  );

  const preview = useMemo(() => {
    if (!selected) return null;
    const lines: string[] = [];
    if (resolvedPropertyStatus) {
      lines.push(`Property status → ${resolvedPropertyStatus}`);
    }
    if (selected.phoneStatus && dialedNumber) {
      lines.push(
        `Phone ${dialedNumber} → ${phoneResultLabel(selected.phoneStatus)}`,
      );
    } else if (selected.phoneStatus) {
      lines.push(
        `Phone status → ${phoneResultLabel(selected.phoneStatus)} (no dialed number)`,
      );
    }
    if (selected.propertyTags.length) {
      lines.push(`Property tags → ${selected.propertyTags.join(", ")}`);
    }
    if (selected.phoneTags.length) {
      lines.push(`Phone tags → ${selected.phoneTags.join(", ")}`);
    }
    const body = [selected.notePrefix, note].filter(Boolean).join(" — ");
    if (body) {
      lines.push(
        `Note → ${body}${selected.addOwnerNote ? " (property + owner)" : " (property)"}`,
      );
    } else if (selected.requirePropertyNote) {
      lines.push("Note → required");
    }
    return lines;
  }, [selected, resolvedPropertyStatus, dialedNumber, note]);

  async function saveAndNext() {
    if (!selected) return;
    if (selected.requirePropertyNote && !note.trim() && !selected.notePrefix) {
      setError("This disposition requires a property note.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      // "No disposition" — advance without writing anything to Sift.
      if (dispositionWritesNothing(selected) && !note.trim()) {
        setSelectedId(null);
        setNote("");
        onSavedNext(property);
        return;
      }

      let nextProperty: SiftProperty = { ...property };
      if (resolvedPropertyStatus) {
        await api.setStatus(property.uuid, resolvedPropertyStatus);
        nextProperty = { ...nextProperty, status: resolvedPropertyStatus };
      }
      const message = [selected.notePrefix, note].filter(Boolean).join(" — ");
      if (message) {
        await api.addNote(property.uuid, message);
        if (selected.addOwnerNote && property.owner?.uuid) {
          await api.addOwnerNote(property.owner.uuid, message);
        }
      }
      const ownerUuid = property.owner?.uuid;
      if (ownerUuid && dialedNumber && (selected.phoneStatus || selected.phoneTags.length)) {
        const existing = property.owner?.phones ?? [];
        const phones = mergePhoneUpdate(
          existing,
          dialedNumber,
          selected.phoneStatus,
          selected.phoneTags,
        );
        try {
          await api.upsertPhones(ownerUuid, phones);
        } catch {
          if (selected.phoneStatus) {
            await api.phoneStatus(ownerUuid, {
              number: dialedNumber,
              status: selected.phoneStatus,
            });
          }
        }
        nextProperty = {
          ...nextProperty,
          owner: {
            ...nextProperty.owner,
            uuid: ownerUuid,
            phones: phones.map((p) => ({
              number: String(p.number),
              type: String(p.type ?? "UNKNOWN"),
              status: String(p.status ?? "UNKNOWN"),
              is_connected:
                typeof p.is_connected === "boolean" ? p.is_connected : null,
              tags: Array.isArray(p.tags) ? (p.tags as string[]) : [],
            })),
          },
        };
      }
      onPropertyUpdated?.(nextProperty);
      setSelectedId(null);
      setNote("");
      onSavedNext(nextProperty);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className={compact ? "softphone-disp" : "panel panel-pad"}>
      <h3 style={{ marginTop: 0 }}>{compact ? "How did the call go?" : "Disposition"}</h3>
      {!compact ? (
        <p className="muted" style={{ marginTop: 0 }}>
          Preview Sift updates, then save. SiftPhone stages the next number —
          it never auto-dials.
        </p>
      ) : null}

      {error ? <div className="banner error">{error}</div> : null}

      <div className="outcome-grid">
        {dispositions.map((d) => (
          <button
            key={d.id}
            type="button"
            className={`outcome ${selectedId === d.id ? "selected" : ""}`}
            onClick={() => setSelectedId(d.id)}
            disabled={disabled}
          >
            {d.name}
          </button>
        ))}
      </div>

      <div className="field" style={{ marginTop: "0.85rem" }}>
        <label htmlFor="note">
          Property note
          {selected?.requirePropertyNote ? " (required)" : " (optional)"}
        </label>
        <textarea
          id="note"
          className="pii"
          value={note}
          disabled={disabled}
          onChange={(e) => setNote(e.target.value)}
          placeholder="Optional call notes…"
        />
      </div>

      {selected && dispositionWritesNothing(selected) && !note.trim() ? (
        <div className="preview">
          <strong>No Sift updates</strong>
          <p className="muted" style={{ margin: "0.4rem 0 0" }}>
            Continues to the next number without writing back.
          </p>
        </div>
      ) : preview ? (
        <div className="preview">
          <strong>Will write to Sift</strong>
          <ul style={{ margin: "0.4rem 0 0", paddingLeft: "1.1rem" }}>
            {preview.map((line) => (
              <li
                key={line}
                className={
                  line.startsWith("Phone ") || line.startsWith("Note →")
                    ? "pii"
                    : undefined
                }
              >
                {line}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <div className="row" style={{ marginTop: "0.85rem" }}>
        <button
          className="btn btn-secondary"
          type="button"
          disabled={disabled || !dialedNumber}
          onClick={() => setShowSms((v) => !v)}
        >
          {showSms ? "Hide text" : "Text this number"}
        </button>
        <button
          className="btn btn-primary"
          type="button"
          disabled={!selected || saving || disabled}
          onClick={() => void saveAndNext()}
        >
          {saving ? "Saving…" : saveLabel}
        </button>
      </div>

      {showSms && dialedNumber ? (
        <div style={{ marginTop: 12 }}>
          <SmsCompose
            toNumber={dialedNumber}
            firstName={
              property.owner?.first_name ||
              ownerName(property.owner).split(" ")[0]
            }
            address={propertyAddress(property)}
            company={property.owner?.company}
            compact
          />
        </div>
      ) : null}
    </div>
  );
}

function mergePhoneUpdate(
  phones: SiftPhone[],
  number: string,
  status: string | null,
  extraTags: string[],
): Array<Record<string, unknown>> {
  const normalized = number.replace(/\D/g, "");
  let hit = false;
  const next = phones.map((p) => {
    const match = p.number.replace(/\D/g, "") === normalized;
    if (match) hit = true;
    const tags = match
      ? Array.from(new Set([...(p.tags ?? []), ...extraTags]))
      : (p.tags ?? []);
    return {
      number: p.number,
      type: p.type ?? "UNKNOWN",
      status: match && status ? status : p.status ?? "UNKNOWN",
      is_connected: p.is_connected ?? null,
      tags,
    };
  });
  if (!hit) {
    next.push({
      number,
      type: "UNKNOWN",
      status: status ?? "UNKNOWN",
      is_connected: null,
      tags: extraTags,
    });
  }
  return next;
}
