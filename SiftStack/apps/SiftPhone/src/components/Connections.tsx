import { useEffect, useState } from "react";
import { formatPhone } from "../lib/phone";
import { loadCredsMeta, saveCredsMeta, syncCredsWithServer } from "../lib/storage";
import { api } from "../lib/api";
import { useStore } from "../state/store";
import { useAllowedNumbers, useAllowedVoiceNumbers, useTeam } from "../state/team";

function CheckRow({
  label,
  status,
  detail,
}: {
  label: string;
  status: string;
  detail?: string;
}) {
  const stateClass =
    status === "pass" ? "pass" : status === "fail" ? "fail" : "";
  const stateLabel =
    status === "pass"
      ? detail || "Ready"
      : status === "fail"
        ? detail || "Failed"
        : status === "pending"
          ? detail || "Action needed"
          : detail || "Waiting for credentials";

  return (
    <li>
      <span className={`check-dot ${stateClass}`} />
      <span className="label">{label}</span>
      <span
        className={`state ${stateClass} ${/\d{7,}/.test(stateLabel) ? "pii" : ""}`}
      >
        {stateLabel}
      </span>
    </li>
  );
}

function EyeButton({
  shown,
  label,
  onClick,
}: {
  shown: boolean;
  label: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      className="show-btn"
      aria-label={shown ? `Hide ${label}` : `Show ${label}`}
      onClick={onClick}
    >
      {shown ? (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
          <path d="M3 3l18 18" />
          <path d="M10.6 10.6A2 2 0 0 0 12 14a2 2 0 0 0 1.4-.6" />
          <path d="M9.9 5.1A10.8 10.8 0 0 1 12 5c5 0 9.3 3.1 11 7-1 2.3-2.7 4.2-4.8 5.5" />
          <path d="M6.1 6.1C4.2 7.4 2.7 9.1 1.8 11c1.7 3.9 6 7 10.2 7 1.1 0 2.2-.2 3.2-.5" />
        </svg>
      ) : (
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
          <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z" />
          <circle cx="12" cy="12" r="3" />
        </svg>
      )}
    </button>
  );
}

