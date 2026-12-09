import { useEffect, useMemo, useState } from "react";
import {
  DEFAULT_DISPOSITIONS,
  dispositionWritesNothing,
  phoneResultLabel,
} from "../lib/storage";
import { useStore } from "../state/store";
import type { DispositionIcon, DispositionMapping, PhoneResult } from "../types";

const PHONE_OPTIONS: { value: PhoneResult; label: string }[] = [
  { value: "CORRECT", label: "Correct" },
  { value: "WRONG", label: "Wrong" },
  { value: "DEAD", label: "Dead" },
  { value: "UNKNOWN", label: "Unknown / no answer" },
  { value: "DNC_correct", label: "DNC · Correct" },
  { value: "DNC_wrong", label: "DNC · Wrong" },
  { value: "DNC_unknown", label: "DNC · Unknown" },
  { value: null, label: "No change" },
];

const ICON_OPTIONS: { value: DispositionIcon; label: string }[] = [
  { value: "flag", label: "Flag" },
  { value: "phone", label: "Phone" },
  { value: "phone-missed", label: "Phone off" },
  { value: "ban", label: "Ban" },
  { value: "skip", label: "Skip" },
];

function emptyDraft(): DispositionMapping {
  return {
    id: `custom-${Date.now()}`,
    name: "New disposition",
    icon: "flag",
    phoneStatus: "CORRECT",
    propertyStatus: null,
    requirePropertyNote: false,
    addOwnerNote: false,
    propertyTags: [],
    phoneTags: [],
    notePrefix: "",
  };
}

