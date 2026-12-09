import { Device, Call } from "@twilio/voice-sdk";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import type { CallState } from "../types";

type Options = {
  enabled: boolean;
  callerId: string | null;
  onDisconnected?: () => void;
  /**
   * When false, inbound invites are ignored on this device so the
   * always-on SoftPhone is the one that rings.
   */
  incoming?: boolean;
};

export function useTwilioDevice({
  enabled,
  callerId,
  onDisconnected,
  incoming = true,
}: Options) {
  const deviceRef = useRef<Device | null>(null);
  const callRef = useRef<Call | null>(null);
  const dialGeneration = useRef(0);
  const directionRef = useRef<"in" | "out" | null>(null);
  const answeredRef = useRef(false);
  const [ready, setReady] = useState(false);
  const [callState, setCallState] = useState<CallState>("idle");
  const [incomingFrom, setIncomingFrom] = useState<string | null>(null);
  const [incomingCalled, setIncomingCalled] = useState<string | null>(null);
  const [incomingPurpose, setIncomingPurpose] = useState<string | null>(null);
  const [muted, setMuted] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const timerRef = useRef<number | null>(null);
  const onDisconnectedRef = useRef(onDisconnected);
  onDisconnectedRef.current = onDisconnected;

  const clearTimer = () => {
    if (timerRef.current) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
  };

  const finishCall = (state: CallState, notify: boolean) => {
    clearTimer();
    callRef.current = null;
    setIncomingFrom(null);
    setIncomingCalled(null);
    setIncomingPurpose(null);
    setCallState(state);
    setMuted(false);
    const outbound = directionRef.current === "out";
    directionRef.current = null;
    if (notify && (outbound || answeredRef.current)) {
      onDisconnectedRef.current?.();
    }
    answeredRef.current = false;
  };

  const attachCall = (call: Call) => {
    call.on("ringing", () => setCallState("ringing"));
    call.on("accept", () => {
      answeredRef.current = true;
      setCallState("open");
      clearTimer();
      const started = Date.now();
      timerRef.current = window.setInterval(() => {
        setElapsed(Math.floor((Date.now() - started) / 1000));
      }, 500);
    });
    call.on("disconnect", () => finishCall("closed", true));
    call.on("cancel", () => finishCall("closed", false));
    call.on("reject", () => finishCall("idle", false));
    call.on("error", (e) => {
      setError(e.message || "Call error");
      setCallState("error");
    });
  };

  const destroyDevice = useCallback(async () => {
    clearTimer();
    try {
      callRef.current?.disconnect();
    } catch {
      /* ignore */
    }
    callRef.current = null;
    try {
      deviceRef.current?.destroy();
    } catch {
      /* ignore */
    }
    deviceRef.current = null;
    setReady(false);
    setCallState("idle");
    setIncomingFrom(null);
    setIncomingCalled(null);
    setIncomingPurpose(null);
    setMuted(false);
  }, []);

  useEffect(() => {
    if (!enabled) {
      void destroyDevice();
      return;
    }

    let cancelled = false;

    (async () => {
      try {
        setError(null);
        const { token } = await api.twilioToken();
        if (cancelled) return;
        const device = new Device(token, {
          logLevel: 1,
          codecPreferences: [Call.Codec.Opus, Call.Codec.PCMU],
        });
        device.on("registered", () => {
          if (!cancelled) setReady(true);
        });
        device.on("unregistered", () => {
          if (!cancelled) setReady(false);
        });
        device.on("error", (e) => {
          setError(e.message || "Twilio device error");
          setCallState("error");
        });
        device.on("tokenWillExpire", () => {
          void api
            .twilioToken()
            .then(({ token: next }) => device.updateToken(next))
            .catch((err: unknown) => {
              setError(err instanceof Error ? err.message : "Token refresh failed");
            });
        });
        device.on("incoming", (call) => {
          if (!incoming) {
            call.ignore();
            return;
          }
          if (callRef.current) {
            call.reject();
            return;
          }
          directionRef.current = "in";
          answeredRef.current = false;
          callRef.current = call;
          setIncomingFrom(call.parameters.From || "Unknown");
          setIncomingCalled(call.customParameters.get("Called") || "");
          setIncomingPurpose(call.customParameters.get("Purpose") || "");
          setCallState("incoming");
          setError(null);
          setElapsed(0);
          setMuted(false);
          attachCall(call);
        });
        await device.register();
        deviceRef.current = device;
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to init Twilio");
          setReady(false);
        }
      }
    })();

    return () => {
      cancelled = true;
      void destroyDevice();
    };
  }, [enabled, destroyDevice, incoming]);

  const hangup = useCallback(() => {
    dialGeneration.current += 1;
    const call = callRef.current;
    try {
      call?.disconnect();
    } catch {
      /* already gone */
    }
    try {
      deviceRef.current?.disconnectAll();
    } catch {
      /* already gone */
    }
    if (!call) {
      setCallState((state) =>
        state === "connecting" || state === "ringing" ? "closed" : state,
      );
    }
  }, []);

  const answer = useCallback(() => {
    const call = callRef.current;
    if (!call) return;
    call.accept();
  }, []);

  const decline = useCallback(() => {
    callRef.current?.reject();
  }, []);

  const toggleMute = useCallback(() => {
    const call = callRef.current;
    if (!call) return;
    const next = !call.isMuted();
    call.mute(next);
    setMuted(next);
  }, []);

  const sendDigits = useCallback((digits: string) => {
    const call = callRef.current;
    if (!call || !digits) return;
    try {
      call.sendDigits(digits);
    } catch {
      /* ignore */
    }
  }, []);

  const dial = useCallback(
    async (to: string) => {
      const device = deviceRef.current;
      if (!device || !ready) {
        throw new Error("Twilio device not ready");
      }
      if (callRef.current) {
        throw new Error("Already on a call — hang up first");
      }
      setError(null);
      setCallState("connecting");
      setElapsed(0);
      directionRef.current = "out";
      answeredRef.current = false;
      const generation = dialGeneration.current;
      const call = await device.connect({
        params: {
          To: to,
          callerId: callerId || "",
        },
      });
      if (generation !== dialGeneration.current) {
        try {
          call.disconnect();
        } catch {
          /* already gone */
        }
        callRef.current = null;
        setCallState("closed");
        return;
      }
      callRef.current = call;
      attachCall(call);
    },
    [ready, callerId],
  );

  const inCall =
    callState === "connecting" ||
    callState === "ringing" ||
    callState === "open";

  return {
    ready,
    callState,
    incomingFrom,
    incomingCalled,
    incomingPurpose,
    inCall,
    muted,
    error,
    elapsed,
    dial,
    answer,
    decline,
    hangup,
    toggleMute,
    sendDigits,
  };
}

export function formatElapsed(seconds: number): string {
  const m = Math.floor(seconds / 60)
    .toString()
    .padStart(2, "0");
  const s = (seconds % 60).toString().padStart(2, "0");
  return `${m}:${s}`;
}
