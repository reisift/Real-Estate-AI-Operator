import { useEffect, useState } from "react";
import { Shell } from "./Shell";

type Stage = {
  name: string;
  status: string;
  detail: string;
  records: number;
  uploaded: number;
  seconds: number;
};

type Cost = {
  listType: string;
  provider: string;
  amountUsd: number;
};

type Run = {
  id: string;
  started: string;
  finished: string | null;
  committed: boolean;
  blocked: boolean;
  stages: Stage[];
  costs?: Cost[];
  costUsd?: number;
};

type ListRow = {
  listType: string;
  pulls: number;
  records: number;
  added: number;
  costUsd: number;
  captchaUsd: number;
  proxyUsd: number;
};

type Payload = {
  runs: Run[];
  totals: {
    runs: number;
    found: number;
    added: number;
    costUsd?: number;
    perPullUsd?: number;
    captchaUsd?: number;
    proxyUsd?: number;
  };
  byList?: ListRow[];
};

const LABELS: Record<string, string> = {
  notices: "Foreclosure and probate notices",
  tax_sale: "Tax sale",
  tax_delinquent: "Tax delinquent",
  public_notices: "Public notices",
  capture: "Condemnation agendas",
  liens: "Liens",
  appointments: "Appointments",
  tax_sale_report: "Tax sale report",
  code_violations: "Code violations",
  county: "Knox County",
  okaloosa_probate: "Okaloosa probate",
  deeds: "Deeds",
  sold_reentry: "Sold, back on market",
  sold_audit: "Sold audit",
  estate_ready: "Estate ready",
  sold: "Sold",
};

function label(name: string) {
  return LABELS[name] ?? name;
}

function startedParts(value: string | null) {
  if (!value) return { date: "", time: "" };
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return { date: value, time: "" };
  return {
    date: parsed.toLocaleDateString(undefined, { month: "short", day: "numeric" }),
    time: parsed.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }),
  };
}

type PullRow = {
  key: string;
  date: string;
  time: string;
  list: string;
  status: string;
  pulled: number;
  added: number;
  cost: number;
  detail: string;
};

function pullRows(runs: Run[]): PullRow[] {
  const rows: PullRow[] = [];
  runs.forEach((run) => {
    const { date, time } = startedParts(run.started);
    const stages = run.stages.length
      ? run.stages
      : [{ name: "unlisted", status: run.blocked ? "blocked" : "ok", detail: "", records: 0, uploaded: 0, seconds: 0 }];
    stages.forEach((stage, index) => {
      rows.push({
        key: `${run.id}-${stage.name}-${index}`,
        date,
        time,
        list: label(stage.name),
        status: stage.status,
        pulled: stage.records,
        added: stage.uploaded,
        cost: stageCost(run, stage.name),
        detail: stage.detail,
      });
    });
  });
  return rows;
}

function dollars(value: number | undefined) {
  const amount = Number(value) || 0;
  return amount.toLocaleString(undefined, {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 2,
    maximumFractionDigits: 4,
  });
}

function stageCost(run: Run, listType: string) {
  return (run.costs ?? [])
    .filter((line) => line.listType === listType)
    .reduce((sum, line) => sum + line.amountUsd, 0);
}

type InboxFolder = { county: string; list: string };

