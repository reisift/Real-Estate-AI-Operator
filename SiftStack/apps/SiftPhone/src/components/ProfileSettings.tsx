import { useEffect, useState, type FormEvent } from "react";
import { formatPhone } from "../lib/phone";
import { useStore } from "../state/store";
import { useAllowedVoiceNumbers, useTeam } from "../state/team";

export function ProfileSettings() {
  const { selectNumber } = useStore();
  const { config, session: auth, profile, saveProfile, signOut, changePassword } = useTeam();
  const numbers = useAllowedVoiceNumbers();
  const [name, setName] = useState(profile.displayName);
  const [callerId, setCallerId] = useState(profile.defaultCallerId);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [currentPassword, setCurrentPassword] = useState("");
  const [nextPassword, setNextPassword] = useState("");
  const [passwordMsg, setPasswordMsg] = useState<string | null>(null);
  const [passwordErr, setPasswordErr] = useState<string | null>(null);
  const [changingPassword, setChangingPassword] = useState(false);

  useEffect(() => {
    setName(profile.displayName);
    setCallerId(profile.defaultCallerId);
  }, [profile.displayName, profile.defaultCallerId]);

  async function onSaveProfile(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setErr(null);
    setMsg(null);
    try {
      await saveProfile({ ...profile, displayName: name, defaultCallerId: callerId });
      if (callerId) await selectNumber(callerId);
      setMsg(
        config.configured
          ? "Profile saved for this team."
          : "Saved on this browser. Add Supabase to share it with the team.",
      );
    } catch (error) {
      setErr(error instanceof Error ? error.message : "Could not save the profile");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="settings-section">
      <h2>Your profile</h2>
      <p className="muted">
        Your name and the number you call from. That number is your outbound
        number. There is no default on the Twilio account. The list is only
        the numbers an admin gave you.
      </p>
      {config.configured ? (
        <p className="muted">
          Signed in{auth?.user.email ? ` as ${auth.user.email}` : ""}.{" "}
          <button type="button" className="btn-ghost" onClick={() => void signOut()}>
            Sign out
          </button>
        </p>
      ) : (
        <p className="muted">
          Supabase is not set on this machine, so this profile stays in the
          browser. The Fly setup shares one team.
        </p>
      )}

      <form onSubmit={(e) => void onSaveProfile(e)}>
        <div className="field">
          <label htmlFor="profile-name">Name</label>
          <input
            id="profile-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Your name"
          />
        </div>
        <div className="field">
          <label htmlFor="profile-caller">Your phone number</label>
          <select
            id="profile-caller"
            value={callerId}
            onChange={(e) => setCallerId(e.target.value)}
          >
            <option value="">Choose a Twilio number</option>
            {numbers.map((n) => (
              <option key={n.sid} value={n.phoneNumber}>
                {formatPhone(n.phoneNumber)}
                {n.friendlyName && n.friendlyName !== n.phoneNumber
                  ? ` · ${n.friendlyName}`
                  : ""}
              </option>
            ))}
          </select>
          {!numbers.length ? (
            <p className="muted">
              Connect Twilio first. An admin labels each number, then it shows up here.
            </p>
          ) : null}
        </div>
        <button className="btn btn-primary" type="submit" disabled={saving}>
          {saving ? "Saving…" : "Save profile"}
        </button>
      </form>
      {msg ? <p className="muted">{msg}</p> : null}
      {err ? <p className="error">{err}</p> : null}

      {config.configured && auth ? (
        <form
          style={{ marginTop: 28 }}
          onSubmit={(event) => {
            event.preventDefault();
            setChangingPassword(true);
            setPasswordErr(null);
            setPasswordMsg(null);
            void changePassword(currentPassword, nextPassword)
              .then(() => {
                setCurrentPassword("");
                setNextPassword("");
                setPasswordMsg("Password updated.");
              })
              .catch((error: unknown) => {
                setPasswordErr(error instanceof Error ? error.message : "Could not change the password");
              })
              .finally(() => setChangingPassword(false));
          }}
        >
          <h2>Password</h2>
          <p className="muted">
            Type the password you have now, including a temporary one, then the
            new password. Nothing is emailed.
          </p>
          <div className="field">
            <label htmlFor="profile-current-password">Current password</label>
            <input
              id="profile-current-password"
              type="password"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              autoComplete="current-password"
              required
            />
          </div>
          <div className="field">
            <label htmlFor="profile-next-password">New password</label>
            <input
              id="profile-next-password"
              type="password"
              value={nextPassword}
              onChange={(e) => setNextPassword(e.target.value)}
              autoComplete="new-password"
              required
              minLength={8}
            />
          </div>
          <button className="btn btn-secondary" type="submit" disabled={changingPassword}>
            {changingPassword ? "Updating…" : "Change password"}
          </button>
          {passwordMsg ? <p className="muted">{passwordMsg}</p> : null}
          {passwordErr ? <p className="error">{passwordErr}</p> : null}
        </form>
      ) : null}
    </div>
  );
}
