import { useEffect, useMemo, useRef, useState } from "react";
import { formatElapsed, useTwilioDevice } from "../hooks/useTwilioDevice";
import { api, unwrapList } from "../lib/api";
import { briefMessages, formatNoteWhen, type BoardMessage } from "../lib/messageBrief";
import {
  digitsOnly,
  formatPhone,
  labelList,
  ownerName,
  propertyAddress,
  propertyStatusLabel,
  propertyStreet,
  toE164,
} from "../lib/phone";
import { visibleFocusPhones } from "../lib/callAttempts";
import { canonicalPropertyStatus } from "../lib/storage";
import { useStore } from "../state/store";
import { useAllowedVoiceNumbers } from "../state/team";
import type { SiftPhone, SiftProperty } from "../types";
import {
  AfterDialPrompt,
  type AfterDialDraft,
} from "./AfterDialPrompt";
import { DispositionPanel } from "./DispositionPanel";
import { SmsCompose } from "./SmsCompose";

function phoneKey(number: string): string {
  return digitsOnly(number);
}

function nextUndoneIndex(
  list: SiftPhone[],
  done: string[],
  afterIndex: number,
): number {
  for (let i = afterIndex + 1; i < list.length; i++) {
    if (!done.includes(phoneKey(list[i].number))) return i;
  }
  for (let i = 0; i < list.length; i++) {
    if (!done.includes(phoneKey(list[i].number))) return i;
  }
  return -1;
}

function callAttemptLabel(property: SiftProperty): string {
  const raw = property.predictivecall_attempts;
  if (raw == null || raw === "") return "…";
  const n = Number(raw);
  return Number.isFinite(n) ? String(n) : "…";
}