function Inbox() {
  const [root, setRoot] = useState("");
  const [folders, setFolders] = useState<InboxFolder[]>([]);
  const [lists, setLists] = useState<string[]>([]);
  const [county, setCounty] = useState("");
  const [list, setList] = useState("");
  const [connected, setConnected] = useState(false);
  const [note, setNote] = useState("");

  const load = () => {
    fetch("/api/inbox")
      .then((res) => (res.ok ? res.json() : null))
      .then((body: { root?: string; folders?: InboxFolder[]; lists?: string[]; connected?: boolean } | null) => {
        if (!body) return;
        setRoot(body.root ?? "");
        setFolders(body.folders ?? []);
        setLists(body.lists ?? []);
        setConnected(Boolean(body.connected));
        setList((current) => current || body.lists?.[0] || "");
      })
      .catch(() => setNote("The inbox did not answer."));
  };

  useEffect(() => {
    load();
  }, []);

  const save = (next: InboxFolder[]) => {
    setNote("");
    fetch("/api/inbox", {
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ root, folders: next }),
    })
      .then(async (res) => {
        const body = (await res.json()) as { error?: string; folders?: InboxFolder[]; root?: string };
        if (!res.ok) throw new Error(body.error || "The folders were not saved.");
        setRoot(body.root ?? "");
        setFolders(body.folders ?? []);
        setNote("Saved. A county pull does not use this.");
      })
      .catch((err: unknown) => setNote(err instanceof Error ? err.message : "The folders were not saved."));
  };

  const create = () => {
    setNote("");
    fetch("/api/inbox/folders", { method: "POST" })
      .then(async (res) => {
        const body = (await res.json()) as { error?: string; folders?: { path: string; status: string }[] };
        if (!res.ok) throw new Error(body.error || "Dropbox did not create the folders.");
        const lines = (body.folders ?? []).map((row) => `${row.path} ${row.status}`);
        setNote(lines.join(", ") || "No folders.");
      })
      .catch((err: unknown) => setNote(err instanceof Error ? err.message : "Dropbox did not create the folders."));
  };

  return (
    <section className="run webhook">
      <div className="run-head">
        <strong>Dropbox photos</strong>
        <span>{connected ? "Connected" : "Optional"}</span>
      </div>
      <p className="detail">
        Optional. A scraper does not need Dropbox. It reads the county and writes the rows into the DataSift account.
        Use this only when someone is dropping courthouse photos or PDFs in. Folders are county/list, and nothing
        checks them until an agent is told the files are in.
      </p>
      <form
        className="webhook-form"
        onSubmit={(event) => {
          event.preventDefault();
          const next = county.trim();
          if (!next || !list) return;
          const already = folders.some(
            (row) => row.county.toLowerCase() === next.toLowerCase() && row.list.toLowerCase() === list.toLowerCase(),
          );
          save(already ? folders : [...folders, { county: next, list }]);
          setCounty("");
        }}
      >
        <label htmlFor="inbox-root">
          Root folder
          <input id="inbox-root" value={root} placeholder="SiftFTM" onChange={(event) => setRoot(event.target.value)} />
        </label>
        <label htmlFor="inbox-county">
          County
          <input id="inbox-county" value={county} placeholder="Knox" onChange={(event) => setCounty(event.target.value)} />
        </label>
        <label htmlFor="inbox-list">
          List
          <select id="inbox-list" value={list} onChange={(event) => setList(event.target.value)}>
            {lists.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <button type="submit">Add</button>
      </form>
      {folders.length ? (
        <ul className="inbox-list">
          {folders.map((row) => (
            <li key={`${row.county}/${row.list}`}>
              <span>
                {row.county}/{row.list}
              </span>
              <button type="button" onClick={() => save(folders.filter((item) => item !== row))}>
                Remove
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      <div className="webhook-form">
        <button type="button" onClick={() => save(folders)}>
          Save root
        </button>
        <button type="button" onClick={create}>
          Create folders
        </button>
      </div>
      {note ? <p className="detail">{note}</p> : null}
    </section>
  );
}

function AgentKey() {
  const [set, setSet] = useState(false);
  const [hint, setHint] = useState("");
  const [key, setKey] = useState("");
  const [note, setNote] = useState("");

  useEffect(() => {
    fetch("/api/agent-key")
      .then((res) => (res.ok ? res.json() : null))
      .then((body: { set?: boolean; hint?: string } | null) => {
        if (!body) return;
        setSet(Boolean(body.set));
        setHint(body.hint ?? "");
      })
      .catch(() => setNote("The agent key did not answer."));
  }, []);

  const create = () => {
    setNote("");
    setKey("");
    fetch("/api/agent-key", { method: "POST" })
      .then(async (res) => {
        const body = (await res.json()) as { key?: string; hint?: string; error?: string };
        if (!res.ok || !body.key) throw new Error(body.error || "The key was not created.");
        setKey(body.key);
        setHint(body.hint ?? "");
        setSet(true);
        setNote("Copy it into the skill folder's .env. This page will not show it again.");
      })
      .catch((err: unknown) => setNote(err instanceof Error ? err.message : "The key was not created."));
  };

  return (
    <section className="run webhook">
      <div className="run-head">
        <strong>Agent key</strong>
        <span>{set ? `Set · ${hint}` : "Not set"}</span>
      </div>
      <p className="detail">
        Optional. Copy the <code>skill</code> folder onto any agent, including desktop Claude.{" "}
        <code>SIFTFTM_URL</code> is this app on Fly, <code>https://&lt;your-app&gt;.fly.dev</code>. That host changes
        with the Fly name. <code>localhost</code> is only while this app is running on this computer. It is not the
        Supabase URL. The steps are in <code>skill/SKILL.md</code>. A county scraper does not use it.
      </p>
      {key ? <p className="key-reveal">{key}</p> : null}
      <div className="webhook-form">
        <button type="button" onClick={create}>
          {set ? "Replace key" : "Create key"}
        </button>
      </div>
      {note ? <p className="detail">{note}</p> : null}
    </section>
  );
}

function Webhook() {
  const [url, setUrl] = useState("");
  const [saved, setSaved] = useState("");

  useEffect(() => {
    fetch("/api/webhook")
      .then((res) => (res.ok ? res.json() : { url: "" }))
      .then((body: { url?: string }) => setUrl(body.url ?? ""))
      .catch(() => setUrl(""));
  }, []);

  const save = () => {
    setSaved("");
    fetch("/api/webhook", {
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ url }),
    })
      .then(async (res) => {
        const body = (await res.json()) as { url?: string; error?: string };
        if (!res.ok) throw new Error(body.error || "The webhook was not saved.");
        setUrl(body.url ?? "");
        setSaved(body.url ? "Saved. A finished DataSift upload is posted there." : "Cleared. Runs stay on this page.");
      })
      .catch((err: unknown) => {
        setSaved(err instanceof Error ? err.message : "The webhook was not saved.");
      });
  };

  return (
    <section className="run webhook">
      <div className="run-head">
        <strong>When an upload finishes</strong>
      </div>
      <p className="detail">
        Optional. Leave this blank and a finished upload only shows on the runs page. A URL gets a POST
        when an upload finishes. The agent key is how an agent calls this app.
      </p>
      <form
        className="webhook-form"
        onSubmit={(event) => {
          event.preventDefault();
          save();
        }}
      >
        <label htmlFor="webhook">
          Webhook
          <input
            id="webhook"
            value={url}
            placeholder="https://..."
            onChange={(event) => setUrl(event.target.value)}
          />
        </label>
        <button type="submit">Save</button>
      </form>
      {saved ? <p className="detail">{saved}</p> : null}
    </section>
  );
}

type StatusOption = { name: string; group: string };
type PresetOption = { uuid: string; title: string; userName: string; role: string };
type UserOption = { uuid: string; name: string; role: string; active: boolean | null; source: "key" | "preset" };
type TagOption = { uuid: string; title: string };
type AccountOptions = {
  connected: boolean;
  reason: string;
  statuses: StatusOption[];
  presets: PresetOption[];
  users: UserOption[];
  tags: TagOption[];
  phoneTags: TagOption[];
};
type DoOption = { id: string; label: string; pick: "" | "status" | "tag" | "phone" | "preset" };
type WhenOption = { id: string; label: string; dos: DoOption[] };
type Rule = { id: string; when: string; do: string; value: string };
type RulesPayload = { rules?: Rule[]; whens?: WhenOption[]; error?: string };

function userLabel(user: UserOption): string {
  const role = user.role ? ` · ${user.role}` : "";
  if (user.source === "key") {
    const state = user.active === false ? "inactive" : user.active ? "active" : "key";
    return `${user.name}${role} · ${state}`;
  }
  return `${user.name} · named on a preset`;
}

function TaskPresets({ options, value, change }: {
  options: {id: string; label: string}[];
  value: string;
  change: (value: string) => void;
}) {
  const [page, setPage] = useState(() => Math.max(0, Math.floor(options.findIndex(o => o.id === value) / 25)));
  const start = Math.min(page, Math.floor((options.length - 1) / 25)) * 25;
  const rows = options.slice(start, start + 25);
  return <>
    <select aria-label="Task preset" value={value} onChange={event => change(event.target.value)}>
      <option value="">Choose</option>
      {value && !rows.some(o => o.id === value) &&
        <option value={value}>{options.find(o => o.id === value)?.label || "Unavailable preset"} (selected)</option>}
      {rows.map(row => <option key={row.id} value={row.id}>{row.label}</option>)}
    </select>
    {options.length > 25 && <div style={{display:"flex", flexWrap:"wrap", gap:8, alignItems:"center"}}>
      <button type="button" disabled={!start} onClick={() => setPage(start / 25 - 1)}>Previous presets</button>
      <span>{start+1}–{start+rows.length} of {options.length}</span>
      <button type="button" disabled={start+25 >= options.length} onClick={() => setPage(start / 25 + 1)}>Next presets</button>
    </div>}
  </>;
}

function AccountPairs() {
  const [account, setAccount] = useState<AccountOptions | null>(null);
  const [whens, setWhens] = useState<WhenOption[]>([]);
  const [rules, setRules] = useState<Rule[]>([]);
  const [note, setNote] = useState("");

  const loadAccount = () => {
    setNote("");
    fetch("/api/account")
      .then(async (res) => {
        const body = (await res.json()) as AccountOptions & { reason?: string };
        if (!res.ok) throw new Error(body.reason || "DataSift did not answer.");
        setAccount(body);
      })
      .catch((err: unknown) => setNote(err instanceof Error ? err.message : "DataSift did not answer."));
  };

  useEffect(() => {
    fetch("/api/rules")
      .then((res) => (res.ok ? res.json() : null))
      .then((body: RulesPayload | null) => {
        if (!body) return;
        setWhens(body.whens ?? []);
        setRules(body.rules ?? []);
      })
      .catch(() => setNote("The saved rules did not load."));
    loadAccount();
  }, []);

  const save = () => {
    setNote("");
    fetch("/api/rules", {
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ rules }),
    })
      .then(async (res) => {
        const body = (await res.json()) as RulesPayload;
        if (!res.ok) throw new Error(body.error || "The rules were not saved.");
        setWhens(body.whens ?? []);
        setRules(body.rules ?? []);
        setNote("Saved. Off does nothing. An upload still does not run these.");
      })
      .catch((err: unknown) => setNote(err instanceof Error ? err.message : "The rules were not saved."));
  };

  const patch = (id: string, next: Partial<Rule>) => {
    setRules((current) => current.map((row) => (row.id === id ? { ...row, ...next } : row)));
  };

  const choices = (pick: DoOption["pick"]) => {
    if (pick === "status") return (account?.statuses ?? []).map((row) => ({ id: row.name, label: row.name }));
    if (pick === "tag") return (account?.tags ?? []).map((row) => ({ id: row.title, label: row.title }));
    if (pick === "phone") return (account?.phoneTags ?? []).map((row) => ({ id: row.title, label: row.title }));
    if (pick === "preset") {
      return (account?.presets ?? []).map((row) => ({
        id: row.uuid,
        label: row.userName ? `${row.title} · ${row.userName}` : row.role ? `${row.title} · ${row.role}` : row.title,
      }));
    }
    return [];
  };

  return (
    <section className="run webhook">
      <div className="run-head">
        <strong>Already in the account</strong>
        <span>{account?.connected ? "DataSift connected" : "Not connected"}</span>
      </div>
      <p className="detail">
        A hit still gets the list, the tags, and the note. Each row is what happens after that. Off does nothing. Add a
        row for another status, or for the same case with a second action. Swap and merge stay on the property screen.
        This upload cannot call them. Leave keeps the owner. Flag names the row. Stop skips it.
      </p>
      {account && !account.connected ? <p className="detail">{account.reason}</p> : null}
      <table className="rule-table">
        <thead>
          <tr>
            <th>When</th>
            <th>Do</th>
            <th>Using</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {rules.map((rule) => {
            const when = whens.find((row) => row.id === rule.when);
            const action = when?.dos.find((row) => row.id === rule.do);
            const options = choices(action?.pick ?? "");
            return (
              <tr key={rule.id}>
                <td>
                  <select
                    value={rule.when}
                    onChange={(event) => {
                      const next = whens.find((row) => row.id === event.target.value);
                      patch(rule.id, { when: event.target.value, do: next?.dos[0]?.id ?? "off", value: "" });
                    }}
                  >
                    {whens.map((row) => (
                      <option key={row.id} value={row.id}>
                        {row.label}
                      </option>
                    ))}
                  </select>
                </td>
                <td>
                  <select
                    value={rule.do}
                    onChange={(event) => patch(rule.id, { do: event.target.value, value: "" })}
                  >
                    {(when?.dos ?? []).map((row) => (
                      <option key={row.id} value={row.id}>
                        {row.label}
                      </option>
                    ))}
                  </select>
                </td>
                <td>
                  {options.length && action?.pick === "preset" ? (
                    <TaskPresets options={options} value={rule.value} change={value => patch(rule.id, {value})} />
                  ) : options.length ? (
                    <select value={rule.value} onChange={(event) => patch(rule.id, { value: event.target.value })}>
                      <option value="">Choose</option>
                      {options.map((row) => (
                        <option key={row.id} value={row.id}>
                          {row.label}
                        </option>
                      ))}
                    </select>
                  ) : null}
                </td>
                <td>
                  <button type="button" onClick={() => setRules((current) => current.filter((row) => row.id !== rule.id))}>
                    Remove
                  </button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {account?.users.length ? (
        <p className="detail users-line">People this key can see: {account.users.map((user) => userLabel(user)).join("; ")}</p>
      ) : null}
      <div className="webhook-form">
        <button
          type="button"
          onClick={() =>
            setRules((current) => [...current, { id: crypto.randomUUID(), when: "status_keep", do: "off", value: "" }])
          }
        >
          Add rule
        </button>
        <button type="button" onClick={loadAccount}>
          Reload DataSift
        </button>
        <button type="button" onClick={save}>
          Save rules
        </button>
      </div>
      {note ? <p className="detail">{note}</p> : null}
    </section>
  );
}

function Settings() {
  return (
    <div className="settings-stack">
      <AccountPairs />
      <AgentKey />
      <Webhook />
      <Inbox />
    </div>
  );
}

function Runs() {
  const [payload, setPayload] = useState<Payload | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let stop = false;
    const load = () => {
      fetch("/api/runs")
        .then((res) => {
          if (!res.ok) throw new Error("The run log did not answer.");
          return res.json() as Promise<Payload>;
        })
        .then((body) => {
          if (!stop) {
            setPayload(body);
            setError("");
          }
        })
        .catch((err: unknown) => {
          if (!stop) setError(err instanceof Error ? err.message : "The run log did not answer.");
        });
    };
    load();
    const timer = window.setInterval(load, 15000);
    return () => {
      stop = true;
      window.clearInterval(timer);
    };
  }, []);

  const totals = payload?.totals ?? { runs: 0, found: 0, added: 0 };
  const byList = payload?.byList ?? [];
  const rows = payload ? pullRows(payload.runs) : [];

  return (
    <>
      <div className="stat-row">
        <span>
          <strong>{totals.runs}</strong> runs
        </span>
        <span>
          <strong>{totals.found}</strong> pulled
        </span>
        <span>
          <strong>{totals.added}</strong> added
        </span>
        <span>
          <strong>{dollars(totals.costUsd)}</strong> to date
        </span>
        <span>
          <strong>{dollars(totals.perPullUsd)}</strong> per pull
        </span>
      </div>
      {byList.length ? (
        <section className="run costs">
          <div className="run-head">
            <strong>Cost by list</strong>
            <div className="run-meta">
              <span>2Captcha {dollars(totals.captchaUsd)}</span>
              <span>Apify {dollars(totals.proxyUsd)}</span>
            </div>
          </div>
          <table>
            <thead>
              <tr>
                <th>List</th>
                <th>Pulls</th>
                <th>Records</th>
                <th>2Captcha</th>
                <th>Apify</th>
                <th>Cost</th>
              </tr>
            </thead>
            <tbody>
              {byList.map((row) => (
                <tr key={row.listType}>
                  <td>{label(row.listType)}</td>
                  <td>{row.pulls}</td>
                  <td>{row.records}</td>
                  <td>{dollars(row.captchaUsd)}</td>
                  <td>{dollars(row.proxyUsd)}</td>
                  <td>{dollars(row.costUsd)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ) : null}
      {error ? <p className="error">{error}</p> : null}
      {!payload ? <p className="empty">Loading runs.</p> : null}
      {payload && payload.runs.length === 0 ? (
        <p className="empty">No pulls yet. A finished run from the county machine shows up here.</p>
      ) : null}
      {rows.length ? (
        <section className="run">
          <table>
            <thead>
              <tr>
                <th>Date</th>
                <th>Time</th>
                <th>List</th>
                <th>Status</th>
                <th>Pulled</th>
                <th>Added</th>
                <th>Cost</th>
                <th>What happened</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.key}>
                  <td>{row.date}</td>
                  <td>{row.time}</td>
                  <td>{row.list}</td>
                  <td>
                    <span className={`status ${row.status}`}>{row.status}</span>
                  </td>
                  <td>{row.pulled}</td>
                  <td>{row.added}</td>
                  <td>{dollars(row.cost)}</td>
                  <td className="detail">{row.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ) : null}
    </>
  );
}

export default function App() {
  const settings = window.location.pathname === "/settings";
  return (
    <Shell title={settings ? "Settings" : "Runs"} primary="Runs" settings={settings}>
      {settings ? <Settings /> : <Runs />}
    </Shell>
  );
}
