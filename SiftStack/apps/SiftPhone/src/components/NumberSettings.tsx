import { useState, type FormEvent } from "react";
import { api } from "../lib/api";
import { LINE_PURPOSES, PURPOSE_LABELS, type LinePurpose } from "../lib/lines";
import { formatPhone } from "../lib/phone";
import { useStore } from "../state/store";
import { useTeam } from "../state/team";

export function NumberSettings() {
  const { session, refreshNumbers } = useStore();
  const { lines, saveLine, profile, config, members } = useTeam();
  const [names, setNames] = useState<Record<string, string>>({});
  const [err, setErr] = useState<string | null>(null);
  const [busySid, setBusySid] = useState<string | null>(null);
  const [country, setCountry] = useState<"US" | "CA">("US");
  const [areaCode, setAreaCode] = useState("");
  const [contains, setContains] = useState("");
  const [purpose, setPurpose] = useState<LinePurpose>("cold_call");
  const [found, setFound] = useState<
    { phoneNumber: string; friendlyName: string; locality: string; region: string; sms: boolean }[]
  >([]);
  const [searching, setSearching] = useState(false);
  const [buying, setBuying] = useState<string | null>(null);
  const numbers = session?.twilioNumbers ?? [];
  const admin = !config.configured || profile.role === "admin";

  if (!admin) {
    return (
      <div className="settings-section">
        <h2>Twilio numbers</h2>
        <p className="muted">An admin labels the numbers and who can use them.</p>
      </div>
    );
  }

  async function onPurpose(phoneNumber: string, purpose: LinePurpose) {
    setErr(null);
    try {
      await saveLine(phoneNumber, purpose);
    } catch (error) {
      setErr(error instanceof Error ? error.message : "Could not save the line");
    }
  }

  async function onSearch(event: FormEvent) {
    event.preventDefault();
    setSearching(true);
    setErr(null);
    try {
      const result = await api.searchNumbers({ country, areaCode, contains });
      setFound(result.numbers);
      if (!result.numbers.length) setErr("No voice numbers matched that search.");
    } catch (error) {
      setErr(error instanceof Error ? error.message : "Could not search Twilio numbers");
    } finally {
      setSearching(false);
    }
  }

  async function onBuy(phoneNumber: string) {
    setBuying(phoneNumber);
    setErr(null);
    try {
      await api.buyNumber({ phoneNumber, purpose });
      await saveLine(phoneNumber, purpose);
      await refreshNumbers();
      setFound((current) => current.filter((row) => row.phoneNumber !== phoneNumber));
    } catch (error) {
      setErr(error instanceof Error ? error.message : "Could not buy that number");
    } finally {
      setBuying(null);
    }
  }

  async function onRename(sid: string, current: string) {
    const friendlyName = (names[sid] ?? current).trim();
    if (!friendlyName) return;
    setBusySid(sid);
    setErr(null);
    try {
      await api.renameNumber(sid, friendlyName);
      await refreshNumbers();
    } catch (error) {
      setErr(error instanceof Error ? error.message : "Could not rename the number");
    } finally {
      setBusySid(null);
    }
  }

  return (
    <div className="settings-section">
      <h2>Twilio numbers</h2>
      <p className="muted">
        The name is the internal name on the Twilio number. Cold calling, SMS,
        and direct mail are labels in this app. If the number is someone's
        default, their name shows on the row. A cold caller only sees the
        batches an admin gives them.
      </p>
      {session?.twilioConnected ? (
        <form onSubmit={(e) => void onSearch(e)}>
          <h3>Add a number</h3>
          <p className="muted">
            This buys the number on your Twilio account. Credit and auto
            recharge stay in Twilio. This app does not take payment.
          </p>
          <div className="field-row">
            <div className="field">
              <label htmlFor="buy-country">Country</label>
              <select
                id="buy-country"
                value={country}
                onChange={(e) => setCountry(e.target.value as "US" | "CA")}
              >
                <option value="US">United States</option>
                <option value="CA">Canada</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="buy-area">Area code</label>
              <input
                id="buy-area"
                inputMode="numeric"
                value={areaCode}
                onChange={(e) => setAreaCode(e.target.value.replace(/\D/g, "").slice(0, 3))}
                placeholder="614"
              />
            </div>
            <div className="field">
              <label htmlFor="buy-contains">Contains</label>
              <input
                id="buy-contains"
                inputMode="numeric"
                value={contains}
                onChange={(e) => setContains(e.target.value.replace(/\D/g, "").slice(0, 10))}
                placeholder="Optional"
              />
            </div>
            <div className="field">
              <label htmlFor="buy-batch">Batch</label>
              <select
                id="buy-batch"
                value={purpose}
                onChange={(e) => setPurpose(e.target.value as LinePurpose)}
              >
                {LINE_PURPOSES.map((item) => (
                  <option key={item} value={item}>
                    {PURPOSE_LABELS[item]}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <button className="btn btn-secondary" type="submit" disabled={searching}>
            {searching ? "Searching…" : "Search Twilio"}
          </button>
          {found.length ? (
            <ul className="softphone-phone-list">
              {found.map((row) => (
                <li key={row.phoneNumber}>
                  <div>
                    <div className="phone-num pii">{formatPhone(row.phoneNumber)}</div>
                    <div className="muted">
                      {[row.locality, row.region].filter(Boolean).join(", ") || "Local"}
                      {row.sms ? " · SMS" : ""}
                    </div>
                  </div>
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={buying === row.phoneNumber}
                    onClick={() => void onBuy(row.phoneNumber)}
                  >
                    {buying === row.phoneNumber ? "Buying…" : "Buy"}
                  </button>
                </li>
              ))}
            </ul>
          ) : null}
        </form>
      ) : null}
      {!session?.twilioConnected ? (
        <p className="muted">Connect Twilio first. Then the numbers on that account show up here.</p>
      ) : (
        <ul className="softphone-phone-list">
          {numbers.map((n) => {
            const owners = members.filter((member) => member.defaultCallerId === n.phoneNumber);
            const ownerLabel = owners
              .map((member) => member.displayName || member.email || "User")
              .join(", ");
            return (
            <li key={n.sid}>
              <div>
                <div className="phone-num pii">{formatPhone(n.phoneNumber)}</div>
                <div className="muted">
                  {ownerLabel || (PURPOSE_LABELS[lines[n.phoneNumber] ?? "cold_call"])}
                </div>
                <div className="row" style={{ marginTop: 8 }}>
                  <input
                    aria-label={`Internal name for ${n.phoneNumber}`}
                    value={names[n.sid] ?? n.friendlyName}
                    onChange={(e) =>
                      setNames((prev) => ({ ...prev, [n.sid]: e.target.value }))
                    }
                  />
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={busySid === n.sid}
                    onClick={() => void onRename(n.sid, n.friendlyName)}
                  >
                    {busySid === n.sid ? "Saving…" : "Save name"}
                  </button>
                </div>
              </div>
              <select
                aria-label={`What ${n.phoneNumber} is for`}
                value={lines[n.phoneNumber] ?? "cold_call"}
                onChange={(e) => void onPurpose(n.phoneNumber, e.target.value as LinePurpose)}
              >
                {LINE_PURPOSES.map((purpose) => (
                  <option key={purpose} value={purpose}>
                    {PURPOSE_LABELS[purpose]}
                  </option>
                ))}
              </select>
            </li>
            );
          })}
        </ul>
      )}
      {err ? <p className="error">{err}</p> : null}
    </div>
  );
}
