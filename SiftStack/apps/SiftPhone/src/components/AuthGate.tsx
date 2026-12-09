import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { api } from "../lib/api";
import { useTeam } from "../state/team";

export function AuthGate({ children }: { children: ReactNode }) {
  const { config, authReady, session, authError, signIn } = useTeam();
  const [needsAdmin, setNeedsAdmin] = useState<boolean | null>(null);
  const [canCreateAdmin, setCanCreateAdmin] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!config.configured || session) return;
    let cancel = false;
    void api
      .teamStatus()
      .then((status) => {
        if (!cancel) {
          setNeedsAdmin(status.needsAdmin);
          setCanCreateAdmin(status.canCreateAdmin);
        }
      })
      .catch(() => {
        if (!cancel) setNeedsAdmin(false);
      });
    return () => {
      cancel = true;
    };
  }, [config.configured, session]);

  if (!authReady || (config.configured && !session && needsAdmin === null)) {
    return <div className="banner">Loading…</div>;
  }
  if (!config.configured || session) return <>{children}</>;

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setNotice(null);
    try {
      if (canCreateAdmin) {
        await api.bootstrapAdmin({
          email: email.trim(),
          password,
          displayName: name.trim(),
        });
        setNeedsAdmin(false);
      }
      await signIn(email.trim(), password);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Could not sign in");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-screen">
      <form className="auth-card" onSubmit={(e) => void onSubmit(e)}>
        <h1>{canCreateAdmin ? "Create the admin" : "Sign in"}</h1>
        <p className="muted">
          {canCreateAdmin
            ? "This login is saved in Supabase. The hosted phone uses the same email and password, and it stays on this page until you sign in."
            : needsAdmin
              ? "This phone is locked. Create the admin on your computer first. That account is already in Supabase, and this page only signs in."
              : "Email and password. An admin creates other people and gives them a temporary password."}
        </p>
        {canCreateAdmin ? (
          <div className="field">
            <label htmlFor="auth-name">Name</label>
            <input
              id="auth-name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
            />
          </div>
        ) : null}
        <div className="field">
          <label htmlFor="auth-email">Email</label>
          <input
            id="auth-email"
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            autoComplete="username"
            required
          />
        </div>
        <div className="field">
          <label htmlFor="auth-password">Password</label>
          <input
            id="auth-password"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete={canCreateAdmin ? "new-password" : "current-password"}
            required
            minLength={8}
          />
        </div>
        {authError ? <p className="error">{authError}</p> : null}
        {notice ? <p className="error">{notice}</p> : null}
        <button className="btn btn-primary" type="submit" disabled={busy}>
          {busy ? "Working…" : canCreateAdmin ? "Create admin and sign in" : "Sign in"}
        </button>
      </form>
    </div>
  );
}
