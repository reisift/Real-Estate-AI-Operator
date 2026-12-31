import { useEffect, useState, type FormEvent } from "react";
import { RecordFilters } from "./RecordFilters";
import { Shell } from "./Shell";

type Job = {
  id: string;
  address: string;
  status: "waiting" | "running" | "done" | "failed";
  stage: string;
  detail: string;
  note: string;
  record: string;
  created: string;
};

type KeyState = { set: boolean; hint: string; fresh: string };

export default function App() {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [addresses, setAddresses] = useState("");
  const [error, setError] = useState("");
  const [key, setKey] = useState<KeyState>({ set: false, hint: "", fresh: "" });

  const [active, setActive] = useState(false);
  const [warning, setWarning] = useState("");
  const visible = active ? jobs.filter(j => ["running", "waiting"].includes(j.status)) : jobs;

  async function load() {
    const [jobsRes, keyRes] = await Promise.all([fetch("/api/jobs"), fetch("/api/agent-key")]);
    if (!jobsRes.ok || !keyRes.ok) throw new Error("Queue unavailable. Displayed results may be stale.");
    const jobsBody = await jobsRes.json();
    const keyBody = await keyRes.json();
    setWarning("");
    setJobs(jobsBody.jobs || []);
    setKey((current) => ({ set: Boolean(keyBody.set), hint: keyBody.hint || "", fresh: current.hint === keyBody.hint ? current.fresh : "" }));
  }

  useEffect(() => {
    load().catch(() => setWarning("Queue unavailable. Check your login and storage."));
    const timer = window.setInterval(() => {
      load().catch(() => setWarning("Queue unavailable. Displayed results may be stale."));
    }, 4000);
    return () => window.clearInterval(timer);
  }, []);

  async function add(event: FormEvent) {
    event.preventDefault();
    setError("");
    const rows = addresses.split("\n").map((row) => row.trim()).filter(Boolean);
    const res = await fetch("/api/jobs", {
      method: "POST",
      headers: { "x-siftdeep-dashboard": "1", "content-type": "application/json" },
      body: JSON.stringify({ addresses: rows }),
    });
    const body = await res.json();
    if (!res.ok) {
      setError(typeof body.detail === "string" ? body.detail : "Could not add those addresses.");
      return;
    }
    setAddresses("");
    await load();
  }

  async function createKey() {
    setError("");
    if (key.set && !window.confirm("Disconnect clients using the old key?")) return;
    const res = await fetch("/api/agent-key", { method: "POST", headers: { "x-siftdeep-dashboard": "1" } });
    const body = await res.json();
    if (!res.ok) {
      setError(typeof body.detail === "string" ? body.detail : "Could not create a key.");
      return;
    }
    setKey({ set: true, hint: body.hint, fresh: body.key });
  }

  const waiting = jobs.filter((job) => job.status === "waiting").length;
  const running = jobs.filter((job) => job.status === "running").length;
  const settings = window.location.pathname === "/settings";

  if (settings) {
    return (
      <Shell title="Settings" primary="Queue" settings={true}>
        <div className="settings-stack">{warning && <p role="alert">{warning}</p>}
          <section className="card">
            <div className="card-head">
              <h2>Agent key</h2>
              <span>{key.set ? `Ends in ${key.hint}` : "Not set"}</span>
            </div>
            <p className="detail">
              An agent sends one address, or a list, to <code>POST /api/agent/jobs</code> with{" "}
              <code>Authorization: Bearer</code>. The worker uses a separate key. Use the backend address
              (this page is at <code>{window.location.origin}</code>). Keep the key private.
            </p>
            {key.fresh ? <p className="key-reveal">{key.fresh}</p> : null}
            <div className="webhook-form">
              <button type="button" onClick={() => createKey().catch(() => setError("Check the key status before trying again."))}>
                {key.set ? "Replace key" : "Create key"}
              </button>
            </div>
            {error ? <p className="detail error">{error}</p> : null}
          </section>
        </div>
      </Shell>
    );
  }

  return (
    <Shell title="Queue" primary="Queue" settings={false}>
      <p className="intro">
        One address at a time. The queue refreshes every four seconds. Research providers are pending.
        Operator can retrieve results by job ID.
      </p>
      <div className="stat-row">
        <span>
          <strong>{waiting}</strong> waiting
        </span>
        <span>
          <strong>{running}</strong> running
        </span>
        <span>
          <strong>{jobs.filter(j => j.status === "failed").length}</strong> failed
        </span>
        <span>
          <strong>{jobs.length}</strong> total
        </span>
      </div>

      <RecordFilters />
      <form className="card costs" onSubmit={event => add(event).catch(() => setError("Refresh and check the queue before retrying."))}>
        <div className="card-head">
          <h2>Add addresses</h2>
        </div>
        <div className="stack-form">
          <p>One address per line. They wait in order. The worker takes the oldest.</p>
          <textarea
            className="text-box"
            value={addresses}
            onChange={(event) => setAddresses(event.target.value)}
            placeholder="123 Main St, Knoxville, TN"
          />
          <div className="row">
            <button className="btn btn-primary" type="submit">
              Add to queue
            </button>
            {error ? <span className="status-failed">{error}</span> : null}
          </div>
        </div>
      </form>

      {warning && <p role="alert" className="status-failed">{warning}</p>}
      <label><input type="checkbox" checked={active} onChange={e => setActive(e.target.checked)} /> Active jobs only</label>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Address</th>
              <th>Status</th>
              <th>Stage</th>
              <th>Record</th>
            </tr>
          </thead>
          <tbody>
            {visible.length === 0 ? (
              <tr>
                <td colSpan={4}>No matching jobs.</td>
              </tr>
            ) : (
              visible.map((job) => (
                <tr key={job.id}>
                  <td>
                    {job.address}
                    <div className="note">{job.id} · {new Date(job.created).toLocaleString()}</div>
                    {job.note && <details><summary>Findings</summary><p style={{whiteSpace: "pre-wrap"}}>{job.note}</p></details>}
                    {job.detail ? <div className="note">{job.detail}</div> : null}
                  </td>
                  <td>
                    <span className={`status status-${job.status}`}>{job.status}</span>
                  </td>
                  <td>{job.stage}</td>
                  <td>{job.record || "Unlinked"}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </Shell>
  );
}
