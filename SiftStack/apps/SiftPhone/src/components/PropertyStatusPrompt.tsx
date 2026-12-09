type Props = {
  ownerLabel: string;
  addressLabel: string;
  currentStatus: string | null | undefined;
  proposedStatus: string;
  saving?: boolean;
  error?: string | null;
  onConfirm: () => void;
  onSkip: () => void;
};

export function PropertyStatusPrompt({
  ownerLabel,
  addressLabel,
  currentStatus,
  proposedStatus,
  saving,
  error,
  onConfirm,
  onSkip,
}: Props) {
  const current = currentStatus?.trim() || "—";
  const alreadySame =
    currentStatus &&
    currentStatus.trim().toLowerCase() === proposedStatus.trim().toLowerCase();

  return (
    <div className="modal-backdrop" role="presentation">
      <div
        className="modal-card call-attempts-modal"
        role="dialog"
        aria-labelledby="property-status-title"
      >
        <h2 id="property-status-title">Update property status?</h2>
        <p>
          You’ve worked through every number shown for this contact. Set the
          property status to <strong>{proposedStatus}</strong>?
        </p>
        <p className="muted">
          <strong className="pii">{ownerLabel}</strong>
          <br />
          <span className="pii">{addressLabel}</span>
        </p>
        <p className="hint">
          Current status: <strong>{current}</strong>
          {alreadySame
            ? " — already matches your default. Confirm to keep it, or skip."
            : ` → ${proposedStatus}`}
        </p>
        {error ? <div className="banner error">{error}</div> : null}
        <div className="row" style={{ marginTop: 16, justifyContent: "flex-end" }}>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={saving}
            onClick={onSkip}
          >
            Keep current status
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={saving}
            onClick={onConfirm}
          >
            {saving
              ? "Saving…"
              : alreadySame
                ? "Keep & continue"
                : `Set to ${proposedStatus}`}
          </button>
        </div>
      </div>
    </div>
  );
}
