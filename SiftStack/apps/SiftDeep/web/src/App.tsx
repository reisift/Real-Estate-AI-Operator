import { useEffect, useState, type FormEvent } from "react";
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

  async function load() {
    const [jobsRes, keyRes] = await Promise.all([fetch("/api/jobs"), fetch("/api/agent-key")]);
    const jobsBody = await jobsRes.json();
    const keyBody = await keyRes.json();
    setJobs(jobsBody.jobs || []);
    setKey((current) => ({ set: Boolean(keyBody.set), hint: keyBody.hint || "", fresh: current.fresh }));
  }

  useEffect(() => {
    load().catch((err: Error) => setError(err.message));
    const timer = window.setInterval(() => {
      load().catch(() => undefined);
    }, 4000);
    return () => window.clearInterval(timer);
  }, []);

  async function add(event: FormEvent) {
    event.preventDefault();
    setError("");
    const rows = addresses.split("\n").map((row) => row.trim()).filter(Boolean);
    const res = await fetch("/api/jobs", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ addresses: rows }),
    });
    const body = await res.json();
    if (!res.ok) {
      setError(body.error || "Could not add those addresses.");
      return;
    }
    setAddresses("");
    await load();
  }

  async function createKey() {
    setError("");
    const res = await fetch("/api/agent-key", { method: "POST" });
    const body = await res.json();
    if (!res.ok) {
      setError(body.error || "Could not create a key.");
      return;
    }
    setKey({ set: true, hint: body.hint, fresh: body.key });
  }

  const waiting = jobs.filter((job) => job.status === "waiting").length;
  const running = jobs.filter((job) => job.status === "running").length;
  const settings = window.location.pathname === "/settings";

  if (settings) {
    return (
      <Shell title="Settings" active="settings">
        <div className="settings-stack">
          <section className="card">
            <div className="card-head">
              <h2>Agent key</h2>
              <span>{key.set ? `Ends in ${key.hint}` : "Not set"}</span>
            </div>
            <p className="detail">
              An agent sends one address, or a list, to <code>POST /api/agent/jobs</code> with{" "}
              <code>Authorization: Bearer</code>. The worker uses the same key. The page is{" "}
              <code>https://&lt;your-app&gt;.fly.dev</code>. <code>localhost:5175</code> is only while this
              computer is running the app. That is not the Supabase URL.
            </p>
            {key.fresh ? <p className="key-reveal">{key.fresh}</p> : null}
            <div className="webhook-form">
              <button type="button" onClick={createKey}>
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
    <Shell title="Queue" active="queue">
      <p className="intro">
        One address at a time. The worker reads the county file, obituaries, the person, then relatives. The
        breakdown goes on that DataSift record's message board.
      </p>
      <div className="stat-row">
        <span>
          <strong>{waiting}</strong> waiting
        </span>
        <span>
          <strong>{running}</strong> running
        </span>
        <span>
          <strong>{jobs.length}</strong> total
        </span>
      </div>

      <form className="card costs" onSubmit={add}>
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
            {jobs.length === 0 ? (
              <tr>
                <td colSpan={4}>Nothing in the queue.</td>
              </tr>
            ) : (
              jobs.map((job) => (
                <tr key={job.id}>
                  <td>
                    {job.address}
                    {job.detail ? <div className="note">{job.detail}</div> : null}
                  </td>
                  <td>
                    <span className={`status status-${job.status}`}>{job.status}</span>
                  </td>
                  <td>{job.stage}</td>
                  <td>{job.record || "—"}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </Shell>
  );
}
