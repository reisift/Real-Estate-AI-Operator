import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { createClient, type Session, type SupabaseClient } from "@supabase/supabase-js";
import { api, setAccessToken } from "../lib/api";
import { digitsOnly } from "../lib/phone";
import { useStore } from "./store";
import {
  loadLocalLines,
  loadLocalProfile,
  parsePurposes,
  parseRole,
  purposeLabel,
  saveLocalLines,
  saveLocalProfile,
  type LinePurpose,
  type LocalProfile,
  type TeamMember,
} from "../lib/lines";

type TeamConfig = {
  configured: boolean;
  url: string;
  anonKey: string;
};

type Team = {
  config: TeamConfig;
  authReady: boolean;
  session: Session | null;
  profile: LocalProfile;
  lines: Record<string, LinePurpose>;
  members: TeamMember[];
  authError: string | null;
  signIn: (email: string, password: string) => Promise<void>;
  signUp: (email: string, password: string, displayName: string) => Promise<string>;
  changePassword: (currentPassword: string, nextPassword: string) => Promise<void>;
  signOut: () => Promise<void>;
  saveProfile: (next: LocalProfile) => Promise<void>;
  datasiftApiKey: string;
  saveLine: (phoneNumber: string, purpose: LinePurpose) => Promise<void>;
  saveMember: (member: TeamMember) => Promise<void>;
  purposeFor: (phoneNumber: string) => string;
};

function sameCaller(a: string, b: string) {
  const left = digitsOnly(a);
  const right = digitsOnly(b);
  return Boolean(left) && (left === right || left === `1${right}` || right === `1${left}`);
}

const Ctx = createContext<Team | null>(null);

