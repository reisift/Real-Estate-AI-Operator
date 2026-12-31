import { useEffect, useState } from "react";
import { RecordFilters } from "./RecordFilters";
import { Shell } from "./Shell";
import { channel } from "./channel";

type Summary = {
  job_id: string; preset: string; sender: string; touch: string; phase: string;
  counts: Record<string, number>;
};
type Overview = {account: string; configured: boolean; jobs: Summary[]};
type Recipient = {owner: string; record: string; contact: string; subject?: string; message: string};
type Job = {job_id: string; phase: string; plan: {recipients: Recipient[]}; statuses: Record<string, string>};

const email = channel === "SiftEmail";
const settings = window.location.pathname === "/settings";
const number = new Intl.NumberFormat();
function count(job: Summary) {
  return Object.values(job.counts).reduce((sum, x) => sum + x, 0);
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch("/api/dashboard" + path, { cache: "no-store", ...options });
  if (!response.ok) throw new Error("Unable to load the dashboard.");
  return response.json();
}

function Badge({ value }: {value: string}) {
  return <span className={"badge " + value}>{value}</span>;
}

export default function App() {
  const [data, setData] = useState<Overview>();
  const [query, setQuery] = useState("");
  const [phase, setPhase] = useState("");
  const [selected, select] = useState("");
  const [details, setDetails] = useState<Job>();
  const [warning, warn] = useState("");
  const [refresh, reload] = useState(0);
  const [creating, setCreating] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let stopped = false;
    let timer: number;
    async function poll() {
      try {
        const summary = await request<Overview>("");
        const found = selected && summary.jobs.some(j => j.job_id === selected);
        const job = found ? await request<Job>("/jobs/" + selected) : undefined;
        if (!stopped) {
          setData(summary);
          setDetails(job);
          if (selected && !found) select("");
          warn("");
        }
      } catch {
        if (!stopped) warn("Connection interrupted. Displayed results may be out of date.");
      } finally {
        if (!stopped) timer = window.setTimeout(poll, 5000);
      }
    }
    void poll();
    return () => { stopped = true; window.clearTimeout(timer); };
  }, [selected, refresh]);

  async function example() {
    setCreating(true);
    setFailed(false);
    try {
      const job = await request<Job>("/example", { method: "POST", headers: {"X-Sift-Preview": "1"} });
      select(job.job_id);
      setQuery("");
      setPhase("");
      reload(v => v + 1);
    } catch { setFailed(true); }
    finally { setCreating(false); }
  }

  const jobs = data?.jobs ?? [];
  const sum = (status: string) => jobs.reduce((total, row) => total + (row.counts[status] ?? 0), 0);
  const visible = jobs.filter(j => (!phase || phase === j.phase) &&
    [j.preset, j.sender, j.touch, j.job_id].join(" ").toLowerCase().includes(query.trim().toLowerCase()));
  const selectedRow = jobs.find(j => j.job_id === selected);
  const stats = [
    ["Campaigns", jobs.length],
    ["In preview", sum("preview")],
    ["Delivered", sum("delivered")],
    ["Replied", sum("replied")],
    ["Suppressed", sum("suppressed")],
    ["Failed", sum("failed")],
  ] as const;

  return <Shell title={settings ? "Settings" : "Campaigns"} primary="Campaigns" settings={settings}
    actions={<span className="app-tag">{channel} <span>Simulation</span></span>}>
    {warning && <p className="warning" role="alert">{warning} <button onClick={() => reload(r => r+1)}>Retry</button></p>}
    {data && !data.configured && <p className="warning">Set the account and two distinct API keys, then restart the service.</p>}
    {settings ? <section className="panel settings">
      <h2>{channel} connection</h2>
      <dl>
        <dt>Account</dt><dd>{data?.account || "Unconfigured"}</dd>
        <dt>API</dt><dd>{warning ? "Unavailable" : data?.configured ? "Ready" : "Check configuration"}</dd>
        <dt>Delivery</dt><dd>Simulation only</dd>
        <dt>Storage</dt><dd>In memory until restart</dd>
        <dt>Refresh</dt><dd>Every 5 seconds</dd>
      </dl>
      <p>Credentials are managed on the server. Use the separate review workflow for approvals.</p>
      <a href="/docs">API documentation</a> · <a href="/openapi.json">OpenAPI schema</a>
    </section> : <>
      <div className="heading">
        <div><h2>{email ? "Email" : "SMS"} activity</h2>
        <p>Review batches from Operator. No {email ? "emails" : "texts"} leave this simulation.</p></div>
        {data?.account === "demo" && data.configured &&
          <button className="primary" disabled={creating || !!warning} onClick={example}>
            {creating ? "Loading…" : "Open example batch"}
          </button>}
      </div>
      {failed && <p role="alert" className="warning">Could not open the example. Check the demo account and refresh.</p>}
      <div className="metrics">{stats.map(([label, value]) => <div key={label}>
        <span>{label}</span><strong>{data ? number.format(value) : "—"}</strong></div>)}</div>
      <RecordFilters />
      <div className="tools">
        <input type="search" placeholder="Search by preset, sender or batch ID" aria-label="Search batches"
               value={query} onChange={e => { setQuery(e.target.value); select(""); }} />
        <select aria-label="Batch status" value={phase} onChange={e => { setPhase(e.target.value); select(""); }}>
          <option value="">All statuses</option>
          <option value="preview">Preview</option><option value="submitted">Submitted</option><option value="cancelled">Cancelled</option>
        </select>
        <button onClick={() => reload(v => v+1)}>Refresh</button>
      </div>
      <div className="panel grid">
        <table><thead><tr><th>Preset</th><th>Sender</th><th>Status</th><th>Recipients</th><th>Replied</th><th>Suppressed</th></tr></thead>
        <tbody>{visible.map(row => <tr key={row.job_id} className={selected === row.job_id ? "selected" : ""}>
          <td><button className="link" aria-expanded={selected === row.job_id}
                      onClick={() => select(selected === row.job_id ? "" : row.job_id)}>{row.preset}</button>
            <small>{row.touch}</small></td>
          <td data-label="Sender">{row.sender}</td><td data-label="Status"><Badge value={row.phase} /></td><td data-label="Recipients">{number.format(count(row))}</td>
          <td data-label="Replied">{row.counts.replied || 0}</td><td data-label="Suppressed">{row.counts.suppressed || 0}</td>
        </tr>)}</tbody></table>
        {!visible.length && <div className="empty">{!data ? "Waiting for campaign data…" : jobs.length ?
          "No matching batches. Change the search or status." : "No batches yet. Submit a preview through the API or use the demo account."}</div>}
      </div>
      {selectedRow && <section className="panel detail">
        <div className="heading"><div><h2>{selectedRow.preset}</h2><small>Batch {selectedRow.job_id}</small></div>
          <button onClick={() => select("")}>Close</button></div>
        {details?.job_id === selected ? details.plan.recipients.map(row =>
          <article key={row.contact}>
            <div><strong>{row.owner}</strong><small>{row.contact} · {row.record}</small></div>
            <div>{row.subject && <strong>{row.subject}</strong>}<p>{row.message}</p></div>
            <Badge value={details.statuses[row.contact]} />
          </article>) : <p>Loading recipients…</p>}
      </section>}
    </>}
  </Shell>;
}
