import { useEffect, useMemo, useState } from "react";
import {
  FOCUS_HIDE_STATUS_OPTIONS,
  type CallAttemptRule,
  type FocusHideStatus,
} from "../lib/callAttempts";
import { api, unwrapList } from "../lib/api";
import { formatPhoneWithLabel } from "../lib/phone";
import { useStore } from "../state/store";
import { useAllowedVoiceNumbers } from "../state/team";
import { CallerIdSelect } from "./CallerIdSelect";

export function FocusModeSettings() {
  const {
    callAttemptSettings,
    setCallAttemptSettings,
    session,
    statuses,
    loadStatuses,
  } = useStore();
  const [propertyTags, setPropertyTags] = useState<string[]>([]);
  const [savedFlash, setSavedFlash] = useState(false);

  useEffect(() => {
    if (session?.siftConnected || session?.demoMode) {
      void loadStatuses().catch(() => undefined);
      void api
        .propertyTags()
        .then((data) => {
          const list = unwrapList<{
            uuid?: string;
            title?: string;
            name?: string;
          }>(data);
          setPropertyTags(
            list.map((t) => t.title || t.name || "").filter(Boolean),
          );
        })
        .catch(() => setPropertyTags([]));
    }
  }, [session, loadStatuses]);

  const statusOptions = useMemo(() => {
    const base = statuses.length
      ? statuses
      : ["new_lead", "not_interested", "follow_up", "Warm Lead", "Hot Lead"];
    const selected = callAttemptSettings.afterDialStatus;
    if (selected && !base.includes(selected)) {
      return [selected, ...base];
    }
    return base;
  }, [statuses, callAttemptSettings.afterDialStatus]);

  function toggleHideStatus(status: FocusHideStatus) {
    const set = new Set(callAttemptSettings.hideStatuses);
    if (set.has(status)) set.delete(status);
    else set.add(status);
    setCallAttemptSettings({
      ...callAttemptSettings,
      hideStatuses: FOCUS_HIDE_STATUS_OPTIONS.map((o) => o.value).filter((v) =>
        set.has(v),
      ),
    });
  }

  function patch(p: Partial<typeof callAttemptSettings>) {
    setCallAttemptSettings({ ...callAttemptSettings, ...p });
  }

  const voiceNumbers = useAllowedVoiceNumbers();

  const rotatePool = callAttemptSettings.callerRotatePool;
  const poolSet = useMemo(() => new Set(rotatePool), [rotatePool]);

  function togglePoolNumber(phoneNumber: string) {
    const next = new Set(poolSet);
    if (next.has(phoneNumber)) next.delete(phoneNumber);
    else next.add(phoneNumber);
    // Keep Twilio list order for stable rotation.
    patch({
      callerRotatePool: voiceNumbers
        .map((n) => n.phoneNumber)
        .filter((n) => next.has(n)),
    });
  }

  function selectAllPool() {
    patch({
      callerRotatePool: voiceNumbers.map((n) => n.phoneNumber),
    });
  }

  function clearPool() {
    patch({ callerRotatePool: [] });
  }

  return (
    <div className="settings-panel">
      <div className="settings-panel-intro">
        <h2>Focus mode</h2>
        <p>
          Local preferences for manual calling. Each next number is staged,
          never auto-dialed.
        </p>
      </div>

      <section className="settings-card">
        <div className="call-attempt-head">
          <div>
            <h3>Phone settings</h3>
          </div>
        </div>

        <div className="phone-settings-block">
          <h4 className="phone-settings-subhead">Call from</h4>
          <CallerIdSelect id="settings-default-caller" label="This call" />
          <p className="hint" style={{ marginTop: 8 }}>
            Your default is the number on your profile. This only changes the
            number for the call you are on.
          </p>
        </div>

        <div className="phone-settings-block">
          <div className="call-attempt-controls">
            <div className="field rotate-toggle-field">
              <div className="sift-toggle-row">
                <div>
                  <label htmlFor="rotate-enabled">Auto-rotate outbound number</label>
                </div>
                <button
                  id="rotate-enabled"
                  type="button"
                  role="switch"
                  aria-checked={callAttemptSettings.callerRotateEnabled}
                  className={`sift-toggle ${callAttemptSettings.callerRotateEnabled ? "is-on" : ""}`}
                  onClick={() =>
                    patch({
                      callerRotateEnabled:
                        !callAttemptSettings.callerRotateEnabled,
                    })
                  }
                >
                  <span className="sift-toggle-thumb" />
                </button>
              </div>
            </div>
            <div className="field">
              <label htmlFor="rotate-props">Every N properties</label>
              <div className="input-wrap">
                <input
                  id="rotate-props"
                  type="number"
                  min={1}
                  disabled={!callAttemptSettings.callerRotateEnabled}
                  value={callAttemptSettings.callerRotateEveryProperties}
                  onChange={(e) =>
                    patch({
                      callerRotateEveryProperties: Math.max(
                        1,
                        Number(e.target.value) || 5,
                      ),
                    })
                  }
                />
              </div>
            </div>
            <div className="field">
              <label htmlFor="rotate-dials">Every N dials</label>
              <div className="input-wrap">
                <input
                  id="rotate-dials"
                  type="number"
                  min={1}
                  disabled={!callAttemptSettings.callerRotateEnabled}
                  value={callAttemptSettings.callerRotateEveryDials}
                  onChange={(e) =>
                    patch({
                      callerRotateEveryDials: Math.max(
                        1,
                        Number(e.target.value) || 25,
                      ),
                    })
                  }
                />
              </div>
            </div>
            <p className="hint" style={{ gridColumn: "1 / -1" }}>
              Whichever hits first rotates, then both counters reset.
            </p>
          </div>

          <div className="rotate-pool">
            <div className="rotate-pool-head">
              <strong>Rotation pool</strong>
              <div className="row">
                <button
                  type="button"
                  className="btn-ghost"
                  disabled={
                    !callAttemptSettings.callerRotateEnabled ||
                    !voiceNumbers.length
                  }
                  onClick={selectAllPool}
                >
                  All
                </button>
                <button
                  type="button"
                  className="btn-ghost"
                  disabled={!callAttemptSettings.callerRotateEnabled}
                  onClick={clearPool}
                >
                  Clear
                </button>
              </div>
            </div>
            <p className="hint" style={{ marginBottom: 8 }}>
              {rotatePool.length
                ? `Rotating through ${rotatePool.length} selected number${rotatePool.length === 1 ? "" : "s"}.`
                : "No pool selected — SiftPhone will rotate through every voice number on the account."}
            </p>
            {!voiceNumbers.length ? (
              <p className="hint">Connect Twilio to choose numbers for the pool.</p>
            ) : (
              <div className="focus-hide-statuses">
                {voiceNumbers.map((n) => {
                  const checked =
                    rotatePool.length === 0
                      ? true
                      : poolSet.has(n.phoneNumber);
                  const indeterminate = rotatePool.length === 0;
                  return (
                    <label
                      key={n.sid}
                      className={`focus-hide-status ${!callAttemptSettings.callerRotateEnabled ? "is-disabled" : ""}`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={!callAttemptSettings.callerRotateEnabled}
                        ref={(el) => {
                          if (el) el.indeterminate = indeterminate;
                        }}
                        onChange={() => {
                          if (rotatePool.length === 0) {
                            // Leaving "all" mode: start a real pool with this number toggled off.
                            patch({
                              callerRotatePool: voiceNumbers
                                .map((x) => x.phoneNumber)
                                .filter((p) => p !== n.phoneNumber),
                            });
                            return;
                          }
                          togglePoolNumber(n.phoneNumber);
                        }}
                      />
                      <span className="pii">
                        {formatPhoneWithLabel(n.phoneNumber, n.friendlyName)}
                      </span>
                      {n.capabilities.sms ? " · SMS" : ""}
                    </label>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      </section>

      <section className="settings-card">
        <div className="call-attempt-head">
          <div>
            <h3>Numbers shown in Focus mode</h3>
            <p>Hide these phone statuses. Only shown numbers count toward completion.</p>
          </div>
        </div>
        <div className="focus-hide-statuses">
          {FOCUS_HIDE_STATUS_OPTIONS.map((opt) => {
            const checked = callAttemptSettings.hideStatuses.includes(opt.value);
            return (
              <label key={opt.value} className="focus-hide-status">
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={() => toggleHideStatus(opt.value)}
                />
                <span>{opt.label}</span>
              </label>
            );
          })}
        </div>
      </section>

      <section className="settings-card">
        <div className="call-attempt-head">
          <div>
            <h3>After dialing through</h3>
            <p>
              When every shown number is dialed or skipped, SiftPhone can update
              status, add a tag, and count a call attempt. Turn on Auto to apply
              without asking; leave Auto off to get a prompt with these defaults
              filled in.
            </p>
          </div>
          <span className="call-attempt-badge">Optional</span>
        </div>

        <div className="after-dial-settings">
          <div className="after-dial-setting">
            <label className="after-dial-enable">
              <input
                type="checkbox"
                checked={callAttemptSettings.afterDialStatusEnabled}
                onChange={(e) =>
                  patch({ afterDialStatusEnabled: e.target.checked })
                }
              />
              <strong>Property status</strong>
            </label>
            <div className="input-wrap">
              <select
                value={callAttemptSettings.afterDialStatus ?? ""}
                disabled={!callAttemptSettings.afterDialStatusEnabled}
                onChange={(e) =>
                  patch({ afterDialStatus: e.target.value || null })
                }
              >
                <option value="">Select a status…</option>
                {statusOptions.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </select>
            </div>
            <label className="after-dial-auto">
              <input
                type="checkbox"
                checked={callAttemptSettings.afterDialStatusAuto}
                disabled={!callAttemptSettings.afterDialStatusEnabled}
                onChange={(e) =>
                  patch({ afterDialStatusAuto: e.target.checked })
                }
              />
              Auto-apply (no prompt)
            </label>
          </div>

          <div className="after-dial-setting">
            <label className="after-dial-enable">
              <input
                type="checkbox"
                checked={callAttemptSettings.afterDialTagEnabled}
                onChange={(e) =>
                  patch({ afterDialTagEnabled: e.target.checked })
                }
              />
              <strong>Property tag</strong>
            </label>
            {propertyTags.length ? (
              <div className="input-wrap" style={{ marginBottom: 8 }}>
                <select
                  value=""
                  disabled={!callAttemptSettings.afterDialTagEnabled}
                  onChange={(e) => {
                    const t = e.target.value;
                    if (t) patch({ afterDialTag: t });
                  }}
                >
                  <option value="">Pick from your tags…</option>
                  {propertyTags.map((t) => (
                    <option key={t} value={t}>
                      {t}
                    </option>
                  ))}
                </select>
              </div>
            ) : null}
            <div className="input-wrap">
              <input
                value={callAttemptSettings.afterDialTag ?? ""}
                disabled={!callAttemptSettings.afterDialTagEnabled}
                placeholder="e.g. Called through"
                onChange={(e) =>
                  patch({ afterDialTag: e.target.value.trim() || null })
                }
              />
            </div>
            <label className="after-dial-auto">
              <input
                type="checkbox"
                checked={callAttemptSettings.afterDialTagAuto}
                disabled={!callAttemptSettings.afterDialTagEnabled}
                onChange={(e) => patch({ afterDialTagAuto: e.target.checked })}
              />
              Auto-apply (no prompt)
            </label>
          </div>
        </div>
      </section>

      <section className="call-attempt-card settings-card">
        <div className="call-attempt-head">
          <div>
            <h3>Call attempt automation</h3>
            <p>
              One property-level increment after every shown number on the
              contact has been dialed (or skipped) in this Focus session.
            </p>
          </div>
          <span className="call-attempt-badge">Optional</span>
        </div>

        <div className="call-attempt-controls">
          <div className="field">
            <label htmlFor="attempt-enabled">Auto-increment</label>
            <label className="toggle-row" htmlFor="attempt-enabled">
              <span>{callAttemptSettings.enabled ? "Enabled" : "Disabled"}</span>
              <input
                id="attempt-enabled"
                type="checkbox"
                checked={callAttemptSettings.enabled}
                onChange={(e) => patch({ enabled: e.target.checked })}
              />
            </label>
            <p className="hint">
              When off, call attempts still appear in the finish prompt with the
              checkbox ready to tick.
            </p>
          </div>

          <div className="field">
            <label htmlFor="attempt-rule">When to count</label>
            <div className="input-wrap">
              <select
                id="attempt-rule"
                value={callAttemptSettings.rule}
                onChange={(e) =>
                  patch({ rule: e.target.value as CallAttemptRule })
                }
              >
                <option value="all_eligible">
                  After all shown numbers are dialed
                </option>
                <option value="first_correct">
                  On first correct number confirmed
                </option>
                <option value="manual">Always offer in finish prompt</option>
              </select>
            </div>
          </div>
        </div>

        <div className="call-attempt-rules">
          {(
            [
              {
                id: "all_eligible" as const,
                title: "After all shown numbers are dialed",
                copy: "When every Focus-visible number on this contact has been dialed or skipped.",
              },
              {
                id: "first_correct" as const,
                title: "On first correct number confirmed",
                copy: "Requires a Correct disposition this session.",
              },
              {
                id: "manual" as const,
                title: "Always offer in finish prompt",
                copy: "Include call attempts in the wrap-up prompt whenever you finish the shown numbers.",
              },
            ] as const
          ).map((opt) => (
            <button
              key={opt.id}
              type="button"
              className={`call-attempt-rule ${callAttemptSettings.rule === opt.id ? "selected" : ""}`}
              onClick={() => patch({ rule: opt.id })}
            >
              <span className="call-attempt-radio" />
              <span>
                <strong>{opt.title}</strong>
                <em>{opt.copy}</em>
              </span>
            </button>
          ))}
        </div>
      </section>

      <div className="settings-save-row">
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => {
            setSavedFlash(true);
            window.setTimeout(() => setSavedFlash(false), 1600);
          }}
        >
          {savedFlash ? "Saved" : "Save preferences"}
        </button>
        <span className="muted">Changes stay on this device.</span>
      </div>
    </div>
  );
}