export function DispositionSettings() {
  const {
    dispositions,
    setDispositions,
    statuses,
    loadStatuses,
    phoneTags,
    loadPhoneTags,
    session,
  } = useStore();
  const [selectedId, setSelectedId] = useState(dispositions[0]?.id ?? "");
  const [draft, setDraft] = useState<DispositionMapping | null>(
    dispositions[0] ?? null,
  );
  const [tagInput, setTagInput] = useState("");
  const [phoneTagInput, setPhoneTagInput] = useState("");
  const [creating, setCreating] = useState(false);

  useEffect(() => {
    if (session?.siftConnected || session?.demoMode) {
      void loadStatuses().catch(() => undefined);
      void loadPhoneTags().catch(() => undefined);
    }
  }, [session, loadStatuses, loadPhoneTags]);

  useEffect(() => {
    const current = dispositions.find((d) => d.id === selectedId);
    if (current && !creating)
      setDraft({
        ...current,
        propertyTags: [...current.propertyTags],
        phoneTags: [...current.phoneTags],
      });
  }, [dispositions, selectedId, creating]);

  const saved = dispositions.find((d) => d.id === selectedId) ?? null;
  const dirty = useMemo(() => {
    if (!draft || !saved || creating) return Boolean(draft);
    return JSON.stringify(draft) !== JSON.stringify(saved);
  }, [draft, saved, creating]);

  const statusOptions = useMemo(() => {
    const base = statuses.length
      ? statuses
      : [
          "new_lead",
          "not_interested",
          "follow_up",
          "Warm Lead",
          "Hot Lead",
          "Cold Lead",
          "listed",
          "sold",
          "No Contact New Lead",
        ];
    return base;
  }, [statuses]);

  function selectExisting(id: string) {
    setCreating(false);
    setSelectedId(id);
    const found = dispositions.find((d) => d.id === id);
    if (found) {
      setDraft({
        ...found,
        propertyTags: [...found.propertyTags],
        phoneTags: [...found.phoneTags],
      });
    }
  }

  function startCreate() {
    const next = emptyDraft();
    setCreating(true);
    setSelectedId(next.id);
    setDraft(next);
    setTagInput("");
    setPhoneTagInput("");
  }

  function cancelEdit() {
    if (creating) {
      setCreating(false);
      const first = dispositions[0];
      if (first) selectExisting(first.id);
      else setDraft(null);
      return;
    }
    if (saved) {
      setDraft({
        ...saved,
        propertyTags: [...saved.propertyTags],
        phoneTags: [...saved.phoneTags],
      });
    }
  }

  function saveMapping() {
    if (!draft || !draft.name.trim()) return;
    const cleaned: DispositionMapping = {
      ...draft,
      name: draft.name.trim(),
      propertyStatus: draft.propertyStatus?.trim() || null,
      propertyTags: draft.propertyTags.map((t) => t.trim()).filter(Boolean),
      phoneTags: draft.phoneTags.map((t) => t.trim()).filter(Boolean),
      notePrefix: draft.notePrefix?.trim() || undefined,
    };
    if (creating) {
      setDispositions([...dispositions, cleaned]);
      setCreating(false);
      setSelectedId(cleaned.id);
    } else {
      setDispositions(
        dispositions.map((d) => (d.id === cleaned.id ? cleaned : d)),
      );
    }
    setDraft(cleaned);
  }

  function resetDefaults() {
    if (
      !window.confirm(
        "Reset all dispositions to SiftPhone defaults? Custom mappings will be removed.",
      )
    ) {
      return;
    }
    const next = DEFAULT_DISPOSITIONS.map((d) => ({
      ...d,
      propertyTags: [...d.propertyTags],
      phoneTags: [...d.phoneTags],
    }));
    setDispositions(next);
    setCreating(false);
    setSelectedId(next[0]?.id ?? "");
    setDraft(next[0] ?? null);
  }

  function patchDraft(patch: Partial<DispositionMapping>) {
    setDraft((prev) => (prev ? { ...prev, ...patch } : prev));
  }

  function addPropertyTag() {
    const t = tagInput.trim();
    if (!t || !draft || draft.propertyTags.includes(t)) return;
    patchDraft({ propertyTags: [...draft.propertyTags, t] });
    setTagInput("");
  }

  function addPhoneTag() {
    const t = phoneTagInput.trim();
    if (!t || !draft || draft.phoneTags.includes(t)) return;
    patchDraft({ phoneTags: [...draft.phoneTags, t] });
    setPhoneTagInput("");
  }

  const writeSummary = useMemo(() => {
    if (!draft) return "";
    if (dispositionWritesNothing(draft)) {
      return "Writes nothing and advances. It never changes a phone, property, tag, or note.";
    }
    const bits = [
      `Called phone → ${draft.phoneStatus ? phoneResultLabel(draft.phoneStatus) : "No change"}`,
      `Property status → ${draft.propertyStatus || "No change"}`,
    ];
    if (!draft.propertyTags.length && !draft.phoneTags.length && !draft.requirePropertyNote && !draft.addOwnerNote) {
      bits.push("No tags or notes added");
    } else {
      if (draft.propertyTags.length) bits.push(`Property tags → ${draft.propertyTags.join(", ")}`);
      if (draft.phoneTags.length) bits.push(`Phone tags → ${draft.phoneTags.join(", ")}`);
      if (draft.requirePropertyNote || draft.addOwnerNote) {
        bits.push(
          `Notes →${draft.requirePropertyNote ? " property" : ""}${
            draft.requirePropertyNote && draft.addOwnerNote ? " +" : ""
          }${draft.addOwnerNote ? " owner" : ""}`,
        );
      }
    }
    return bits.join(" · ");
  }, [draft]);

  return (
    <div className="disp-page">
      <div className="disp-intro">
        <div>
          <h2>Dispositions</h2>
          <p>Local mappings · Changes apply to future saved outcomes only.</p>
        </div>
      </div>

      <div className="disp-layout">
        <aside className="disp-list-card">
          <div className="disp-list-head">
            <strong>Your dispositions · {dispositions.length}</strong>
          </div>

          <div className="disp-list">
            {dispositions.map((d) => (
              <button
                key={d.id}
                type="button"
                className={`disp-list-item ${!creating && selectedId === d.id ? "active" : ""}`}
                onClick={() => selectExisting(d.id)}
              >
                <span className="disp-list-name">{d.name}</span>
              </button>
            ))}
            {creating ? (
              <button type="button" className="disp-list-item active" disabled>
                <span className="disp-list-name">{draft?.name || "New disposition"}</span>
              </button>
            ) : null}
          </div>

          <div className="disp-list-foot">
            <button
              type="button"
              className="btn btn-secondary"
              onClick={startCreate}
            >
              Add
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={resetDefaults}
            >
              Reset defaults
            </button>
          </div>
        </aside>

        <section className="disp-editor-card">
          {!draft ? (
            <p className="muted">Add a disposition to get started.</p>
          ) : (
            <>
              <div className="disp-editor-head">
                <div>
                  <h3>{creating ? "New disposition" : draft.name}</h3>
                  <p>
                    {dispositionWritesNothing(draft)
                      ? "No disposition writes nothing and advances. It never changes a phone, property, tag, or note."
                      : "Edit this outcome mapping."}
                  </p>
                </div>
              </div>

              <div className="disp-form-grid">
                <div className="field">
                  <label htmlFor="disp-name">Name</label>
                  <div className="input-wrap">
                    <input
                      id="disp-name"
                      value={draft.name}
                      onChange={(e) => patchDraft({ name: e.target.value })}
                      placeholder="e.g. DNC · Correct"
                    />
                  </div>
                </div>

                <div className="field">
                  <label htmlFor="disp-icon">Icon</label>
                  <div className="input-wrap">
                    <select
                      id="disp-icon"
                      value={draft.icon}
                      onChange={(e) =>
                        patchDraft({ icon: e.target.value as DispositionIcon })
                      }
                    >
                      {ICON_OPTIONS.map((o) => (
                        <option key={o.value} value={o.value}>
                          {o.label}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="field">
                  <label htmlFor="phone-result">Phone status</label>
                  <div className="input-wrap">
                    <select
                      id="phone-result"
                      value={draft.phoneStatus ?? ""}
                      onChange={(e) =>
                        patchDraft({
                          phoneStatus: (e.target.value || null) as PhoneResult,
                        })
                      }
                    >
                      {PHONE_OPTIONS.map((o) => (
                        <option key={String(o.value)} value={o.value ?? ""}>
                          {o.label}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="field">
                  <label htmlFor="prop-status">Property status</label>
                  <div className="input-wrap">
                    <select
                      id="prop-status"
                      value={draft.propertyStatus ?? ""}
                      onChange={(e) =>
                        patchDraft({
                          propertyStatus: e.target.value || null,
                        })
                      }
                    >
                      <option value="">No change</option>
                      {statusOptions.map((s) => (
                        <option key={s} value={s}>
                          {s}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
              </div>

              <p className="hint disp-sift-hint">
                Sift value: {draft.phoneStatus ?? "null"} · Options: Correct,
                Wrong, Dead, Unknown/no answer, DNC · Correct / Wrong / Unknown,
                No change.
              </p>

              <div className="disp-toggle-grid">
                <div className="sift-toggle-row">
                  <div>
                    <strong>Note required</strong>
                  </div>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={draft.requirePropertyNote}
                    className={`sift-toggle ${draft.requirePropertyNote ? "is-on" : ""}`}
                    onClick={() =>
                      patchDraft({
                        requirePropertyNote: !draft.requirePropertyNote,
                      })
                    }
                  >
                    <span className="sift-toggle-thumb" />
                  </button>
                </div>
                <div className="sift-toggle-row">
                  <div>
                    <strong>Add owner note</strong>
                  </div>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={draft.addOwnerNote}
                    className={`sift-toggle ${draft.addOwnerNote ? "is-on" : ""}`}
                    onClick={() =>
                      patchDraft({ addOwnerNote: !draft.addOwnerNote })
                    }
                  >
                    <span className="sift-toggle-thumb" />
                  </button>
                </div>
              </div>

              <div className="disp-form-grid">
                <div className="field">
                  <label>Property tags</label>
                  <div className="tag-row">
                    <div className="input-wrap">
                      <input
                        value={tagInput}
                        onChange={(e) => setTagInput(e.target.value)}
                        placeholder={
                          draft.propertyTags.length
                            ? draft.propertyTags.join(", ")
                            : "No tags"
                        }
                        onKeyDown={(e) => {
                          if (e.key === "Enter") {
                            e.preventDefault();
                            addPropertyTag();
                          }
                        }}
                      />
                    </div>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={addPropertyTag}
                    >
                      Add
                    </button>
                  </div>
                  <div className="tag-chips">
                    {draft.propertyTags.map((t) => (
                      <button
                        key={t}
                        type="button"
                        className="tag-chip"
                        onClick={() =>
                          patchDraft({
                            propertyTags: draft.propertyTags.filter((x) => x !== t),
                          })
                        }
                      >
                        {t} ×
                      </button>
                    ))}
                  </div>
                </div>

                <div className="field">
                  <label>Phone tags</label>
                  {phoneTags.length ? (
                    <div className="tag-row" style={{ marginBottom: 8 }}>
                      <div className="input-wrap">
                        <select
                          value=""
                          onChange={(e) => {
                            const t = e.target.value;
                            if (!t || !draft) return;
                            if (draft.phoneTags.includes(t)) return;
                            patchDraft({
                              phoneTags: [...draft.phoneTags, t],
                            });
                          }}
                        >
                          <option value="">Pick from your Sift phone tags…</option>
                          {phoneTags.map((t) => (
                            <option key={t} value={t}>
                              {t}
                            </option>
                          ))}
                        </select>
                      </div>
                    </div>
                  ) : null}
                  <div className="tag-row">
                    <div className="input-wrap">
                      <input
                        value={phoneTagInput}
                        onChange={(e) => setPhoneTagInput(e.target.value)}
                        placeholder={
                          draft.phoneTags.length
                            ? draft.phoneTags.join(", ")
                            : "No tags"
                        }
                        onKeyDown={(e) => {
                          if (e.key === "Enter") {
                            e.preventDefault();
                            addPhoneTag();
                          }
                        }}
                      />
                    </div>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={addPhoneTag}
                    >
                      Add
                    </button>
                  </div>
                  <div className="tag-chips">
                    {draft.phoneTags.map((t) => (
                      <button
                        key={t}
                        type="button"
                        className="tag-chip"
                        onClick={() =>
                          patchDraft({
                            phoneTags: draft.phoneTags.filter((x) => x !== t),
                          })
                        }
                      >
                        {t} ×
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              <div className="field">
                <label htmlFor="note-prefix">Note prefix</label>
                <div className="input-wrap">
                  <input
                    id="note-prefix"
                    value={draft.notePrefix ?? ""}
                    onChange={(e) => patchDraft({ notePrefix: e.target.value })}
                    placeholder="Optional prefix for disposition notes"
                  />
                </div>
              </div>

              <div className="disp-preview">
                <p className="disp-preview-title">Will write to Sift</p>
                <p className="disp-preview-copy">{writeSummary}</p>
              </div>

              <div className="disp-editor-actions">
                <div className="row">
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={saveMapping}
                    disabled={!dirty || !draft.name.trim()}
                  >
                    Save mapping
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={cancelEdit}
                    disabled={!dirty && !creating}
                  >
                    Cancel
                  </button>
                </div>
              </div>

              <p className="hint" style={{ marginTop: 12 }}>
                No disposition writes nothing and advances. It never changes a
                phone, property, tag, or note.
              </p>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
