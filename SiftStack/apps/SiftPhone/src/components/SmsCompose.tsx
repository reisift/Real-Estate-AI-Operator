import { useMemo, useState } from "react";
import { api } from "../lib/api";
import {
  defaultCannedMessage,
  loadCannedMessages,
  renderCannedBody,
} from "../lib/cannedMessages";
import { formatPhone, toE164 } from "../lib/phone";
import { useStore } from "../state/store";
import { useAllowedNumbers } from "../state/team";

type Props = {
  toNumber: string | null;
  firstName?: string | null;
  address?: string | null;
  company?: string | null;
  compact?: boolean;
  onSent?: () => void;
};

export function SmsCompose({
  toNumber,
  firstName,
  address,
  company,
  compact,
  onSent,
}: Props) {
  const { session } = useStore();
  const canned = useMemo(() => loadCannedMessages(), []);
  const initial = defaultCannedMessage(canned);
  const [templateId, setTemplateId] = useState(initial?.id ?? "");
  const [body, setBody] = useState(() =>
    renderCannedBody(initial?.body ?? "", {
      first_name: firstName,
      address,
      company,
      agent_name: session?.siftUser?.full_name || session?.siftUser?.first_name,
    }),
  );
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sentMsg, setSentMsg] = useState<string | null>(null);

  const smsNumbers = useAllowedNumbers("sms");
  const from =
    smsNumbers.find((n) => n.phoneNumber === session?.smsInspection?.selectedSmsNumber)
      ?.phoneNumber ||
    smsNumbers.find((n) => n.phoneNumber === session?.twilio?.callerId)?.phoneNumber ||
    smsNumbers[0]?.phoneNumber ||
    null;

  const canSend = Boolean(
    toNumber &&
      body.trim() &&
      from &&
      session &&
      (session.demoMode || session.twilioConnected),
  );

  function applyTemplate(id: string) {
    setTemplateId(id);
    const msg = canned.find((m) => m.id === id);
    if (!msg) return;
    setBody(
      renderCannedBody(msg.body, {
        first_name: firstName,
        address,
        company,
        agent_name: session?.siftUser?.full_name || session?.siftUser?.first_name,
      }),
    );
  }

  async function send() {
    if (!toNumber || !canSend) return;
    setSending(true);
    setError(null);
    setSentMsg(null);
    try {
      const res = await api.sendSms({
        to: toE164(toNumber),
        body: body.trim(),
        from,
      });
      setSentMsg(
        res.demo
          ? "Demo — text queued locally (not sent)."
          : `Text sent${res.status ? ` · ${res.status}` : ""}.`,
      );
      onSent?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send text");
    } finally {
      setSending(false);
    }
  }

  if (!toNumber) {
    return (
      <div className={`sms-compose ${compact ? "is-compact" : ""}`}>
        <p className="muted">Pick a number to text.</p>
      </div>
    );
  }

  return (
    <div className={`sms-compose ${compact ? "is-compact" : ""}`}>
      <div className="sms-compose-head">
        <strong>Text message</strong>
        <span className="muted">
          <span className="pii">To {formatPhone(toNumber)}</span>
          {from ? (
            <>
              {" · "}
              <span className="pii">from {formatPhone(from)}</span>
            </>
          ) : (
            ""
          )}
        </span>
      </div>
      {canned.length ? (
        <div className="field">
          <label htmlFor="sms-canned">Canned message</label>
          <div className="input-wrap">
            <select
              id="sms-canned"
              value={templateId}
              onChange={(e) => applyTemplate(e.target.value)}
            >
              {canned.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                  {m.isDefault ? " (default)" : ""}
                </option>
              ))}
            </select>
          </div>
        </div>
      ) : null}
      <div className="field">
        <label htmlFor="sms-body">Message</label>
        <textarea
          id="sms-body"
          className="pii"
          rows={compact ? 3 : 4}
          value={body}
          onChange={(e) => setBody(e.target.value)}
          placeholder="Type a text…"
        />
      </div>
      {error ? <div className="banner error">{error}</div> : null}
      {sentMsg ? <div className="banner ok">{sentMsg}</div> : null}
      <button
        type="button"
        className="btn btn-secondary"
        disabled={!canSend || sending}
        onClick={() => void send()}
      >
        {sending ? "Sending…" : "Send text"}
      </button>
    </div>
  );
}
