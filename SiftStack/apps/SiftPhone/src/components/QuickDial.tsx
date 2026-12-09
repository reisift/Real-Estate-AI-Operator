import { useState } from "react";
import { formatElapsed, useTwilioDevice } from "../hooks/useTwilioDevice";
import { toE164 } from "../lib/phone";
import { useStore } from "../state/store";

export function QuickDial() {
  const { session } = useStore();
  const [number, setNumber] = useState("");
  const [open, setOpen] = useState(true);
  const [dialError, setDialError] = useState<string | null>(null);

  const live = Boolean(session && !session.demoMode && session.twilioConnected && session.twilio?.callerId);
  // Keep the Voice device registered whenever Twilio is connected — not only
  // while the panel is open (that race made Call stay disabled).
  const device = useTwilioDevice({
    enabled: live,
    callerId: session?.twilio?.callerId ?? null,
  });

  if (!session) return null;

  if (session.demoMode) {
    return (
      <div className="floating-dial">
        <div className="panel panel-pad">
          <strong>Quick dial</strong>
          <p className="hint" style={{ marginTop: 8 }}>
            Demo mode can’t place live calls. Exit demo on Connections to use
            your Twilio number.
          </p>
        </div>
      </div>
    );
  }

  if (!session.twilioConnected) {
    return null;
  }

  async function onCall() {
    setDialError(null);
    try {
      await device.dial(toE164(number));
    } catch (err) {
      setDialError(err instanceof Error ? err.message : "Dial failed");
    }
  }

  return (
    <div className="floating-dial">
      {!open ? (
        <button
          className="btn btn-primary"
          type="button"
          onClick={() => setOpen(true)}
        >
          Quick dial
        </button>
      ) : (
        <div className="panel panel-pad">
          <div
            className="row"
            style={{ justifyContent: "space-between", marginBottom: "0.5rem" }}
          >
            <strong>Quick dial</strong>
            <button
              className="btn-ghost"
              type="button"
              onClick={() => setOpen(false)}
            >
              Minimize
            </button>
          </div>
          <div className="field">
            <label htmlFor="qd">Number</label>
            <div className="input-wrap">
              <input
                id="qd"
                value={number}
                onChange={(e) => setNumber(e.target.value)}
                placeholder="+1…"
                onKeyDown={(e) => {
                  if (e.key === "Enter" && number.trim() && device.ready) {
                    void onCall();
                  }
                }}
              />
            </div>
          </div>
          {device.error ? <div className="banner error">{device.error}</div> : null}
          {dialError ? <div className="banner error">{dialError}</div> : null}
          <div className="row">
            {!device.inCall ? (
              <button
                className="btn btn-primary"
                type="button"
                disabled={!device.ready || !number.trim()}
                onClick={() => void onCall()}
              >
                Call
              </button>
            ) : (
              <>
                <span className="call-timer">{formatElapsed(device.elapsed)}</span>
                <button
                  className="btn btn-secondary"
                  type="button"
                  onClick={device.toggleMute}
                >
                  {device.muted ? "Unmute" : "Mute"}
                </button>
                <button
                  className="btn btn-danger"
                  type="button"
                  onClick={device.hangup}
                >
                  Hang up
                </button>
              </>
            )}
          </div>
          <p className="hint" style={{ marginTop: "0.6rem" }}>
            {device.ready
              ? `Ready · from ${session.twilio?.callerId || "—"}`
              : "Registering Twilio device…"}
          </p>
        </div>
      )}
    </div>
  );
}