export function Connections() {
  const {
    session,
    siftError,
    twilioError,
    connectingSift,
    connectingTwilio,
    connectDatasift,
    connectTwilio,
    refreshNumbers,
    refreshingNumbers,
    enableDemo,
    exitDemo,
    setView,
  } = useStore();

  const { config, datasiftApiKey: savedUserKey, session: authSession } = useTeam();
  const saved = loadCredsMeta();
  const [datasiftApiKey, setDatasiftApiKey] = useState(
    config.configured ? savedUserKey : (saved.datasiftApiKey ?? ""),
  );
  const [showSift, setShowSift] = useState(false);
  const [twilioAccountSid, setTwilioAccountSid] = useState(
    saved.twilioAccountSid ?? "",
  );
  const [twilioApiKeySid, setTwilioApiKeySid] = useState(
    saved.twilioApiKeySid ?? "",
  );
  const [twilioApiKeySecret, setTwilioApiKeySecret] = useState(
    saved.twilioApiKeySecret ?? "",
  );
  const [showAccountSid, setShowAccountSid] = useState(false);
  const [showKeySid, setShowKeySid] = useState(false);
  const [showSecret, setShowSecret] = useState(false);
  const [publicBaseUrl, setPublicBaseUrl] = useState(
    saved.publicBaseUrl ?? "",
  );
  const [hostedVoiceUrl, setHostedVoiceUrl] = useState("");
  const [showTwilioHelp, setShowTwilioHelp] = useState(true);
  const [micNote, setMicNote] = useState(
    "Available after Twilio is connected. Microphone permission has not been requested.",
  );
  const [micReady, setMicReady] = useState(false);

  useEffect(() => {
    void syncCredsWithServer(
      () => api.localCreds(),
      (body) => api.saveLocalCreds(body),
    ).then((creds) => {
      if (!config.configured) {
        setDatasiftApiKey((value) => value || creds.datasiftApiKey || "");
      }
      setTwilioAccountSid((value) => value || creds.twilioAccountSid || "");
      setTwilioApiKeySid((value) => value || creds.twilioApiKeySid || "");
      setTwilioApiKeySecret((value) => value || creds.twilioApiKeySecret || "");
      setPublicBaseUrl((value) => value || creds.publicBaseUrl || "");
    });
    void api.publicConfig().then((cfg) => setHostedVoiceUrl(cfg.voiceBaseUrl || ""));
  }, [config.configured]);

  useEffect(() => {
    if (config.configured) setDatasiftApiKey(savedUserKey);
  }, [config.configured, savedUserKey]);

  useEffect(() => {
    const twilio = session?.twilio;
    if (!twilio || twilio.accountSid === "AC_demo") return;
    setTwilioAccountSid((value) => value || twilio.accountSid);
    setTwilioApiKeySid((value) => value || twilio.apiKeySid);
  }, [session?.twilio]);

  useEffect(() => {
    if (!config.configured || !authSession?.access_token) return;
    let cancelled = false;
    void api
      .twilioCreds()
      .then((creds) => {
        if (cancelled) return;
        setTwilioAccountSid((value) => value || creds.twilioAccountSid);
        setTwilioApiKeySid((value) => value || creds.twilioApiKeySid);
        setTwilioApiKeySecret((value) => value || creds.twilioApiKeySecret);
      })
      .catch(() => {
        /* stay masked until the signed-in request succeeds */
      });
    return () => {
      cancelled = true;
    };
  }, [config.configured, authSession?.access_token]);

  const checks = session?.twilioChecks;
  const voiceNumbers = useAllowedVoiceNumbers();
  const smsNumbers = useAllowedNumbers("sms");

  const connectedCount = session?.connectedCount ?? 0;
  const canContinue = Boolean(session?.readyForRecords || session?.demoMode);

  async function onConnectSift(e: React.FormEvent) {
    e.preventDefault();
    if (!config.configured) {
      saveCredsMeta({
        ...loadCredsMeta(),
        datasiftApiKey,
      });
    }
    try {
      await connectDatasift(datasiftApiKey);
    } catch {
      /* siftError set in store */
    }
  }

  async function onConnectTwilio(e: React.FormEvent) {
    e.preventDefault();
    saveCredsMeta({
      ...loadCredsMeta(),
      twilioAccountSid,
      twilioApiKeySid,
      twilioApiKeySecret,
      publicBaseUrl: hostedVoiceUrl || publicBaseUrl,
    });
    try {
      await connectTwilio({
        twilioAccountSid,
        twilioApiKeySid,
        twilioApiKeySecret,
        publicBaseUrl: hostedVoiceUrl || publicBaseUrl,
      });
    } catch {
      /* twilioError set in store */
    }
  }

  async function onTestMic() {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      stream.getTracks().forEach((t) => t.stop());
      setMicReady(true);
      setMicNote("Microphone permission granted. Speaker test is manual for now.");
    } catch {
      setMicReady(false);
      setMicNote("Microphone permission was denied. Enable it in the browser site settings.");
    }
  }

  return (
    <div>
      <div className="intro">
        <div className="intro-top">
          <h2>Connect your data and phone</h2>
          <p className="intro-meta">
            {connectedCount} of 2 connected
          </p>
        </div>
      </div>

      <div className="connect-grid">
        <div>
          <form className="card" onSubmit={(e) => void onConnectSift(e)}>
            <div className="card-head">
              <h3>DataSift</h3>
              <span className={`card-state ${session?.siftConnected ? "ok" : ""}`}>
                {session?.siftConnected ? "Connected" : "Not connected"}
              </span>
            </div>
            <p className="card-desc">
              Your Open API key. Records and saved filters are the ones this key
              can see. Each person uses their own key.
            </p>

            {siftError ? <div className="banner error">{siftError}</div> : null}
            {session?.siftConnected && session.siftUser ? (
              <div className="banner ok">
                Signed in as{" "}
                {session.siftUser.email ||
                  session.siftUser.full_name ||
                  "DataSift user"}
              </div>
            ) : null}

            <div className="field">
              <label htmlFor="sift-key">Open API key</label>
              <div className="input-wrap">
                <input
                  id="sift-key"
                  type={showSift ? "text" : "password"}
                  autoComplete="off"
                  value={datasiftApiKey}
                  onChange={(e) => setDatasiftApiKey(e.target.value)}
                  placeholder="Enter your DataSift Open API key"
                />
                <EyeButton
                  shown={showSift}
                  label="Open API key"
                  onClick={() => setShowSift((v) => !v)}
                />
              </div>
            </div>
            <p className="hint">
              Find this in Sift → Settings → Integrations → Open API.
            </p>

            <button
              className="btn btn-primary"
              type="submit"
              disabled={connectingSift || !datasiftApiKey.trim()}
            >
              {connectingSift ? "Validating…" : "Validate & connect"}
            </button>

            <ul className="check-list">
              <CheckRow
                label="Data access"
                status={session?.siftConnected ? "pass" : "waiting"}
                detail={
                  session?.siftConnected
                    ? "Validated"
                    : "Awaiting validation"
                }
              />
            </ul>
          </form>

          <div className="card audio-card">
            <p className="audio-title">Microphone &amp; audio</p>
            <p className="card-desc">{micNote}</p>
            <button
              className="btn btn-secondary"
              type="button"
              disabled={!session?.twilioConnected && !session?.demoMode}
              onClick={() => void onTestMic()}
            >
              {micReady ? "Microphone ready" : "Test microphone & speaker"}
            </button>
          </div>
        </div>

        <form className="card" onSubmit={(e) => void onConnectTwilio(e)}>
          <div className="card-head">
            <h3>Twilio</h3>
            <span className={`card-state ${session?.twilioConnected ? "ok" : ""}`}>
              {session?.twilioConnected ? "Connected" : "Not connected"}
            </span>
          </div>
          <p className="card-desc">
            Connect credentials, then choose a number from your Twilio account.
            SiftPhone creates the Voice app for you.
          </p>

          <div className="guide">
            <button
              type="button"
              className="btn-ghost"
              onClick={() => setShowTwilioHelp((v) => !v)}
            >
              {showTwilioHelp ? "Hide" : "Show"} — where do these Twilio values come from?
            </button>
            {showTwilioHelp ? (
              <ol>
                <li>
                  Open{" "}
                  <a
                    href="https://console.twilio.com/"
                    target="_blank"
                    rel="noreferrer"
                  >
                    console.twilio.com
                  </a>{" "}
                  and sign in (or create a free trial account).
                </li>
                <li>
                  <strong>Account SID</strong> — on the Console home dashboard
                  (starts with <code>AC</code>). Copy it.
                </li>
                <li>
                  <strong>API Key SID + Secret</strong> — go to{" "}
                  <em>Account → API keys &amp; tokens → Create API key</em>.
                  Choose Standard. Twilio labels these <strong>Client ID</strong>{" "}
                  (starts with <code>SK</code>) and <strong>Client Secret</strong>.
                  Copy both right away — the secret is only shown once. If the
                  Client ID doesn't start with <code>SK</code>, you made an OAuth
                  app instead; go back to API keys &amp; tokens.
                </li>
                <li>
                  SiftPhone will list the phone numbers already on that account
                  after you validate. If you have none, buy a voice number under{" "}
                  <em>Phone Numbers → Buy a number</em>.
                </li>
                <li>
                  You do <strong>not</strong> paste Auth Token into SiftPhone,
                  and you do <strong>not</strong> type a caller ID by hand —
                  pick from the dropdown after connect.
                </li>
              </ol>
            ) : null}
          </div>

          {twilioError ? <div className="banner error">{twilioError}</div> : null}

            <div className="field">
            <label htmlFor="ac">Account SID</label>
            <div className="input-wrap">
              <input
                id="ac"
                type={showAccountSid ? "text" : "password"}
                value={twilioAccountSid}
                onChange={(e) => setTwilioAccountSid(e.target.value)}
                placeholder="AC… (Account SID)"
                autoComplete="off"
              />
              <EyeButton
                shown={showAccountSid}
                label="Account SID"
                onClick={() => setShowAccountSid((v) => !v)}
              />
            </div>
          </div>

          <div className="field-row">
            <div className="field">
              <label htmlFor="sk">API Key SID (Twilio "Client ID")</label>
              <div className="input-wrap">
                <input
                  id="sk"
                  type={showKeySid ? "text" : "password"}
                  value={twilioApiKeySid}
                  onChange={(e) => setTwilioApiKeySid(e.target.value)}
                  placeholder="SK… (API Key SID)"
                  autoComplete="off"
                />
                <EyeButton
                  shown={showKeySid}
                  label="API Key SID"
                  onClick={() => setShowKeySid((v) => !v)}
                />
              </div>
            </div>
            <div className="field">
              <label htmlFor="secret">API Key Secret (Twilio "Client Secret")</label>
              <div className="input-wrap">
                <input
                  id="secret"
                  type={showSecret ? "text" : "password"}
                  value={twilioApiKeySecret}
                  onChange={(e) => setTwilioApiKeySecret(e.target.value)}
                  placeholder="Client Secret"
                  autoComplete="off"
                />
                <EyeButton
                  shown={showSecret}
                  label="API Key Secret"
                  onClick={() => setShowSecret((v) => !v)}
                />
              </div>
            </div>
          </div>

          {hostedVoiceUrl ? (
            <p className="hint">
              Inbound calls use <code>{hostedVoiceUrl}</code>. That is this
              phone's address on Fly. A temporary tunnel is not used.
            </p>
          ) : (
            <>
              <div className="field">
                <label htmlFor="public-url">
                  Temporary public URL, until this phone is on Fly
                </label>
                <div className="input-wrap">
                  <input
                    id="public-url"
                    value={publicBaseUrl}
                    onChange={(e) => setPublicBaseUrl(e.target.value)}
                    placeholder="https://abc123.ngrok-free.app"
                  />
                </div>
              </div>
              <p className="hint">
                Leave blank to validate keys and list numbers. This field is
                only for a laptop, before Fly. Twilio rejects{" "}
                <code>localhost</code>. Once <code>PUBLIC_BASE_URL</code> is the
                Fly address, this field goes away.
              </p>
            </>
          )}

          <button
            className="btn btn-primary"
            type="submit"
            disabled={
              connectingTwilio ||
              !twilioAccountSid.trim() ||
              !twilioApiKeySid.trim() ||
              !twilioApiKeySecret.trim()
            }
          >
            {connectingTwilio ? "Validating…" : "Validate & connect"}
          </button>

          <ul className="check-list">
            <CheckRow
              label="Credentials & short-lived device token"
              status={checks?.credentialsToken ?? "pending"}
              detail={
                checks?.messages.credentialsToken ||
                (checks?.credentialsToken === "pass" ? "Checked" : "Not checked")
              }
            />
            <CheckRow
              label="Voice-capable outbound number"
              status={checks?.outboundNumber ?? "waiting"}
              detail={checks?.messages.outboundNumber}
            />
            <CheckRow
              label="Incoming number routing"
              status={checks?.incomingRouting ?? "waiting"}
              detail={checks?.messages.incomingRouting}
            />
          </ul>

          <p className="hint" style={{ marginTop: 14 }}>
            Calling uses a backend-issued, short-lived device token. The number
            the other person sees is the one on your profile, not a default on
            the Twilio account. Credentials alone do not place a call.
          </p>

          <div className="outbound-label-row">
            <span className="muted">
              {voiceNumbers.length
                ? `${voiceNumbers.length} voice number${voiceNumbers.length === 1 ? "" : "s"} on this account`
                : "Voice numbers show up after Validate"}
            </span>
            <button
              type="button"
              className="btn-ghost"
              disabled={!session?.twilioConnected || refreshingNumbers}
              onClick={() => void refreshNumbers().catch(() => undefined)}
            >
              {refreshingNumbers ? "Refreshing…" : "Refresh numbers"}
            </button>
          </div>
          <p className="hint">
            Bought a new number in Twilio? Hit Refresh. Each person calls from
            the number set on their user.
          </p>

          {session?.twilioConnected ? (
            <div className="sms-connection-block">
              <strong>SMS / 10DLC</strong>
              <p className="hint" style={{ marginTop: 6 }}>
                {session.smsInspection?.summary ||
                  "Refresh numbers to inspect A2P / Messaging Service status."}
              </p>
              <p className="hint">
                SMS-capable:{" "}
                {smsNumbers.length === 0
                  ? "none"
                  : smsNumbers.map((n, i) => (
                        <span key={n.sid}>
                          {i > 0 ? ", " : null}
                          <span className="pii">{formatPhone(n.phoneNumber)}</span>
                        </span>
                      ))}
              </p>
              <p className="hint">
                Configure canned messages under Settings → Messaging.
              </p>
            </div>
          ) : null}
        </form>
      </div>

      <div className="setup-footer">
        <div>
          <strong>
            {canContinue
              ? "Ready"
              : "Connect DataSift and Twilio to continue"}
          </strong>
          <span>
            {canContinue
              ? session?.demoMode
                ? "Demo mode is active."
                : session?.twilio?.callerId
                  ? (
                    <>
                      You call from{" "}
                      <span className="pii">{formatPhone(session.twilio.callerId)}</span>.
                    </>
                  )
                  : "Set the number you call from on your profile."
              : "Validate both connections first."}
          </span>
          <div style={{ marginTop: 8 }}>
            {session?.demoMode ? (
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => void exitDemo()}
              >
                Exit demo mode
              </button>
            ) : (
              <button
                type="button"
                className="btn-ghost"
                onClick={() => void enableDemo()}
              >
                Try demo mode
              </button>
            )}
          </div>
        </div>
        <button
          className="btn btn-primary"
          type="button"
          disabled={!canContinue}
          onClick={() => setView("records")}
        >
          Continue to records
        </button>
      </div>
    </div>
  );
}
