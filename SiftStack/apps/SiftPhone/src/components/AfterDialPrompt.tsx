import { useEffect, useState } from "react";

export type AfterDialDraft = {
  applyStatus: boolean;
  status: string;
  applyTag: boolean;
  tag: string;
  applyAttempts: boolean;
};

type Props = {
  ownerLabel: string;
  addressLabel: string;
  currentStatus: string | null;
  statusOptions: string[];
  tagOptions: string[];
  initial: AfterDialDraft;
  showStatus: boolean;
  showTag: boolean;
  showAttempts: boolean;
  phoneCount: number;
  saving?: boolean;
  error?: string | null;
  onConfirm: (draft: AfterDialDraft) => void;
  onSkip: () => void;
};

export function AfterDialPrompt({
  ownerLabel,
  addressLabel,
  currentStatus,
  statusOptions,
  tagOptions,
  initial,
  showStatus,
  showTag,
  showAttempts,
  phoneCount,
  saving,
  error,
  onConfirm,
  onSkip,
}: Props) {
  const [draft, setDraft] = useState<AfterDialDraft>(initial);

  useEffect(() => {
    setDraft(initial);
  }, [initial]);

  const statusChoices = statusOptions.includes(draft.status)
    ? statusOptions
    : draft.status
      ? [draft.status, ...statusOptions]
      : statusOptions;

  return (
    <div className="modal-backdrop" role="presentation">
      <div
        className="modal-card after-dial-modal"
        role="dialog"
        aria-labelledby="after-dial-title"
      >
        <h2 id="after-dial-title">Finish this property?</h2>
        <p>
          You’ve worked through every number shown for this contact
          {phoneCount ? ` (${phoneCount})` : ""}. Choose what to write back —
          defaults come from Focus settings.
        </p>
        <p className="muted">
          <strong className="pii">{ownerLabel}</strong>
          <br />
          <span className="pii">{addressLabel}</span>
        </p>

        <div className="after-dial-fields">
          {showStatus ? (
            <label className="after-dial-row">
              <input
                type="checkbox"
                checked={draft.applyStatus}
                onChange={(e) =>
                  setDraft((d) => ({ ...d, applyStatus: e.target.checked }))
                }
              />
              <span className="after-dial-row-body">
                <strong>Update property status</strong>
                <span className="hint">
                  Current: {currentStatus?.trim() || "—"}
                </span>
                <div className="input-wrap">
                  <select
                    value={draft.status}
                    disabled={!draft.applyStatus}
                    onChange={(e) =>
                      setDraft((d) => ({ ...d, status: e.target.value }))
                    }
                  >
                    <option value="">Select a status…</option>
                    {statusChoices.map((s) => (
                      <option key={s} value={s}>
                        {s}
                      </option>
                    ))}
                  </select>
                </div>
              </span>
            </label>
          ) : null}

          {showTag ? (
            <label className="after-dial-row">
              <input
                type="checkbox"
                checked={draft.applyTag}
                onChange={(e) =>
                  setDraft((d) => ({ ...d, applyTag: e.target.checked }))
                }
              />
              <span className="after-dial-row-body">
                <strong>Add property tag</strong>
                <span className="hint">Merged onto the property in DataSift</span>
                {tagOptions.length ? (
                  <div className="input-wrap" style={{ marginBottom: 8 }}>
                    <select
                      value=""
                      disabled={!draft.applyTag}
                      onChange={(e) => {
                        const t = e.target.value;
                        if (!t) return;
                        setDraft((d) => ({ ...d, tag: t }));
                      }}
                    >
                      <option value="">Pick from your tags…</option>
                      {tagOptions.map((t) => (
                        <option key={t} value={t}>
                          {t}
                        </option>
                      ))}
                    </select>
                  </div>
                ) : null}
                <div className="input-wrap">
                  <input
                    value={draft.tag}
                    disabled={!draft.applyTag}
                    placeholder="Tag name"
                    onChange={(e) =>
                      setDraft((d) => ({ ...d, tag: e.target.value }))
                    }
                  />
                </div>
              </span>
            </label>
          ) : null}

          {showAttempts ? (
            <label className="after-dial-row">
              <input
                type="checkbox"
                checked={draft.applyAttempts}
                onChange={(e) =>
                  setDraft((d) => ({ ...d, applyAttempts: e.target.checked }))
                }
              />
              <span className="after-dial-row-body">
                <strong>Increment call attempts</strong>
                <span className="hint">
                  One property-level counter for working through the shown
                  numbers
                </span>
              </span>
            </label>
          ) : null}
        </div>

        {error ? <div className="banner error">{error}</div> : null}

        <div className="row" style={{ marginTop: 16, justifyContent: "flex-end" }}>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={saving}
            onClick={onSkip}
          >
            Skip &amp; continue
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={saving}
            onClick={() => onConfirm(draft)}
          >
            {saving ? "Saving…" : "Apply & continue"}
          </button>
        </div>
      </div>
    </div>
  );
}
