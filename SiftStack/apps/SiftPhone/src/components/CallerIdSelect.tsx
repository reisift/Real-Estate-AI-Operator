import { formatPhone } from "../lib/phone";
import { useStore } from "../state/store";
import { useAllowedVoiceNumbers } from "../state/team";

type Props = {
  id?: string;
  label?: string;
  className?: string;
  compact?: boolean;
};

/** Dropdown to choose which Twilio number SoftPhone dials from. */
export function CallerIdSelect({
  id = "caller-id",
  label = "Ready to call from",
  className = "",
  compact,
}: Props) {
  const { session, selectNumber, refreshNumbers, refreshingNumbers } =
    useStore();

  const numbers = useAllowedVoiceNumbers();
  const value = session?.twilio?.callerId ?? "";
  const connected = Boolean(session?.twilioConnected && !session?.demoMode);

  if (!session) return null;

  const showLabelRow = Boolean(label?.trim()) || !compact;

  return (
    <div className={`caller-id-select ${compact ? "is-compact" : ""} ${className}`.trim()}>
      {showLabelRow ? (
        <div className="caller-id-label-row">
          {label?.trim() ? <label htmlFor={id}>{label}</label> : null}
          {connected && !compact ? (
            <button
              type="button"
              className="btn-ghost"
              disabled={refreshingNumbers}
              onClick={() => void refreshNumbers().catch(() => undefined)}
            >
              {refreshingNumbers ? "…" : "Refresh"}
            </button>
          ) : null}
        </div>
      ) : null}
      <div className={`input-wrap ${!connected ? "disabled" : ""}`}>
        <select
          id={id}
          className={value ? "pii" : undefined}
          disabled={!connected || !numbers.length}
          value={value}
          onChange={(e) => void selectNumber(e.target.value)}
        >
          {session.demoMode ? (
            <option value="">Demo — outbound disabled</option>
          ) : !connected ? (
            <option value="">Connect Twilio to choose a number</option>
          ) : !numbers.length ? (
            <option value="">No voice numbers on this account</option>
          ) : (
            <>
              {!value ? <option value="">Set your number on your profile</option> : null}
              {numbers.map((n) => (
                <option key={n.sid} value={n.phoneNumber}>
                  {formatPhone(n.phoneNumber)}
                  {n.friendlyName && n.friendlyName !== n.phoneNumber
                    ? ` · ${n.friendlyName}`
                    : ""}
                </option>
              ))}
            </>
          )}
        </select>
      </div>
    </div>
  );
}
