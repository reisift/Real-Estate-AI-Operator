import { useState, type FormEvent } from "react";
import { api } from "../lib/api";
import {
  LINE_PURPOSES,
  PURPOSE_LABELS,
  ROLE_DEFAULT_PURPOSES,
  ROLE_LABELS,
  USER_ROLES,
  type LinePurpose,
  type TeamMember,
  type UserRole,
} from "../lib/lines";
import { formatPhone } from "../lib/phone";
import { useStore } from "../state/store";
import { useTeam } from "../state/team";

export function UsersSettings() {
  const { config, profile, members, lines, saveMember } = useTeam();
  const { session } = useStore();
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<UserRole>("cold_caller");
  const [purposes, setPurposes] = useState<LinePurpose[]>(ROLE_DEFAULT_PURPOSES.cold_caller);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const admin = profile.role === "admin";

  if (!config.configured) {
    return (
      <div className="settings-section">
        <h2>Users</h2>
        <p className="muted">
          Finish setting up this project before your team can use this phone
          and before you can add users. Finish <code>START_HERE.md</code> in
          the AI Operator repo, including Supabase and Fly, then ask the AI to
          set up this phone. Until then this browser is the only user.
        </p>
      </div>
    );
  }

  if (!admin) {
    return (
      <div className="settings-section">
        <h2>Users</h2>
        <p className="muted">An admin invites people and decides which numbers they can use.</p>
      </div>
    );
  }

  function togglePurpose(current: LinePurpose[], purpose: LinePurpose): LinePurpose[] {
    const next = current.includes(purpose)
      ? current.filter((item) => item !== purpose)
      : [...current, purpose];
    return next.length ? next : current;
  }

  async function onInvite(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      await api.inviteUser({
        email: email.trim(),
        password,
        displayName: name.trim(),
        role,
        allowedPurposes: purposes,
      });
      setMsg(
        `Created ${email.trim()}. Share that password with them. They sign in and change it under Profile. No email is sent.`,
      );
      setEmail("");
      setName("");
      setPassword("");
    } catch (error) {
      setErr(error instanceof Error ? error.message : "Could not invite that person");
    } finally {
      setBusy(false);
    }
  }

  async function onSave(member: TeamMember) {
    setErr(null);
    try {
      await saveMember(member);
    } catch (error) {
      setErr(error instanceof Error ? error.message : "Could not update that user");
    }
  }

  return (
    <div className="settings-section">
      <h2>Users</h2>
      <p className="muted">
        Add a person with an email and a temporary password, then tell them the
        password yourself. They change it under Profile. Set the number they
        call from here. A cold caller only sees the batches you check.
      </p>
      <form onSubmit={(e) => void onInvite(e)}>
          <div className="field-row">
            <div className="field">
              <label htmlFor="invite-name">Name</label>
              <input id="invite-name" value={name} onChange={(e) => setName(e.target.value)} required />
            </div>
            <div className="field">
              <label htmlFor="invite-email">Email</label>
              <input
                id="invite-email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>
          </div>
          <div className="field">
            <label htmlFor="invite-password">Temporary password</label>
            <input
              id="invite-password"
              type="text"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="off"
              required
              minLength={8}
            />
          </div>
          <div className="field">
            <label htmlFor="invite-role">Role</label>
            <select
              id="invite-role"
              value={role}
              onChange={(e) => {
                const next = e.target.value as UserRole;
                setRole(next);
                setPurposes(ROLE_DEFAULT_PURPOSES[next]);
              }}
            >
              {USER_ROLES.filter((item) => item !== "admin").map((item) => (
                <option key={item} value={item}>
                  {ROLE_LABELS[item]}
                </option>
              ))}
            </select>
          </div>
          <PurposeChecks
            selected={purposes}
            onToggle={(purpose) => setPurposes((current) => togglePurpose(current, purpose))}
          />
          <button className="btn btn-primary" type="submit" disabled={busy}>
            {busy ? "Creating…" : "Create user"}
          </button>
        </form>

      {members.length ? (
        <ul className="softphone-phone-list" style={{ marginTop: 20 }}>
          {members.map((member) => (
            <MemberRow
              key={member.id}
              member={member}
              lines={lines}
              numbers={session?.twilioNumbers ?? []}
              onSave={onSave}
            />
          ))}
        </ul>
      ) : null}
      {msg ? <p className="muted">{msg}</p> : null}
      {err ? <p className="error">{err}</p> : null}
    </div>
  );
}

function PurposeChecks({
  selected,
  onToggle,
}: {
  selected: LinePurpose[];
  onToggle: (purpose: LinePurpose) => void;
}) {
  return (
    <div className="field">
      <span className="muted">Numbers they can use</span>
      <div className="row">
        {LINE_PURPOSES.map((purpose) => (
          <label key={purpose}>
            <input
              type="checkbox"
              checked={selected.includes(purpose)}
              onChange={() => onToggle(purpose)}
            />{" "}
            {PURPOSE_LABELS[purpose]}
          </label>
        ))}
      </div>
    </div>
  );
}

function MemberRow({
  member,
  lines,
  numbers,
  onSave,
}: {
  member: TeamMember;
  lines: Record<string, LinePurpose>;
  numbers: { sid: string; phoneNumber: string; friendlyName: string; capabilities: { voice: boolean } }[];
  onSave: (member: TeamMember) => Promise<void>;
}) {
  const [role, setRole] = useState(member.role);
  const [purposes, setPurposes] = useState(member.allowedPurposes);
  const [caller, setCaller] = useState(member.defaultCallerId);
  const choices = numbers.filter((n) => {
    if (!n.capabilities.voice) return false;
    if (role === "admin") return true;
    return purposes.includes(lines[n.phoneNumber] ?? "cold_call");
  });

  return (
    <li>
      <div>
        <strong>{member.displayName || member.email || "User"}</strong>
        <div className="muted">{member.email}</div>
        <div className="row" style={{ marginTop: 8 }}>
          <select
            aria-label={`Role for ${member.email || member.displayName}`}
            value={role}
            onChange={(e) => {
              const next = e.target.value as UserRole;
              const nextPurposes = ROLE_DEFAULT_PURPOSES[next];
              setRole(next);
              setPurposes(nextPurposes);
              const purpose = lines[caller] ?? "cold_call";
              if (next !== "admin" && caller && !nextPurposes.includes(purpose)) setCaller("");
            }}
          >
            {USER_ROLES.map((item) => (
              <option key={item} value={item}>
                {ROLE_LABELS[item]}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() =>
              void onSave({ ...member, role, allowedPurposes: purposes, defaultCallerId: caller })
            }
          >
            Save
          </button>
        </div>
        <div className="field">
          <label htmlFor={`caller-${member.id}`}>Default outbound number</label>
          <select
            id={`caller-${member.id}`}
            value={choices.some((n) => n.phoneNumber === caller) ? caller : ""}
            onChange={(e) => setCaller(e.target.value)}
          >
            <option value="">No number yet</option>
            {choices.map((n) => (
              <option key={n.sid} value={n.phoneNumber}>
                {formatPhone(n.phoneNumber)}
                {n.friendlyName && n.friendlyName !== n.phoneNumber ? ` · ${n.friendlyName}` : ""}
              </option>
            ))}
          </select>
        </div>
        <PurposeChecks
          selected={purposes}
          onToggle={(purpose) =>
            setPurposes((current) => {
              const next = current.includes(purpose)
                ? current.filter((item) => item !== purpose)
                : [...current, purpose];
              return next.length ? next : current;
            })
          }
        />
      </div>
    </li>
  );
}
