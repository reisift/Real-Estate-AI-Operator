import { useMemo, useState } from "react";
import {
  loadCannedMessages,
  saveCannedMessages,
  type CannedMessage,
} from "../lib/cannedMessages";
import { formatPhone } from "../lib/phone";
import { useStore } from "../state/store";
import { useAllowedNumbers } from "../state/team";

const TOKENS = [
  "{{first_name}}",
  "{{address}}",
  "{{company}}",
  "{{agent_name}}",
] as const;

export function MessagingSettings() {
  const { session, setSettingsTab } = useStore();
  const [messages, setMessages] = useState<CannedMessage[]>(() =>
    loadCannedMessages(),
  );
  const [selectedId, setSelectedId] = useState(messages[0]?.id ?? "");
  const draft = useMemo(
    () => messages.find((m) => m.id === selectedId) ?? null,
    [messages, selectedId],
  );

  const sms = session?.smsInspection;
  const smsNumbers = useAllowedNumbers("sms");

  function persist(next: CannedMessage[]) {
    setMessages(next);
    saveCannedMessages(next);
  }

  function patchDraft(patch: Partial<CannedMessage>) {
    if (!draft) return;
    persist(messages.map((m) => (m.id === draft.id ? { ...m, ...patch } : m)));
  }

  function setDefault(id: string) {
    persist(messages.map((m) => ({ ...m, isDefault: m.id === id })));
  }

  function addMessage() {
    const next: CannedMessage = {
      id: `msg-${Date.now()}`,
      name: "New message",
      body: "Hi {{first_name}}, …",
      isDefault: messages.length === 0,
    };
    persist([...messages, next]);
    setSelectedId(next.id);
  }

  function removeMessage() {
    if (!draft) return;
    const next = messages.filter((m) => m.id !== draft.id);
    if (draft.isDefault && next[0]) next[0].isDefault = true;
    persist(next);
    setSelectedId(next[0]?.id ?? "");
  }

  function insertToken(token: string) {
    if (!draft) return;
    patchDraft({ body: `${draft.body}${draft.body.endsWith(" ") ? "" : " "}${token}` });
  }

  const preview = (draft?.body ?? "")
    .replaceAll("{{first_name}}", "Jordan")
    .replaceAll("{{agent_name}}", "John")
    .replaceAll("{{company}}", "DataSift")
    .replaceAll("{{address}}", "4500 Oak St");

  return (
    <div className="settings-panel messaging-panel">
      <section className="settings-card messaging-sms-card">
        <div className="call-attempt-head">
          <div>
            <h3>
              SMS / 10DLC
              {sms?.a2pReady ? " · Ready" : session?.twilioConnected ? "" : " · Connect Twilio"}
            </h3>
            <p>
              {smsNumbers.length} SMS-capable{" "}
              {smsNumbers.length === 1 ? "number" : "numbers"}
              {sms
                ? ` · ${sms.brandCount} brand · ${sms.campaigns?.length ?? 0} campaign${(sms.campaigns?.length ?? 0) === 1 ? "" : "s"}`
                : ""}
            </p>
          </div>
        </div>
        {!session?.twilioConnected ? (
          <p className="hint">Connect Twilio under Connections first.</p>
        ) : (
          <>
            <div className="field">
              <label>Preferred SMS From</label>
              <div className="input-wrap">
                <input
                  readOnly
                  className="pii"
                  value={
                    sms?.selectedSmsNumber
                      ? formatPhone(sms.selectedSmsNumber)
                      : session.twilio?.callerId
                        ? formatPhone(session.twilio.callerId)
                        : "—"
                  }
                />
              </div>
            </div>
            <button
              type="button"
              className="text-btn"
              onClick={() => setSettingsTab("connections")}
            >
              Inspect brands, campaigns, and numbers in Connections →
            </button>
          </>
        )}
      </section>

      <div className="messaging-canned-grid">
        <section className="settings-card">
          <h3>Canned messages</h3>
          <div className="canned-list">
            {messages.map((m) => (
              <button
                key={m.id}
                type="button"
                className={`canned-list-item ${selectedId === m.id ? "active" : ""}`}
                onClick={() => setSelectedId(m.id)}
              >
                <strong>{m.name}</strong>
                {m.isDefault ? <em>Default</em> : null}
              </button>
            ))}
          </div>
          <button type="button" className="btn btn-secondary" onClick={addMessage}>
            Add message
          </button>
        </section>

        {draft ? (
          <section className="settings-card canned-editor">
            <div className="field">
              <label htmlFor="canned-name">Name</label>
              <div className="input-wrap">
                <input
                  id="canned-name"
                  value={draft.name}
                  onChange={(e) => patchDraft({ name: e.target.value })}
                />
              </div>
            </div>
            <div className="field">
              <label htmlFor="canned-body">Message</label>
              <textarea
                id="canned-body"
                value={draft.body}
                rows={6}
                onChange={(e) => patchDraft({ body: e.target.value })}
              />
            </div>
            <div className="token-row">
              <span className="muted">Insert a token</span>
              {TOKENS.map((t) => (
                <button
                  key={t}
                  type="button"
                  className="token-chip"
                  onClick={() => insertToken(t)}
                >
                  {t}
                </button>
              ))}
            </div>
            <div className="message-preview">
              <strong>Preview</strong>
              <p>{preview}</p>
            </div>
            <div className="row messaging-editor-actions">
              <button type="button" className="btn btn-primary">
                Save message
              </button>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={draft.isDefault}
                onClick={() => setDefault(draft.id)}
              >
                {draft.isDefault ? "Default" : "Make default"}
              </button>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={removeMessage}
                disabled={messages.length <= 1}
              >
                Delete
              </button>
            </div>
            <p className="hint">
              Default template · Used when you open Text message.
            </p>
          </section>
        ) : null}
      </div>
    </div>
  );
}
