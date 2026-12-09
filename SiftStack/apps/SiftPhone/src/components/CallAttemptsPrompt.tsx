type Props = {
  ownerLabel: string;
  addressLabel: string;
  phoneCount: number;
  saving?: boolean;
  error?: string | null;
  onConfirm: () => void;
  onSkip: () => void;
};

export function CallAttemptsPrompt({
  ownerLabel,
  addressLabel,
  phoneCount,
  saving,
  error,
  onConfirm,
  onSkip,
}: Props) {
  return (
    <div className="modal-backdrop" role="presentation">
      <div
        className="modal-card call-attempts-modal"
        role="dialog"
        aria-labelledby="call-attempts-title"
      >
        <h2 id="call-attempts-title">Increment call attempts?</h2>
        <p>
          You’ve worked through every number shown for this contact in Focus
          mode
          {phoneCount ? ` (${phoneCount})` : ""}.
        </p>
        <p className="muted">
          <strong className="pii">{ownerLabel}</strong>
          <br />
          <span className="pii">{addressLabel}</span>
        </p>
        <p className="hint">
          One call attempt per property when all Focus-visible numbers are
          dialed or skipped — not one attempt per individual dial.
        </p>
        {error ? <div className="banner error">{error}</div> : null}
        <div className="row" style={{ marginTop: 16, justifyContent: "flex-end" }}>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={saving}
            onClick={onSkip}
          >
            Not now
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={saving}
            onClick={onConfirm}
          >
            {saving ? "Saving…" : "Yes, increment"}
          </button>
        </div>
      </div>
    </div>
  );
}
