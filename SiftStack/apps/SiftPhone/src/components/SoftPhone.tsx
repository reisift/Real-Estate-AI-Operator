import { useEffect, useRef, useState } from "react";
import { useDraggableWidget } from "../hooks/useDraggableWidget";
import { formatElapsed, useTwilioDevice } from "../hooks/useTwilioDevice";
import { api, unwrapList } from "../lib/api";
import {
  formatPhone,
  labelList,
  ownerName,
  propertyAddress,
  propertyStatusLabel,
  toE164,
} from "../lib/phone";
import { purposeLabel } from "../lib/lines";
import { useStore } from "../state/store";
import { useTeam } from "../state/team";
import type { SiftProperty } from "../types";
import { CallerIdSelect } from "./CallerIdSelect";
import { DispositionPanel } from "./DispositionPanel";
import { SmsCompose } from "./SmsCompose";

const PAD: Array<{ digit: string; letters?: string }> = [
  { digit: "1", letters: "" },
  { digit: "2", letters: "ABC" },
  { digit: "3", letters: "DEF" },
  { digit: "4", letters: "GHI" },
  { digit: "5", letters: "JKL" },
  { digit: "6", letters: "MNO" },
  { digit: "7", letters: "PQRS" },
  { digit: "8", letters: "TUV" },
  { digit: "9", letters: "WXYZ" },
  { digit: "*", letters: "" },
  { digit: "0", letters: "+" },
  { digit: "#", letters: "" },
];