export function TeamProvider({ children }: { children: ReactNode }) {
  const [config, setConfig] = useState<TeamConfig>({
    configured: false,
    url: "",
    anonKey: "",
  });
  const [client, setClient] = useState<SupabaseClient | null>(null);
  const [authReady, setAuthReady] = useState(false);
  const [session, setSession] = useState<Session | null>(null);
  const [profile, setProfile] = useState<LocalProfile>(loadLocalProfile);
  const [lines, setLines] = useState<Record<string, LinePurpose>>(loadLocalLines);
  const [members, setMembers] = useState<TeamMember[]>([]);
  const [authError, setAuthError] = useState<string | null>(null);

  setAccessToken(session?.access_token ?? null);

  const phoneSession = useStore().session;
  const selectNumber = useStore().selectNumber;
  const connectDatasift = useStore().connectDatasift;
  const clearDatasift = useStore().clearDatasift;
  const [datasiftApiKey, setDatasiftApiKey] = useState("");
  const twilioNumbers = phoneSession?.twilioNumbers;
  const appliedCaller = useRef("");
  useEffect(() => {
    if (!profile.defaultCallerId || !phoneSession?.twilioConnected) return;
    const key = `${session?.user.id ?? "local"}:${profile.defaultCallerId}`;
    if (appliedCaller.current === key) return;
    const match = (phoneSession.twilioNumbers ?? []).find(
      (n) => n.capabilities.voice && sameCaller(n.phoneNumber, profile.defaultCallerId),
    );
    if (!match) return;
    appliedCaller.current = key;
    if (sameCaller(phoneSession.twilio?.callerId ?? "", match.phoneNumber)) return;
    void selectNumber(match.phoneNumber).catch(() => {
      appliedCaller.current = "";
    });
  }, [
    config.configured,
    profile.defaultCallerId,
    phoneSession?.twilioConnected,
    phoneSession?.twilio?.callerId,
    phoneSession?.twilioNumbers,
    selectNumber,
    session?.user.id,
  ]);
  useEffect(() => {
    if (!config.configured || !session) return;
    let cancel = false;
    void api
      .visibleLines()
      .then((result) => {
        if (cancel || !result.lines) return;
        const next: Record<string, LinePurpose> = {};
        for (const [phone, purpose] of Object.entries(result.lines)) {
          next[phone] = parsePurposes([purpose])[0] ?? "cold_call";
        }
        setLines(next);
        saveLocalLines(next);
      })
      .catch(() => undefined);
    return () => {
      cancel = true;
    };
  }, [config.configured, session, twilioNumbers]);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const cfg = await api.publicConfig();
        if (cancelled) return;
        const next = {
          configured: Boolean(cfg.configured && cfg.url && cfg.anonKey),
          url: cfg.url,
          anonKey: cfg.anonKey,
        };
        setConfig(next);
        if (!next.configured) {
          setAuthReady(true);
          return;
        }
        const supabase = createClient(next.url, next.anonKey, {
          auth: { persistSession: true, autoRefreshToken: true },
        });
        setClient(supabase);
        const { data } = await supabase.auth.getSession();
        if (cancelled) return;
        setSession(data.session);
        setAuthReady(true);
        supabase.auth.onAuthStateChange((_event, nextSession) => {
          setSession(nextSession);
        });
      } catch {
        if (!cancelled) setAuthReady(true);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const refreshTeam = useCallback(
    async (supabase: SupabaseClient, userId: string) => {
      await supabase.rpc("claim_admin");
      const [{ data: row }, { data: people }, keyResult] = await Promise.all([
        supabase
          .from("profiles")
          .select("display_name, email, default_caller_id, role, allowed_purposes")
          .eq("id", userId)
          .maybeSingle(),
        supabase
          .from("profiles")
          .select("id, display_name, email, default_caller_id, role, allowed_purposes"),
        supabase
          .from("user_datasift_keys")
          .select("api_key")
          .eq("user_id", userId)
          .maybeSingle(),
      ]);
      if (keyResult.error) throw new Error(keyResult.error.message);
      const keyRow = keyResult.data;
      if (row) {
        const next: LocalProfile = {
          displayName: String(row.display_name ?? ""),
          email: String(row.email ?? ""),
          defaultCallerId: String(row.default_caller_id ?? ""),
          role: parseRole(String(row.role ?? "")),
          allowedPurposes: parsePurposes(row.allowed_purposes),
        };
        setProfile(next);
        saveLocalProfile(next);
      }
      const key = String(keyRow?.api_key ?? "");
      setDatasiftApiKey(key);
      setMembers(
        (people ?? []).map((person) => ({
          id: String(person.id),
          displayName: String(person.display_name ?? ""),
          email: String(person.email ?? ""),
          defaultCallerId: String(person.default_caller_id ?? ""),
          role: parseRole(String(person.role ?? "")),
          allowedPurposes: parsePurposes(person.allowed_purposes),
        })),
      );
      return key;
    },
    [],
  );

  useEffect(() => {
    if (!config.configured || !client || !session?.user) return;
    let cancel = false;
    void (async () => {
      await clearDatasift();
      if (cancel) return;
      try {
        const key = await refreshTeam(client, session.user.id);
        if (cancel || !key) return;
        await connectDatasift(key);
      } catch {
        /* Connections shows the DataSift error after a manual save */
      }
    })();
    return () => {
      cancel = true;
    };
  }, [
    config.configured,
    client,
    session?.user?.id,
    refreshTeam,
    clearDatasift,
    connectDatasift,
  ]);

  const signIn = useCallback(
    async (email: string, password: string) => {
      if (!client) throw new Error("Supabase is not configured.");
      setAuthError(null);
      const { error } = await client.auth.signInWithPassword({ email, password });
      if (error) {
        setAuthError(error.message);
        throw error;
      }
    },
    [client],
  );

  const signUp = useCallback(
    async (email: string, password: string, displayName: string) => {
      if (!client) throw new Error("Supabase is not configured.");
      setAuthError(null);
      const { data, error } = await client.auth.signUp({ email, password });
      if (error) {
        setAuthError(error.message);
        throw error;
      }
      if (data.user) {
        await client.from("profiles").upsert({
          id: data.user.id,
          display_name: displayName.trim(),
          email: email.trim(),
        });
        await client.rpc("claim_admin");
        const next = {
          ...loadLocalProfile(),
          displayName: displayName.trim(),
          email: email.trim(),
          defaultCallerId: "",
        };
        setProfile(next);
        saveLocalProfile(next);
      }
      return data.session
        ? ""
        : "Check your email to confirm the account, then sign in. You can turn off email confirmation in the Supabase Auth settings for a team that shares this phone.";
    },
    [client],
  );

  const changePassword = useCallback(
    async (currentPassword: string, nextPassword: string) => {
      if (!client || !session?.user.email) throw new Error("Sign in first.");
      if (nextPassword.length < 8) throw new Error("Password needs at least 8 characters.");
      const { error: check } = await client.auth.signInWithPassword({
        email: session.user.email,
        password: currentPassword,
      });
      if (check) throw new Error("That current password is wrong.");
      const { error } = await client.auth.updateUser({ password: nextPassword });
      if (error) throw new Error(error.message);
    },
    [client, session?.user.email],
  );

  const signOut = useCallback(async () => {
    if (!client) return;
    setDatasiftApiKey("");
    await clearDatasift();
    await client.auth.signOut();
    setSession(null);
  }, [client, clearDatasift]);

  const saveProfile = useCallback(
    async (next: LocalProfile) => {
      setProfile(next);
      saveLocalProfile(next);
      if (!client || !session?.user) return;
      const { error } = await client
        .from("profiles")
        .update({
          display_name: next.displayName.trim(),
          default_caller_id: next.defaultCallerId || null,
          updated_at: new Date().toISOString(),
        })
        .eq("id", session.user.id);
      if (error) throw error;
    },
    [client, session?.user],
  );

  const saveMember = useCallback(
    async (member: TeamMember) => {
      if (!client) return;
      const { error } = await client
        .from("profiles")
        .update({
          role: member.role,
          allowed_purposes: member.allowedPurposes,
          default_caller_id: member.defaultCallerId || null,
          updated_at: new Date().toISOString(),
        })
        .eq("id", member.id);
      if (error) throw error;
      setMembers((current) =>
        current.map((row) => (row.id === member.id ? member : row)),
      );
      if (session?.user.id === member.id) {
        const next = {
          displayName: member.displayName,
          email: member.email,
          defaultCallerId: member.defaultCallerId,
          role: member.role,
          allowedPurposes: member.allowedPurposes,
        };
        setProfile(next);
        saveLocalProfile(next);
      }
    },
    [client, session?.user.id],
  );

  const saveLine = useCallback(
    async (phoneNumber: string, purpose: LinePurpose) => {
      const next = { ...lines, [phoneNumber]: purpose };
      setLines(next);
      saveLocalLines(next);
      if (!client || !session?.user) return;
      const { error } = await client.from("twilio_lines").upsert({
        phone_number: phoneNumber,
        purpose,
        updated_at: new Date().toISOString(),
      });
      if (error) throw error;
    },
    [client, lines, session?.user],
  );

  const purposeFor = useCallback(
    (phoneNumber: string) => purposeLabel(lines[phoneNumber]),
    [lines],
  );

  const value = useMemo<Team>(
    () => ({
      config,
      authReady,
      session,
      profile,
      lines,
      members,
      authError,
      signIn,
      signUp,
      changePassword,
      signOut,
      saveProfile,
      datasiftApiKey,
      saveLine,
      saveMember,
      purposeFor,
    }),
    [
      config,
      authReady,
      session,
      profile,
      lines,
      members,
      authError,
      signIn,
      signUp,
      changePassword,
      signOut,
      saveProfile,
      datasiftApiKey,
      saveLine,
      saveMember,
      purposeFor,
    ],
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useTeam() {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useTeam outside provider");
  return ctx;
}

/** Numbers this person may use. Admins, and a browser with no Supabase, see every line. */
export function useAllowedNumbers(capability: "voice" | "sms") {
  const { session } = useStore();
  const { profile, lines, config } = useTeam();
  return useMemo(() => {
    return (session?.twilioNumbers ?? []).filter((n) => {
      if (capability === "voice" && !n.capabilities.voice) return false;
      if (capability === "sms" && !n.capabilities.sms) return false;
      if (!config.configured || profile.role === "admin") return true;
      const purpose = lines[n.phoneNumber];
      return Boolean(purpose) && profile.allowedPurposes.includes(purpose);
    });
  }, [
    session?.twilioNumbers,
    capability,
    config.configured,
    profile.role,
    profile.allowedPurposes,
    lines,
  ]);
}

export function useAllowedVoiceNumbers() {
  return useAllowedNumbers("voice");
}