export function FocusMode() {
  const {
    session,
    queue,
    focusIndex,
    setFocusIndex,
    currentProperty,
    setCurrentProperty,
    lastDialedNumber,
    setLastDialedNumber,
    exitFocus,
    callAttemptSettings,
    statuses,
    selectNumber,
  } = useStore();
  const allowedVoice = useAllowedVoiceNumbers();

  const [detailError, setDetailError] = useState<string | null>(null);
  const [showDisposition, setShowDisposition] = useState(false);
  /** Index of the phone staged for the next manual call. */
  const [phoneIndex, setPhoneIndex] = useState(0);
  /**
   * Numbers tried this Focus visit (called, skipped, or dispositioned) —
   * order-independent so out-of-order dialing still completes the set.
   */
  const [triedKeys, setTriedKeys] = useState<string[]>([]);
  /** Correct numbers confirmed this session (for first_correct rule). */
  const [correctConfirmed, setCorrectConfirmed] = useState(false);
  const [attemptCounted, setAttemptCounted] = useState(false);
  /** Unified wrap-up after all shown numbers are worked. */
  const [afterDialDone, setAfterDialDone] = useState(false);
  const [showAfterDialPrompt, setShowAfterDialPrompt] = useState(false);
  const [afterDialSaving, setAfterDialSaving] = useState(false);
  const [afterDialError, setAfterDialError] = useState<string | null>(null);
  const [afterDialInitial, setAfterDialInitial] = useState<AfterDialDraft>({
    applyStatus: false,
    status: "",
    applyTag: false,
    tag: "",
    applyAttempts: false,
  });
  const [afterDialOffer, setAfterDialOffer] = useState({
    status: false,
    tag: false,
    attempts: false,
  });
  const [propertyTagOptions, setPropertyTagOptions] = useState<string[]>([]);
  const [propertiesSinceRotate, setPropertiesSinceRotate] = useState(0);
  const [dialsSinceRotate, setDialsSinceRotate] = useState(0);
  const [showTextPanel, setShowTextPanel] = useState(false);
  const [boardNotes, setBoardNotes] = useState<BoardMessage[]>([]);
  const [boardError, setBoardError] = useState<string | null>(null);
  const [boardOpen, setBoardOpen] = useState(false);
  const [boardLoading, setBoardLoading] = useState(false);
  const [activity, setActivity] = useState<{
    lastTouched: string | null;
    totalCalls: number;
    truncated: boolean;
  } | null>(null);
  const [activityError, setActivityError] = useState<string | null>(null);
  const [activityLoading, setActivityLoading] = useState(false);
  const phoneListRef = useRef<HTMLDivElement | null>(null);

  const liveVoice = Boolean(session && !session.demoMode && session.twilioConnected && session.twilio?.callerId);
  const device = useTwilioDevice({
    enabled: liveVoice,
    callerId: session?.twilio?.callerId ?? null,
    onDisconnected: () => setShowDisposition(true),
    incoming: false,
  });

  useEffect(() => {
    const item = queue[focusIndex];
    if (!item) {
      setCurrentProperty(null);
      return;
    }
    setPhoneIndex(0);
    setTriedKeys([]);
    setCorrectConfirmed(false);
    setAttemptCounted(false);
    setAfterDialDone(false);
    setShowAfterDialPrompt(false);
    setAfterDialError(null);
    setShowDisposition(false);
    setLastDialedNumber(null);
    setBoardOpen(false);
    setBoardNotes([]);
    setBoardError(null);
    let cancelled = false;
    void (async () => {
      setDetailError(null);
      try {
        const fresh = await api.property(item.uuid);
        if (!cancelled) {
          setCurrentProperty(fresh as typeof item);
        }
      } catch (err) {
        if (!cancelled) {
          setCurrentProperty(item);
          setDetailError(
            err instanceof Error ? err.message : "Could not refresh property",
          );
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [queue, focusIndex, setCurrentProperty, setLastDialedNumber]);

  useEffect(() => {
    if (!currentProperty?.uuid) return;
    if (!session?.siftConnected && !session?.demoMode) return;
    let cancelled = false;
    setBoardLoading(true);
    void api
      .propertyMessages(currentProperty.uuid, currentProperty.owner?.uuid)
      .then((data) => {
        if (cancelled) return;
        setBoardNotes(data.notes ?? []);
        setBoardError(data.errors?.[0] ?? null);
      })
      .catch((err) => {
        if (cancelled) return;
        setBoardNotes([]);
        setBoardError(
          err instanceof Error ? err.message : "Could not load the message board",
        );
      })
      .finally(() => {
        if (!cancelled) setBoardLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [
    currentProperty?.uuid,
    currentProperty?.owner?.uuid,
    session?.siftConnected,
    session?.demoMode,
  ]);

  useEffect(() => {
    if (!currentProperty?.uuid) return;
    if (!session?.siftConnected && !session?.demoMode) return;
    let cancelled = false;
    setActivity(null);
    setActivityError(null);
    setActivityLoading(true);
    void api
      .propertyActivity(currentProperty.uuid)
      .then((data) => {
        if (cancelled) return;
        setActivity(data);
      })
      .catch((err) => {
        if (cancelled) return;
        setActivity(null);
        setActivityError(
          err instanceof Error ? err.message : "Could not load activity",
        );
      })
      .finally(() => {
        if (!cancelled) setActivityLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [currentProperty?.uuid, session?.siftConnected, session?.demoMode]);

  const allPhones = (currentProperty?.owner?.phones ?? []).map((ph) => ({
    ...ph,
    tags: labelList(ph.tags),
  }));
  const propertyLists = labelList(currentProperty?.lists);
  const boardBrief = briefMessages(boardNotes);
  /** Only statuses allowed by Focus settings — drives UI + attempt completion. */
  const phones = useMemo(
    () => visibleFocusPhones(allPhones, callAttemptSettings.hideStatuses),
    [allPhones, callAttemptSettings.hideStatuses],
  );
  const hiddenCount = Math.max(0, allPhones.length - phones.length);

  const stagedPhone: SiftPhone | null = phones[phoneIndex] ?? null;
  const remainingAfterStaged = useMemo(() => {
    if (!phones.length) return 0;
    return phones.filter((ph, i) => {
      if (i === phoneIndex) return false;
      return !triedKeys.includes(phoneKey(ph.number));
    }).length;
  }, [phones, phoneIndex, triedKeys]);

  const hasMoreNumbersOnProperty = useMemo(() => {
    if (!phones.length) return false;
    const currentKey = lastDialedNumber
      ? phoneKey(lastDialedNumber)
      : stagedPhone
        ? phoneKey(stagedPhone.number)
        : null;
    return phones.some((ph) => {
      const key = phoneKey(ph.number);
      if (currentKey && key === currentKey) return false;
      return !triedKeys.includes(key);
    });
  }, [phones, triedKeys, lastDialedNumber, stagedPhone]);

  // If hide-settings change mid-property, keep phoneIndex on a visible row.
  useEffect(() => {
    if (!phones.length) {
      setPhoneIndex(0);
      return;
    }
    if (phoneIndex >= phones.length) {
      setPhoneIndex(0);
    }
  }, [phones, phoneIndex]);

  // Scroll only the phone-list viewport to the staged / live number.
  useEffect(() => {
    const root = phoneListRef.current;
    if (!root) return;
    const targetKey = lastDialedNumber
      ? phoneKey(lastDialedNumber)
      : phones[phoneIndex]
        ? phoneKey(phones[phoneIndex].number)
        : null;
    if (!targetKey) return;
    const row = root.querySelector(
      `[data-phone-key="${CSS.escape(targetKey)}"]`,
    ) as HTMLElement | null;
    row?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [phoneIndex, lastDialedNumber, phones, device.inCall]);

  function goToProperty(nextIndex: number) {
    if (device.inCall) return;
    setShowDisposition(false);
    setShowAfterDialPrompt(false);
    setLastDialedNumber(null);
    setPhoneIndex(0);
    setTriedKeys([]);
    setCorrectConfirmed(false);
    setAttemptCounted(false);
    setAfterDialDone(false);
    setShowAfterDialPrompt(false);
    if (nextIndex < 0 || nextIndex >= queue.length) {
      exitFocus();
      return;
    }
    setFocusIndex(nextIndex);
  }

  async function maybeRotateCaller(reason: "property" | "dial") {
    const s = callAttemptSettings;
    if (!s.callerRotateEnabled || !session?.twilioConnected || session.demoMode) {
      return;
    }
    const voiceNumbers = allowedVoice;
    const pool = (s.callerRotatePool ?? [])
      .map((n) => n.trim())
      .filter(Boolean);
    const rotateList =
      pool.length > 0
        ? voiceNumbers.filter((n) => pool.includes(n.phoneNumber))
        : voiceNumbers;
    if (rotateList.length < 2) return;

    const nextProps =
      reason === "property" ? propertiesSinceRotate + 1 : propertiesSinceRotate;
    const nextDials =
      reason === "dial" ? dialsSinceRotate + 1 : dialsSinceRotate;
    setPropertiesSinceRotate(nextProps);
    setDialsSinceRotate(nextDials);

    const hitProps = nextProps >= s.callerRotateEveryProperties;
    const hitDials = nextDials >= s.callerRotateEveryDials;
    if (!hitProps && !hitDials) return;

    const current = session.twilio?.callerId ?? "";
    const idx = Math.max(
      0,
      rotateList.findIndex((n) => n.phoneNumber === current),
    );
    const next = rotateList[(idx + 1) % rotateList.length];
    if (!next || next.phoneNumber === current) return;
    try {
      await selectNumber(next.phoneNumber);
      setPropertiesSinceRotate(0);
      setDialsSinceRotate(0);
    } catch {
      /* keep current caller id */
    }
  }

  function advanceProperty() {
    void maybeRotateCaller("property");
    goToProperty(focusIndex + 1);
  }

  function skipProperty() {
    void maybeRotateCaller("property");
    goToProperty(focusIndex + 1);
  }

  const proposedAfterDialStatus = useMemo(() => {
    const raw = callAttemptSettings.afterDialStatus?.trim() || null;
    if (!raw) return null;
    return canonicalPropertyStatus(raw, statuses) ?? raw;
  }, [callAttemptSettings.afterDialStatus, statuses]);

  const proposedAfterDialTag =
    callAttemptSettings.afterDialTag?.trim() || null;

  useEffect(() => {
    if (!(session?.siftConnected || session?.demoMode)) return;
    void api
      .propertyTags()
      .then((data) => {
        const list = unwrapList<{
          uuid?: string;
          title?: string;
          name?: string;
        }>(data);
        setPropertyTagOptions(
          list.map((t) => t.title || t.name || "").filter(Boolean),
        );
      })
      .catch(() => setPropertyTagOptions([]));
  }, [session?.siftConnected, session?.demoMode]);

  function propertyStatusLabelOf(status: SiftProperty["status"]): string {
    if (typeof status === "string") return status.trim();
    if (status && typeof status === "object" && status.title) {
      return String(status.title).trim();
    }
    return "";
  }

  function attemptsEligible(corrected: boolean, allShownTried: boolean) {
    const { rule } = callAttemptSettings;
    if (rule === "all_eligible") return allShownTried;
    if (rule === "first_correct") return corrected;
    return allShownTried; // manual — still offer at finish
  }

  async function applyAfterDialActions(draft: AfterDialDraft) {
    if (!currentProperty) return;
    setAfterDialSaving(true);
    setAfterDialError(null);
    try {
      let nextProp = currentProperty;
      if (draft.applyStatus && draft.status.trim()) {
        const current = propertyStatusLabelOf(nextProp.status);
        const next = draft.status.trim();
        if (current.toLowerCase() !== next.toLowerCase()) {
          await api.setStatus(nextProp.uuid, next);
          nextProp = { ...nextProp, status: next };
        }
      }
      if (draft.applyTag && draft.tag.trim()) {
        await api.addPropertyTags(nextProp.uuid, [draft.tag.trim()]);
      }
      if (draft.applyAttempts && !attemptCounted) {
        const bumped = await api.incrementCallAttempts(nextProp.uuid);
        nextProp = {
          ...nextProp,
          predictivecall_attempts: bumped.predictivecall_attempts,
        };
        setAttemptCounted(true);
      }
      setCurrentProperty(nextProp);
      setShowAfterDialPrompt(false);
      setAfterDialDone(true);
      advanceProperty();
    } catch (err) {
      setAfterDialError(
        err instanceof Error ? err.message : "Could not finish property updates",
      );
    } finally {
      setAfterDialSaving(false);
    }
  }

  /**
   * When every Focus-visible number has been dialed/skipped:
   * auto-apply configured actions, otherwise open a wrap-up prompt
   * with defaults filled in.
   */
  function finishPropertyOrPrompt(
    nextTried: string[],
    corrected: boolean,
    shown: SiftPhone[] = phones,
  ) {
    const shownKeys = shown.map((p) => phoneKey(p.number));
    const allShownTried =
      shownKeys.length > 0 && shownKeys.every((k) => nextTried.includes(k));

    if (!allShownTried) {
      const nextIdx = nextUndoneIndex(shown, nextTried, phoneIndex);
      if (nextIdx >= 0) {
        setPhoneIndex(nextIdx);
        return;
      }
    }

    if (!allShownTried) {
      advanceProperty();
      return;
    }

    if (afterDialDone) {
      advanceProperty();
      return;
    }

    const s = callAttemptSettings;
    const wantStatus = Boolean(
      s.afterDialStatusEnabled && proposedAfterDialStatus,
    );
    const wantTag = Boolean(s.afterDialTagEnabled && proposedAfterDialTag);
    const wantAttempts =
      !attemptCounted && attemptsEligible(corrected, true);

    const autoStatus = wantStatus && s.afterDialStatusAuto;
    const autoTag = wantTag && s.afterDialTagAuto;
    const autoAttempts = wantAttempts && s.enabled;

    const needPromptStatus = wantStatus && !s.afterDialStatusAuto;
    const needPromptTag = wantTag && !s.afterDialTagAuto;
    const needPromptAttempts = wantAttempts && !s.enabled;

    const draft: AfterDialDraft = {
      applyStatus: needPromptStatus,
      status: proposedAfterDialStatus ?? "",
      applyTag: needPromptTag,
      tag: proposedAfterDialTag ?? "",
      applyAttempts: needPromptAttempts,
    };

    // Auto pieces first (silent), then prompt for the rest.
    void (async () => {
      try {
        if (!currentProperty) {
          advanceProperty();
          return;
        }
        let nextProp = currentProperty;
        if (autoStatus && proposedAfterDialStatus) {
          const current = propertyStatusLabelOf(nextProp.status);
          if (
            current.toLowerCase() !== proposedAfterDialStatus.toLowerCase()
          ) {
            await api.setStatus(nextProp.uuid, proposedAfterDialStatus);
            nextProp = { ...nextProp, status: proposedAfterDialStatus };
          }
        }
        if (autoTag && proposedAfterDialTag) {
          await api.addPropertyTags(nextProp.uuid, [proposedAfterDialTag]);
        }
        if (autoAttempts) {
          const bumped = await api.incrementCallAttempts(nextProp.uuid);
          nextProp = {
            ...nextProp,
            predictivecall_attempts: bumped.predictivecall_attempts,
          };
          setAttemptCounted(true);
        }
        if (nextProp !== currentProperty) setCurrentProperty(nextProp);

        if (needPromptStatus || needPromptTag || needPromptAttempts) {
          setAfterDialOffer({
            status: needPromptStatus,
            tag: needPromptTag,
            attempts: needPromptAttempts,
          });
          setAfterDialInitial(draft);
          setShowAfterDialPrompt(true);
          return;
        }

        setAfterDialDone(true);
        advanceProperty();
      } catch (err) {
        setAfterDialError(
          err instanceof Error ? err.message : "Could not apply automations",
        );
        setAfterDialOffer({
          status: wantStatus,
          tag: wantTag,
          attempts: wantAttempts,
        });
        setAfterDialInitial({
          applyStatus: wantStatus,
          status: proposedAfterDialStatus ?? "",
          applyTag: wantTag,
          tag: proposedAfterDialTag ?? "",
          applyAttempts: wantAttempts,
        });
        setShowAfterDialPrompt(true);
      }
    })();
  }

  /** After a disposition: stage the next unfinished visible number, or finish. */
  function afterDispositionSaved(updatedProperty?: SiftProperty) {
    if (device.inCall) return;
    if (updatedProperty) {
      setCurrentProperty(updatedProperty);
    }

    const list = visibleFocusPhones(
      updatedProperty?.owner?.phones ?? allPhones,
      callAttemptSettings.hideStatuses,
    );
    const dialedKey = lastDialedNumber ? phoneKey(lastDialedNumber) : null;
    const nextTried = dialedKey
      ? Array.from(new Set([...triedKeys, dialedKey]))
      : triedKeys;

    // Detect Correct confirmation from the just-saved owner phones.
    let corrected = correctConfirmed;
    if (dialedKey && updatedProperty?.owner?.phones) {
      const ph = updatedProperty.owner.phones.find(
        (p) => phoneKey(p.number) === dialedKey,
      );
      if (ph && String(ph.status).toUpperCase() === "CORRECT") {
        corrected = true;
        setCorrectConfirmed(true);
      }
    }

    setTriedKeys(nextTried);
    setShowDisposition(false);
    setLastDialedNumber(null);

    const nextIdx = nextUndoneIndex(list, nextTried, phoneIndex);
    if (nextIdx >= 0) {
      setPhoneIndex(nextIdx);
      // Auto-count on first Correct if configured; wrap-up still runs at the end.
      if (
        callAttemptSettings.enabled &&
        callAttemptSettings.rule === "first_correct" &&
        corrected &&
        !attemptCounted &&
        currentProperty
      ) {
        const base = updatedProperty ?? currentProperty;
        void api
          .incrementCallAttempts(base.uuid)
          .then((bumped) => {
            setAttemptCounted(true);
            setCurrentProperty({
              ...base,
              predictivecall_attempts: bumped.predictivecall_attempts,
            });
          })
          .catch(() => undefined);
      }
      return;
    }

    finishPropertyOrPrompt(nextTried, corrected, list);
  }

  function stagePhoneAt(index: number) {
    if (device.inCall) return;
    setPhoneIndex(index);
    setShowDisposition(false);
    setLastDialedNumber(null);
  }

  function skipNumber() {
    if (device.inCall || !stagedPhone) return;
    const key = phoneKey(stagedPhone.number);
    const nextTried = Array.from(new Set([...triedKeys, key]));
    setTriedKeys(nextTried);
    setShowDisposition(false);
    setLastDialedNumber(null);

    const nextIdx = nextUndoneIndex(phones, nextTried, phoneIndex);
    if (nextIdx >= 0) {
      setPhoneIndex(nextIdx);
      return;
    }
    finishPropertyOrPrompt(nextTried, correctConfirmed);
  }

  async function callPhone(number: string) {
    if (device.inCall || device.callState === "connecting" || device.callState === "ringing") {
      return;
    }
    const e164 = toE164(number);
    const key = phoneKey(number);
    setLastDialedNumber(e164);
    setShowDisposition(false);
    setShowTextPanel(false);
    setTriedKeys((prev) =>
      prev.includes(key) ? prev : [...prev, key],
    );
    const idx = phones.findIndex((p) => phoneKey(p.number) === key);
    if (idx >= 0) setPhoneIndex(idx);
    void maybeRotateCaller("dial");
    if (session?.demoMode) {
      setShowDisposition(true);
      return;
    }
    await device.dial(e164);
  }

  if (!session) {
    return <div className="banner">Connect first.</div>;
  }

  if (!queue.length || !currentProperty) {
    return (
      <div>
        <div className="banner">No Focus queue. Select records and enter Focus mode.</div>
        <button className="btn" type="button" onClick={() => exitFocus()}>
          Back to Records
        </button>
      </div>
    );
  }

  const triedOnProperty = triedKeys.length;
  const saveLabel = hasMoreNumbersOnProperty
    ? "Save & next number"
    : focusIndex < queue.length - 1
      ? "Save & next property"
      : "Save & finish";

  return (
    <div className="focus-page">
      {showAfterDialPrompt && currentProperty ? (
        <AfterDialPrompt
          ownerLabel={ownerName(currentProperty.owner)}
          addressLabel={propertyAddress(currentProperty)}
          currentStatus={propertyStatusLabelOf(currentProperty.status) || null}
          statusOptions={statuses.length ? statuses : ["follow_up", "new_lead"]}
          tagOptions={propertyTagOptions}
          initial={afterDialInitial}
          showStatus={afterDialOffer.status}
          showTag={afterDialOffer.tag}
          showAttempts={afterDialOffer.attempts}
          phoneCount={phones.length}
          saving={afterDialSaving}
          error={afterDialError}
          onConfirm={(draft) => void applyAfterDialActions(draft)}
          onSkip={() => {
            setShowAfterDialPrompt(false);
            setAfterDialDone(true);
            advanceProperty();
          }}
        />
      ) : null}

      <div className="focus-workspace">
        <aside className="focus-card focus-queue-card">
          <p className="focus-card-title">Selected records</p>
          <p className="focus-card-sub">
            {queue.length} {queue.length === 1 ? "property" : "properties"}
          </p>
          <div className="focus-queue-scroll">
            {queue.map((p, i) => (
              <button
                key={p.uuid}
                type="button"
                className={`queue-item ${i === focusIndex ? "active" : ""}`}
                disabled={device.inCall}
                onClick={() => goToProperty(i)}
              >
                <div className="queue-item-owner pii">{ownerName(p.owner)}</div>
                <div className="queue-item-street pii">{propertyStreet(p)}</div>
              </button>
            ))}
          </div>
          <button
            type="button"
            className="btn btn-secondary focus-exit"
            disabled={device.inCall}
            onClick={() => exitFocus()}
          >
            Exit Focus
          </button>
        </aside>

        <section className="focus-detail-col">
          <div className="focus-card">
            <div className="focus-progress-tags">
              <span className="tag">
                Property {focusIndex + 1}/{queue.length}
              </span>
              <span className="tag">
                {phones.length
                  ? `Number ${Math.min(phoneIndex + 1, phones.length)}/${phones.length}`
                  : "No phones"}
              </span>
              <span className="tag tag-accent">
                {session.demoMode
                  ? "Demo"
                  : device.ready
                    ? "Voice ready"
                    : "Voice registering…"}
              </span>
            </div>
            <h2 className="focus-property-title pii">{propertyStreet(currentProperty)}</h2>
            <p className="focus-property-meta">
              <span className="pii">
                {propertyAddress(currentProperty)
                  .replace(propertyStreet(currentProperty), "")
                  .replace(/^,\s*/, "") || propertyAddress(currentProperty)}
              </span>
              {" · "}
              <span className="pii">{ownerName(currentProperty.owner)}</span>
            </p>
            {propertyLists.length ? (
              <div className="focus-lists" aria-label="Property lists">
                {propertyLists.map((list) => (
                  <span key={list} className="focus-list-chip">
                    {list}
                  </span>
                ))}
              </div>
            ) : (
              <p className="focus-advance-hint">No lists on this property.</p>
            )}
            <div className="focus-record-activity">
              <p>
                Current call attempts is {callAttemptLabel(currentProperty)}
              </p>
              <p className="muted">
                {activityLoading
                  ? "Loading activity…"
                  : activityError
                    ? activityError
                    : activity
                      ? `Last touched ${
                          activity.lastTouched
                            ? formatNoteWhen(activity.lastTouched)
                            : "never"
                        } · ${activity.totalCalls}${activity.truncated ? "+" : ""} total call${
                          activity.totalCalls === 1 ? "" : "s"
                        }`
                      : "Activity unavailable"}
              </p>
            </div>
            <div className="focus-board">
              <div className="focus-board-head">
                <p className="focus-card-title">Message board</p>
                <span className="muted">
                  {boardLoading
                    ? "Loading notes…"
                    : boardNotes.length
                      ? `${boardNotes.length} ${boardNotes.length === 1 ? "note" : "notes"}`
                      : "No notes yet"}
                </span>
              </div>
              {boardError ? <p className="focus-advance-hint">{boardError}</p> : null}
              {!boardLoading && boardBrief.whoLines.length ? (
                <ul className="focus-board-who">
                  {boardBrief.whoLines.map((line) => (
                    <li key={line} className="pii">{line}</li>
                  ))}
                </ul>
              ) : !boardLoading && boardBrief.excerpt ? (
                <p className="focus-property-meta pii">{boardBrief.excerpt}</p>
              ) : null}
              {boardBrief.newest ? (
                <p className="focus-advance-hint">
                  Latest {formatNoteWhen(boardBrief.newest.created)}
                  {boardBrief.newest.authorName ? (
                    <>
                      {" · "}
                      <span className="pii">{boardBrief.newest.authorName}</span>
                    </>
                  ) : (
                    ""
                  )}
                  {boardBrief.newest.board === "owner" ? " · Owner board" : " · Property board"}
                </p>
              ) : null}
              {boardNotes.length ? (
                <button
                  type="button"
                  className="btn btn-secondary focus-board-toggle"
                  aria-expanded={boardOpen}
                  onClick={() => setBoardOpen((open) => !open)}
                >
                  {boardOpen ? "Hide notes" : "Show notes"}
                </button>
              ) : null}
              {boardOpen ? (
                <ul className="focus-board-list">
                  {boardBrief.ordered.map((note) => (
                    <li key={note.uuid}>
                      <div className="focus-board-meta">
                        <strong className="pii">{note.authorName}</strong>
                        <span>
                          {formatNoteWhen(note.created)}
                          {note.pinned ? " · Pinned" : ""}
                          {note.board === "owner" ? " · Owner" : " · Property"}
                        </span>
                      </div>
                      <p className="pii">{note.message}</p>
                    </li>
                  ))}
                </ul>
              ) : null}
            </div>
            <div className="focus-property-status-row">
              <span
                className={`status-chip status-${String(propertyStatusLabel(currentProperty.status)).toLowerCase().includes("hot") ? "hot" : "default"}`}
              >
                {propertyStatusLabel(currentProperty.status)}
              </span>
              <span className="muted">
                {triedOnProperty} tried · {phones.length} shown
                {hiddenCount ? ` · ${hiddenCount} hidden by settings` : ""}
              </span>
            </div>
            {detailError ? <div className="banner error">{detailError}</div> : null}
            {device.error ? <div className="banner error">{device.error}</div> : null}
          </div>

          {stagedPhone && !device.inCall && !showDisposition ? (
            <div className="focus-card focus-next-up-card">
              <p className="focus-card-title">Next up</p>
              <p className="focus-next-number pii">{formatPhone(stagedPhone.number)}</p>
              <p className="focus-property-meta">
                {stagedPhone.type || "UNKNOWN"} · {stagedPhone.status || "UNKNOWN"}
                {remainingAfterStaged
                  ? ` · ${remainingAfterStaged} remaining`
                  : " · last number on this contact"}
              </p>
              {labelList(stagedPhone.tags).length ? (
                <div className="focus-phone-tags" aria-label="Phone tags">
                  {labelList(stagedPhone.tags).map((tag) => (
                    <span key={tag} className="focus-phone-tag">
                      {tag}
                    </span>
                  ))}
                </div>
              ) : (
                <p className="focus-advance-hint">No phone tags on this number.</p>
              )}
              {callAttemptSettings.callerRotateEnabled ? (
                <p className="focus-rotate-hint">
                  Rotate in{" "}
                  {Math.max(
                    0,
                    callAttemptSettings.callerRotateEveryProperties -
                      propertiesSinceRotate,
                  )}{" "}
                  props /{" "}
                  {Math.max(
                    0,
                    callAttemptSettings.callerRotateEveryDials - dialsSinceRotate,
                  )}{" "}
                  dials
                </p>
              ) : null}
              <div className="focus-next-actions">
                <button
                  className="btn btn-primary"
                  type="button"
                  disabled={
                    device.inCall ||
                    device.callState === "connecting" ||
                    device.callState === "ringing" ||
                    (session.demoMode ? false : !device.ready)
                  }
                  onClick={() => void callPhone(stagedPhone.number)}
                >
                  Call
                </button>
                <button
                  className="btn btn-secondary"
                  type="button"
                  onClick={() => setShowTextPanel((v) => !v)}
                >
                  {showTextPanel ? "Hide text" : "Text"}
                </button>
                <span className="muted">Staged only · You choose when to call</span>
              </div>
              {showTextPanel ? (
                <div className="focus-sms-panel">
                  <SmsCompose
                    toNumber={stagedPhone.number}
                    firstName={
                      currentProperty.owner?.first_name ||
                      ownerName(currentProperty.owner).split(" ")[0]
                    }
                    address={propertyAddress(currentProperty)}
                    company={currentProperty.owner?.company}
                    compact
                  />
                </div>
              ) : null}
            </div>
          ) : null}

          <div className="focus-card">
            <p className="focus-card-title">
              Phones · {phones.length} shown
            </p>
            <div className="focus-phones-viewport" ref={phoneListRef}>
              <div className="focus-phones-list">
              {phones.length === 0 ? (
                <p className="muted">
                  {allPhones.length
                    ? "No numbers to show — all phones match your Focus hide settings."
                    : "No phones on this owner."}
                </p>
              ) : (
                phones.map((ph, i) => {
                  const key = phoneKey(ph.number);
                  const tried = triedKeys.includes(key);
                  const staged = i === phoneIndex;
                  const isLive =
                    lastDialedNumber &&
                    phoneKey(lastDialedNumber) === key &&
                    device.inCall;
                  return (
                    <div
                      key={ph.number}
                      data-phone-key={key}
                      className={`phone-row ${staged ? "is-staged" : ""} ${tried ? "is-done" : ""} ${isLive ? "is-live" : ""}`}
                    >
                      <div className="phone-row-main">
                        <div className="phone-num pii">{formatPhone(ph.number)}</div>
                        <div className="muted">
                          {ph.type || "UNKNOWN"} · {ph.status || "UNKNOWN"}
                        </div>
                        {labelList(ph.tags).length ? (
                          <div className="focus-phone-tags">
                            {labelList(ph.tags).map((tag) => (
                              <span key={tag} className="focus-phone-tag">
                                {tag}
                              </span>
                            ))}
                          </div>
                        ) : null}
                      </div>
                      <span className={`tag ${staged && !tried ? "tag-accent" : ""}`}>
                        {isLive
                          ? "In call"
                          : tried
                            ? "Tried"
                            : staged
                              ? "Next up"
                              : "Not tried"}
                      </span>
                      {staged ? (
                        <button
                          className="btn btn-secondary"
                          type="button"
                          disabled={
                            device.inCall ||
                            device.callState === "connecting" ||
                            device.callState === "ringing" ||
                            (!session.demoMode && !device.ready)
                          }
                          onClick={() => void callPhone(ph.number)}
                        >
                          {tried ? "Call again" : "Call"}
                        </button>
                      ) : (
                        <button
                          className="btn btn-secondary"
                          type="button"
                          disabled={device.inCall}
                          onClick={() => stagePhoneAt(i)}
                        >
                          Stage
                        </button>
                      )}
                    </div>
                  );
                })
              )}
              </div>
            </div>
          </div>

          {device.inCall || device.callState === "closed" ? (
            <div className="focus-card call-bar">
              <div>
                <div className="muted">
                  {device.callState}
                  {lastDialedNumber ? (
                    <>
                      {" · "}
                      <span className="pii">{formatPhone(lastDialedNumber)}</span>
                    </>
                  ) : (
                    ""
                  )}
                </div>
                <div className="call-timer">{formatElapsed(device.elapsed)}</div>
              </div>
              <div className="row">
                {device.inCall ? (
                  <>
                    <button className="btn btn-secondary" type="button" onClick={device.toggleMute}>
                      {device.muted ? "Unmute" : "Mute"}
                    </button>
                    <button className="btn btn-danger" type="button" onClick={device.hangup}>
                      Hang up
                    </button>
                  </>
                ) : (
                  <button
                    className="btn btn-primary"
                    type="button"
                    onClick={() => setShowDisposition(true)}
                  >
                    Disposition
                  </button>
                )}
              </div>
            </div>
          ) : null}

          <div className="focus-card">
            <div className="focus-actions">
              {session.demoMode ? (
                <button
                  className="btn btn-secondary"
                  type="button"
                  disabled={!stagedPhone}
                  onClick={() => {
                    if (!stagedPhone) return;
                    setLastDialedNumber(toE164(stagedPhone.number));
                    setShowDisposition(true);
                  }}
                >
                  Simulate call ended
                </button>
              ) : null}
              <button
                className="btn btn-secondary"
                type="button"
                disabled={device.inCall || !stagedPhone}
                onClick={skipNumber}
              >
                Skip number
              </button>
              <button
                className="btn btn-secondary"
                type="button"
                disabled={device.inCall}
                onClick={skipProperty}
              >
                Skip property
              </button>
              <button
                className="btn btn-secondary"
                type="button"
                disabled={device.inCall || focusIndex >= queue.length - 1}
                onClick={advanceProperty}
              >
                Next property
              </button>
            </div>
            <p className="focus-advance-hint">
              Skip does not write to DataSift. Dispositions appear after a call
              ends.
            </p>
          </div>
        </section>

        <aside className="focus-outcome-col">
          {showDisposition ? (
            <div className="focus-card">
              <DispositionPanel
                property={currentProperty}
                dialedNumber={lastDialedNumber}
                disabled={device.inCall}
                saveLabel={saveLabel}
                onSavedNext={afterDispositionSaved}
                onPropertyUpdated={setCurrentProperty}
              />
            </div>
          ) : (
            <div className="focus-card">
              <p className="focus-card-title-lg">Outcome</p>
              <p className="focus-card-title">Ready when you are</p>
              <p className="focus-property-meta">
                Call the staged number. When the call ends, choose a disposition
                here.
              </p>
              <p className="focus-advance-hint">
                Saving stages the next shown number. SiftPhone never auto-dials.
              </p>
            </div>
          )}
          <div className="focus-card">
            <p className="focus-card-title">Property note</p>
            <p className="focus-property-meta">
              Notes you save on dispositions stay linked to this property in
              DataSift.
            </p>
            <p className="focus-advance-hint">
              Linked to{" "}
              <span className="pii">{propertyStreet(currentProperty)}</span>
              {" · "}
              <span className="pii">{ownerName(currentProperty.owner)}</span>
            </p>
          </div>
        </aside>
      </div>
    </div>
  );
}