export function SoftPhone() {
  const {
    session,
    softphoneProperty,
    softphoneMode,
    closeSoftphone,
    openDialpad,
    lastDialedNumber,
    setLastDialedNumber,
  } = useStore();
  const team = useTeam();

  const [property, setProperty] = useState<SiftProperty | null>(softphoneProperty);
  const [manualNumber, setManualNumber] = useState("");
  const [note, setNote] = useState("");
  const [noteSaving, setNoteSaving] = useState(false);
  const [noteMsg, setNoteMsg] = useState<string | null>(null);
  const [dialError, setDialError] = useState<string | null>(null);
  const [showDisposition, setShowDisposition] = useState(false);
  const [minimized, setMinimized] = useState(false);
  const [lookupHits, setLookupHits] = useState<SiftProperty[]>([]);
  const [lookupBusy, setLookupBusy] = useState(false);
  const [lookupError, setLookupError] = useState<string | null>(null);
  const [selectedLookup, setSelectedLookup] = useState<SiftProperty | null>(null);
  const [showSms, setShowSms] = useState(false);
  const {
    rootRef,
    style: widgetStyle,
    dragging,
    consumeWasDrag,
    handleProps,
  } = useDraggableWidget();

  const contactMode = softphoneMode === "contact";
  const dialpadMode = softphoneMode === "dialpad";
  const panelOpen = softphoneMode != null;

  const live = Boolean(session && !session.demoMode && session.twilioConnected && session.twilio?.callerId);
  const device = useTwilioDevice({
    enabled: live,
    callerId: session?.twilio?.callerId ?? null,
    onDisconnected: () => {
      if (contactMode || selectedLookup) setShowDisposition(true);
    },
  });

  const incoming = device.callState === "incoming";
  const incomingLine =
    purposeLabel(device.incomingPurpose) ||
    team.purposeFor(device.incomingCalled || "");

  useEffect(() => {
    if (!incoming) return;
    openDialpad();
    setMinimized(false);
    if (device.incomingFrom) setManualNumber(device.incomingFrom);
  }, [incoming, device.incomingFrom, openDialpad]);

  // Keep disposition available when a dial-pad call is linked to a looked-up contact.
  const canDisposition = Boolean(
    (contactMode && property) || (dialpadMode && selectedLookup),
  );

  useEffect(() => {
    if (!softphoneProperty || softphoneMode !== "contact") {
      if (softphoneMode !== "contact") setProperty(null);
      return;
    }
    setProperty(softphoneProperty);
    setMinimized(false);
    setShowDisposition(false);
    setManualNumber("");
    setLookupHits([]);
    setSelectedLookup(null);
    let cancelled = false;
    void (async () => {
      try {
        const fresh = await api.property(softphoneProperty.uuid);
        if (!cancelled) setProperty(fresh as SiftProperty);
      } catch {
        /* keep list row */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [softphoneProperty, softphoneMode]);

  useEffect(() => {
    if (!dialpadMode) return;
    setMinimized(false);
    setProperty(null);
    setSelectedLookup(null);
    setShowDisposition(false);
    setNote("");
    setDialError(null);
  }, [dialpadMode]);

  const lookupNumber =
    incoming && device.incomingFrom ? device.incomingFrom : manualNumber;

  // Lookup runs while typing, and again the moment a call rings, even if a
  // record was already open. That path used to stay on the old record and
  // never ask DataSift who the caller was.
  useEffect(() => {
    if (!(dialpadMode || incoming) || session?.demoMode) {
      setLookupHits([]);
      return;
    }
    const digits = lookupNumber.replace(/\D/g, "");
    if (!session?.siftConnected) {
      setLookupHits([]);
      setLookupBusy(false);
      setLookupError(
        digits.length >= 7
          ? "Connect your DataSift key to see which records this number is on."
          : null,
      );
      return;
    }
    if (digits.length < 7) {
      setLookupHits([]);
      setLookupError(null);
      setSelectedLookup(null);
      return;
    }
    let cancelled = false;
    const t = window.setTimeout(() => {
      setLookupBusy(true);
      void api
        .lookupPhone(lookupNumber)
        .then((data) => {
          if (cancelled) return;
          setLookupError(null);
          setLookupHits(unwrapList<SiftProperty>(data));
        })
        .catch((err: unknown) => {
          if (cancelled) return;
          setLookupHits([]);
          setLookupError(err instanceof Error ? err.message : "Lookup failed");
        })
        .finally(() => {
          if (!cancelled) setLookupBusy(false);
        });
    }, incoming ? 0 : 350);
    return () => {
      cancelled = true;
      window.clearTimeout(t);
    };
  }, [
    lookupNumber,
    dialpadMode,
    incoming,
    session?.siftConnected,
    session?.demoMode,
  ]);

  const deviceRef = useRef(device);
  deviceRef.current = device;
  const sessionRef = useRef(session);
  sessionRef.current = session;
  const numberRef = useRef<string | null>(null);
  const dialingRef = useRef(false);
  const dialTicket = useRef(0);

  function clickState() {
    const current = deviceRef.current;
    return {
      signedIn: Boolean(sessionRef.current),
      ready: current.ready,
      callState: current.callState,
      number: numberRef.current,
      error: current.error,
    };
  }

  useEffect(() => {
    document.documentElement.dataset.datasiftSoftphone = "1";
    return () => {
      delete document.documentElement.dataset.datasiftSoftphone;
    };
  }, []);

  useEffect(() => {
    window.postMessage(
      { source: "datasift-softphone-page", type: "state", state: clickState() },
      window.location.origin,
    );
  }, [session, device.ready, device.callState, device.error]);

  useEffect(() => {
    function reply(requestId: string, body: Record<string, unknown>) {
      window.postMessage(
        { source: "datasift-softphone-page", type: "result", requestId, ...body },
        window.location.origin,
      );
    }

    function onMessage(ev: MessageEvent) {
      if (ev.source !== window || ev.origin !== window.location.origin) return;
      const msg = ev.data as {
        source?: string;
        type?: string;
        requestId?: string;
        number?: string;
      } | null;
      if (!msg || msg.source !== "datasift-softphone-ext" || !msg.requestId) return;
      if (msg.type === "hangup") {
        dialTicket.current += 1;
        dialingRef.current = false;
        deviceRef.current.hangup();
        reply(msg.requestId, { ok: true, state: clickState() });
        return;
      }
      if (msg.type !== "dial") return;
      const currentSession = sessionRef.current;
      const current = deviceRef.current;
      if (!currentSession) {
        reply(msg.requestId, {
          ok: false,
          pending: true,
          error: "Sign in on the SiftPhone tab and leave it open.",
          state: clickState(),
        });
        return;
      }
      if (currentSession.demoMode) {
        reply(msg.requestId, {
          ok: false,
          error: "Demo mode does not place a call.",
          state: clickState(),
        });
        return;
      }
      if (!currentSession.twilioConnected || !currentSession.twilio?.callerId) {
        reply(msg.requestId, {
          ok: false,
          error: "Connect Twilio and set the number you call from on your profile.",
          state: clickState(),
        });
        return;
      }
      if (!current.ready) {
        reply(msg.requestId, {
          ok: false,
          pending: !current.error,
          error: current.error || "The phone is still connecting. Leave this tab open.",
          state: clickState(),
        });
        return;
      }
      if (
        dialingRef.current ||
        current.inCall ||
        current.callState === "incoming" ||
        current.callState === "connecting" ||
        current.callState === "ringing"
      ) {
        reply(msg.requestId, {
          ok: false,
          error: "Already on a call. Hang up first.",
          state: clickState(),
        });
        return;
      }
      const target = toE164(msg.number || "");
      if (target.replace(/\D/g, "").length < 10) {
        reply(msg.requestId, {
          ok: false,
          error: "That is not a phone number.",
          state: clickState(),
        });
        return;
      }
      dialingRef.current = true;
      numberRef.current = target;
      openDialpad();
      setManualNumber(formatPhone(target));
      setMinimized(false);
      setDialError(null);
      setLastDialedNumber(target);
      reply(msg.requestId, {
        ok: true,
        state: { ...clickState(), callState: "connecting", number: target },
      });
      const ticket = ++dialTicket.current;
      void current
        .dial(target)
        .then(() => {
          if (ticket !== dialTicket.current) deviceRef.current.hangup();
        })
        .catch((err: unknown) => {
          const message = err instanceof Error ? err.message : "Dial failed";
          setDialError(message);
          window.postMessage(
            {
              source: "datasift-softphone-page",
              type: "state",
              state: { ...clickState(), callState: "error", error: message, number: target },
            },
            window.location.origin,
          );
        })
        .finally(() => {
          dialingRef.current = false;
        });
    }

    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [openDialpad, setLastDialedNumber]);

  if (!session || !panelOpen) return null;

  const activeProperty = contactMode ? property : selectedLookup;
  const phones = property?.owner?.phones ?? [];

  function appendDigit(d: string) {
    if (device.inCall) {
      device.sendDigits(d);
      return;
    }
    if (!dialpadMode) return;
    setManualNumber((prev) => prev + d);
    setSelectedLookup(null);
  }

  async function onCall(raw?: string) {
    if (
      device.inCall ||
      device.callState === "incoming" ||
      device.callState === "connecting" ||
      device.callState === "ringing"
    ) {
      return;
    }
    setDialError(null);
    const target = toE164(raw || manualNumber);
    if (!target || target.replace(/\D/g, "").length < 10) {
      setDialError("Enter a valid number");
      return;
    }
    if (session?.demoMode) {
      setLastDialedNumber(target);
      if (activeProperty) setShowDisposition(true);
      return;
    }
    try {
      setLastDialedNumber(target);
      setShowDisposition(false);
      await device.dial(target);
    } catch (err) {
      setDialError(err instanceof Error ? err.message : "Dial failed");
    }
  }

  async function saveNoteOnly() {
    if (!note.trim() || !activeProperty) return;
    setNoteSaving(true);
    setNoteMsg(null);
    try {
      await api.addNote(activeProperty.uuid, note.trim());
      setNote("");
      setNoteMsg("Note saved to property");
    } catch (err) {
      setNoteMsg(err instanceof Error ? err.message : "Could not save note");
    } finally {
      setNoteSaving(false);
    }
  }

  function closePanel() {
    if (device.inCall) return;
    closeSoftphone();
    setManualNumber("");
    setDialError(null);
    setShowDisposition(false);
    setLookupHits([]);
    setSelectedLookup(null);
  }

  function renderLookup() {
    const digits = lookupNumber.replace(/\D/g, "");
    if (lookupBusy) {
      return (
        <p className="muted" style={{ marginTop: 8 }}>
          Looking up this number in DataSift…
        </p>
      );
    }
    if (lookupError) {
      return (
        <p className="error" style={{ marginTop: 8 }}>
          {lookupError}
        </p>
      );
    }
    if (lookupHits.length === 0) {
      if (digits.length < 7) {
        return incoming ? null : (
          <p className="muted softphone-empty-hint">
            Enter a number to call or text. SiftPhone looks up matching
            DataSift records as you type.
          </p>
        );
      }
      return (
        <p className="muted softphone-empty-hint">
          No records in this DataSift account have this number.
        </p>
      );
    }
    return (
      <div className="softphone-match-card">
        <div className="softphone-match-label">
          {lookupHits.length === 1
            ? "1 record in this account"
            : `${lookupHits.length} records in this account`}
        </div>
        <ul className="softphone-lookup-records">
          {lookupHits.slice(0, 8).map((hit) => {
            const lists = labelList(hit.lists);
            const linked = selectedLookup?.uuid === hit.uuid;
            return (
              <li key={hit.uuid}>
                <button
                  type="button"
                  className={linked ? "selected" : ""}
                  onClick={() => setSelectedLookup(hit)}
                >
                  <span className="pii softphone-match-name">
                    {ownerName(hit.owner)}
                  </span>
                  <span className="muted pii">{propertyAddress(hit)}</span>
                  <span className="muted">
                    {propertyStatusLabel(hit.status)}
                    {lists.length ? ` · ${lists.join(", ")}` : ""}
                  </span>
                  <span className={`softphone-link-hint${linked ? " is-linked" : ""}`}>
                    {linked ? "Linked for call outcome" : "Link this record"}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      </div>
    );
  }

  if (minimized) {
    return (
      <div
        ref={rootRef}
        className={`floating-dial softphone-widget ${dragging ? "is-dragging" : ""}`}
        style={widgetStyle}
      >
        <button
          className="btn btn-primary softphone-launcher"
          type="button"
          {...handleProps}
          onClick={() => {
            if (consumeWasDrag()) return;
            setMinimized(false);
          }}
          title="Drag to move · click to open"
        >
          <span className="softphone-drag-grip" aria-hidden>
            ⠿
          </span>
          {incoming
            ? `Incoming · ${formatPhone(device.incomingFrom || "")}`
            : device.inCall
              ? `In call · ${formatElapsed(device.elapsed)}`
              : contactMode && property
                ? <span className="pii">{ownerName(property.owner)}</span>
                : "SiftPhone"}
        </button>
      </div>
    );
  }

  return (
    <div
      ref={rootRef}
      className={`softphone-popup softphone-widget ${dragging ? "is-dragging" : ""}`}
      style={widgetStyle}
      role="dialog"
      aria-label="SiftPhone"
    >
      <header className="softphone-popup-head">
        <div
          className="softphone-popup-head-main softphone-drag-handle"
          {...handleProps}
          title="Drag to move"
        >
          <span className="softphone-drag-grip" aria-hidden>
            ⠿
          </span>
          <div>
            {contactMode && property ? (
              <>
                <div className="softphone-popup-title pii">
                  {ownerName(property.owner)}
                </div>
                <div className="softphone-popup-sub pii">
                  {propertyAddress(property)}
                </div>
                <div className="softphone-popup-status">
                  {propertyStatusLabel(property.status)}
                </div>
              </>
            ) : (
              <div className="softphone-popup-title">SiftPhone</div>
            )}
          </div>
        </div>
        <div className="row softphone-popup-actions">
          <button
            type="button"
            className="btn-ghost"
            onClick={() => setMinimized(true)}
          >
            Minimize
          </button>
          <button
            type="button"
            className="btn-ghost"
            disabled={device.inCall || incoming}
            onClick={closePanel}
            aria-label="Close SiftPhone"
          >
            ✕
          </button>
        </div>
      </header>

      <div className="softphone-popup-body">
        {incoming ? (
          <section className="softphone-incoming is-ringing">
            <div className="softphone-incoming-title">
              Incoming{incomingLine ? ` · ${incomingLine}` : ""}
            </div>
            <div className="phone-num pii">
              {formatPhone(device.incomingFrom || "")}
            </div>
            {renderLookup()}
            <div className="row" style={{ marginTop: 10 }}>
              <button
                type="button"
                className="btn btn-primary"
                onClick={device.answer}
              >
                Answer
              </button>
              <button
                type="button"
                className="btn btn-danger"
                onClick={device.decline}
              >
                Decline
              </button>
            </div>
          </section>
        ) : null}
        {contactMode && property ? (
          <section className="softphone-section">
            <strong>Phones</strong>
            {phones.length === 0 ? (
              <p className="muted" style={{ margin: "8px 0 0" }}>
                No phones on this owner. Use SiftPhone from the header to call
                another number.
              </p>
            ) : (
              <ul className="softphone-phone-list">
                {phones.map((ph) => (
                  <li key={ph.number}>
                    <div>
                      <div className="phone-num pii">{formatPhone(ph.number)}</div>
                      <div className="muted" style={{ fontSize: 12 }}>
                        {ph.type || "UNKNOWN"} · {ph.status || "UNKNOWN"}
                      </div>
                    </div>
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={
                        (!session.demoMode && !device.ready) || device.inCall
                      }
                      onClick={() => void onCall(ph.number)}
                    >
                      Call
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        ) : null}

        {dialpadMode ? (
          <section className="softphone-section softphone-dialer">
            <div className="field softphone-to-field">
              <label htmlFor="sp-num">To · Phone number</label>
              <div className="softphone-to-row">
                <div className="input-wrap softphone-number-wrap">
                  <input
                    id="sp-num"
                    className="pii"
                    value={manualNumber}
                    onChange={(e) => {
                      setManualNumber(e.target.value);
                      setSelectedLookup(null);
                    }}
                    placeholder="Enter a phone number."
                    disabled={device.inCall}
                    autoFocus
                  />
                </div>
                <button
                  type="button"
                  className="btn btn-secondary softphone-delete"
                  disabled={device.inCall || !manualNumber}
                  onClick={() => {
                    setManualNumber("");
                    setSelectedLookup(null);
                    setLookupHits([]);
                    setDialError(null);
                    setShowDisposition(false);
                    setLastDialedNumber(null);
                  }}
                >
                  Delete
                </button>
              </div>
            </div>

            {incoming ? null : renderLookup()}

            <div className="field" style={{ marginBottom: 10 }}>
              <CallerIdSelect
                id="softphone-caller-id"
                label="From · Ready to call from"
                compact
              />
            </div>

            <div className="softphone-pad">
              {PAD.map((key) => (
                <button
                  key={key.digit}
                  type="button"
                  className="softphone-pad-key"
                  disabled={device.inCall}
                  onClick={() => appendDigit(key.digit)}
                >
                  <span className="softphone-pad-digit">{key.digit}</span>
                  {key.letters ? (
                    <span className="softphone-pad-letters">{key.letters}</span>
                  ) : (
                    <span className="softphone-pad-letters softphone-pad-letters-empty">
                      &nbsp;
                    </span>
                  )}
                </button>
              ))}
            </div>

            {!device.inCall ? (
              <div className="softphone-dial-actions">
                <button
                  type="button"
                  className="btn btn-primary softphone-call-btn"
                  disabled={
                    (!session.demoMode && !device.ready) ||
                    !manualNumber.trim() ||
                    device.callState === "connecting" ||
                    device.callState === "ringing"
                  }
                  onClick={() => void onCall()}
                >
                  Call
                </button>
                <button
                  type="button"
                  className="btn btn-secondary softphone-text-btn"
                  disabled={!manualNumber.trim()}
                  onClick={() => setShowSms((v) => !v)}
                >
                  {showSms ? "Hide" : "Text"}
                </button>
              </div>
            ) : (
              <div className="row" style={{ marginTop: 10 }}>
                <span className="call-timer">{formatElapsed(device.elapsed)}</span>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={device.toggleMute}
                >
                  {device.muted ? "Unmute" : "Mute"}
                </button>
                <button
                  type="button"
                  className="btn btn-danger"
                  onClick={device.hangup}
                >
                  End call
                </button>
              </div>
            )}

            {showSms && !device.inCall && manualNumber.trim() ? (
              <div style={{ marginTop: 12 }}>
                <SmsCompose
                  toNumber={manualNumber}
                  firstName={
                    selectedLookup?.owner?.first_name ||
                    (selectedLookup
                      ? ownerName(selectedLookup.owner).split(" ")[0]
                      : null)
                  }
                  address={
                    selectedLookup ? propertyAddress(selectedLookup) : null
                  }
                  company={selectedLookup?.owner?.company}
                  compact
                />
              </div>
            ) : null}

            {!device.inCall ? (
              <p className="softphone-footer-note">
                Nothing dials until you press Call.
              </p>
            ) : null}
          </section>
        ) : null}

        {device.inCall && contactMode ? (
          <section className="softphone-section">
            <div className="row">
              <span className="call-timer">{formatElapsed(device.elapsed)}</span>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={device.toggleMute}
              >
                {device.muted ? "Unmute" : "Mute"}
              </button>
              <button
                type="button"
                className="btn btn-danger"
                onClick={device.hangup}
              >
                End call
              </button>
            </div>
            {lastDialedNumber ? (
              <p className="hint pii" style={{ marginTop: 8 }}>
                {formatPhone(lastDialedNumber)}
              </p>
            ) : null}
          </section>
        ) : null}

        {device.error ? <div className="banner error">{device.error}</div> : null}
        {dialError ? <div className="banner error">{dialError}</div> : null}

        {canDisposition && activeProperty ? (
          <section className="softphone-section">
            <strong>Property note</strong>
            <textarea
              className="pii"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="Notes stay on this property in Sift…"
              rows={3}
              style={{ marginTop: 8, width: "100%" }}
            />
            <div className="row" style={{ marginTop: 8 }}>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={!note.trim() || noteSaving}
                onClick={() => void saveNoteOnly()}
              >
                {noteSaving ? "Saving…" : "Save note"}
              </button>
              {noteMsg ? <span className="muted">{noteMsg}</span> : null}
            </div>
          </section>
        ) : null}

        {canDisposition &&
        activeProperty &&
        showDisposition &&
        !device.inCall ? (
          <DispositionPanel
            property={activeProperty}
            dialedNumber={lastDialedNumber}
            compact
            saveLabel="Save"
            onSavedNext={() => {
              setShowDisposition(false);
              setNote("");
              setNoteMsg(null);
              // Dial pad: clear number + lookup after disposition so you're ready
              // for the next free dial.
              if (dialpadMode) {
                setManualNumber("");
                setSelectedLookup(null);
                setLookupHits([]);
                setDialError(null);
                setLastDialedNumber(null);
              }
            }}
          />
        ) : canDisposition && activeProperty && !device.inCall ? (
          <p className="muted softphone-disp-hint">
            Choose a disposition after the call. No outcome changes are saved
            during the call.
          </p>
        ) : null}

        {contactMode ? (
          <section className="softphone-section">
            <CallerIdSelect
              id="softphone-caller-id-contact"
              label="Ready to call from"
              compact
            />
          </section>
        ) : null}

        <p className="hint" style={{ marginTop: 4 }}>
          {session.demoMode
            ? "Demo — calls open dispositions without placing live audio."
            : dialpadMode
              ? "Nothing dials until you press Call"
              : device.ready
                ? "Twilio device ready"
                : "Registering Twilio device…"}
        </p>
      </div>
    </div>
  );
}
