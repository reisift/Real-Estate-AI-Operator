// SiftOS dashboard. Read-only: it shows what the team is doing and never starts work.
const KEY = new URLSearchParams(location.search).get("key") || "";
const REFRESH_MS = 15000;
let data = null;
let inboxTab = "needs";

const ICONS = {
  home: '<path d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z"/>',
  inbox: '<path d="M3 13h5l2 3h4l2-3h5"/><path d="M5 5h14l2 8v6a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1v-6z"/>',
  skills: '<path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.6 2.6-2.4-.6-.6-2.4z"/>',
  brain: '<path d="M9 4a3 3 0 0 0-3 3 3 3 0 0 0-2 5 3 3 0 0 0 2 5 3 3 0 0 0 6 1V5a2 2 0 0 0-3-1z"/><path d="M15 4a3 3 0 0 1 3 3 3 3 0 0 1 2 5 3 3 0 0 1-2 5 3 3 0 0 1-6 1"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  cost: '<path d="M12 3v18"/><path d="M16.5 7.5c-.8-1.2-2.4-2-4.5-2-2.6 0-4.5 1.3-4.5 3.2 0 4.4 9 2.4 9 6.6 0 1.9-1.9 3.2-4.5 3.2-2.1 0-3.9-.9-4.7-2.2"/>',
  plug: '<path d="M9 3v5M15 3v5"/><path d="M6 8h12v3a6 6 0 0 1-12 0z"/><path d="M12 17v4"/>',
  learn: '<path d="M2 8l10-5 10 5-10 5z"/><path d="M6 10v5c0 1.7 2.7 3 6 3s6-1.3 6-3v-5"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>',
  collapse: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>',
};

function icon(name) {
  return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${ICONS[name] || ""}</svg>`;
}

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

function money(value) {
  return `$${Number(value || 0).toFixed(value >= 1 ? 2 : 4)}`;
}

function tokens(chars) {
  return `~${Math.round((chars || 0) / 4).toLocaleString()} tokens`;
}

function ago(iso) {
  const when = Date.parse(iso);
  if (!when) return "";
  const minutes = Math.max(0, Math.round((Date.now() - when) / 60000));
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.round(minutes / 60);
  return hours < 48 ? `${hours}h ago` : `${Math.round(hours / 24)}d ago`;
}

function agentLabel(name) {
  return (data?.agents.find((a) => a.name === name) || {}).label || name;
}

function needLine(n) {
  const [pill, label] = {
    input: ["pill-warn", `Needs ${n.awaiting}`],
    which: ["pill-blue", "Which job?"],
    failed: ["pill-danger", "Failed"],
  }[n.kind];
  const detail = n.kind === "failed" ? n.error : n.reply;
  return `<span class="pill ${pill}">${esc(label)}</span>${detail ? `<div class="muted">${esc(detail)}</div>` : ""}`;
}

function busy(name) {
  return (data?.work || []).some((w) => w.agent === name);
}

// ── Pages ─────────────────────────────────────────────────────────────

const PAGES = {
  home: {
    title: "Home",
    subtitle: () => "Your AI team at a glance.",
    render: () => {
      const live = new Set(data.agents.flatMap((a) => a.skills.filter((s) => s.live).map((s) => s.name)));
      const api = data.budget.api || {};
      const stats = [
        [data.needs_you.length, "Need you"],
        [data.agents.length, "AI employees"],
        [live.size, "Live skills"],
        [data.work.length, "In flight"],
        [data.queue.length, "Queued for the API"],
        [api.remaining_hour ?? "—", "DataSift calls left this hour"],
        [money(data.costs.total_usd), `Model cost, last ${data.costs.days} days`],
      ];
      return `<div class="stack">
        <div class="grid">${stats.map(([v, l]) => `<div class="card"><div class="stat-value">${esc(v)}</div><div class="stat-label">${esc(l)}</div></div>`).join("")}</div>
        <div class="card">
          <h2>${esc(data.os.platform_agent)}</h2>
          <p>The platform agent will be the first one you talk to here. It will answer you, route work to the right employee, and help you build your own agents. Until it ships, talk to the team in ${esc(data.os.chat === "slack" ? "Slack" : "Discord")}.</p>
        </div>
        <div><p class="section-title">The team</p>
          <div class="grid grid-wide">${data.agents.map(agentCard).join("")}</div>
        </div>
      </div>`;
    },
  },

  inbox: {
    title: "Inbox",
    subtitle: () => "What needs you, what is running, and what is waiting on the API.",
    render: () => {
      const tabs = [
        ["needs", "Needs you", data.needs_you.length],
        ["flight", "In flight", data.work.length],
        ["queued", "Queued", data.queue.length],
      ];
      let body = "";
      if (inboxTab === "needs") {
        const chat = data.os.chat === "slack" ? "Slack" : "Discord";
        body = data.needs_you.length
          ? `<p class="section-title">Answer in ${esc(chat)}, in the same thread. This page only reads.</p>` +
            table(["Employee", "You asked", "They need", "When"], data.needs_you.map((n) => [
              esc(agentLabel(n.agent)), esc(n.text || "—"), needLine(n), esc(ago(n.created_at)),
            ]))
          : `<div class="empty">Nothing is waiting on you. When an employee stops to ask for an input, asks which job you meant, or a task fails, it shows here for 3 days or until you reply.</div>`;
      } else if (inboxTab === "flight") {
        body = data.work.length
          ? table(["Employee", "Ask", "Status", "Started"], data.work.map((w) => [
              esc(agentLabel(w.agent)), esc(w.text || w.type), `<span class="pill pill-blue">${esc(w.status)}</span>`, esc(ago(w.created_at)),
            ]))
          : `<div class="empty">Nothing is running right now.</div>`;
      } else {
        body = data.queue.length
          ? table(["Employee", "Ask", "Needs", "Queued"], data.queue.map((q) => [
              esc(agentLabel(q.agent)), esc(q.ask), `~${esc(q.calls_needed)} ${esc(q.group)} calls`, esc(ago(q.queued_at)),
            ]))
          : `<div class="empty">Nothing is waiting on the DataSift hourly budget. When a big task would use it all, it waits here and runs as soon as the hour opens up.</div>`;
      }
      return `<div class="stack">
        <div class="tabs">${tabs.map(([id, label, n]) => `<button class="tab ${inboxTab === id ? "active" : ""}" data-tab="${id}">${label}${n ? ` (${n})` : ""}</button>`).join("")}</div>
        ${body}
      </div>`;
    },
  },

  skills: {
    title: "Skills",
    subtitle: () => "What each employee can run. A skill is a SKILL.md runbook plus a script.",
    render: () => {
      const bySkill = new Map();
      for (const a of data.agents) {
        for (const s of a.skills) {
          const entry = bySkill.get(s.name) || { ...s, owners: [] };
          entry.owners.push(a.label);
          bySkill.set(s.name, entry);
        }
      }
      const rows = [...bySkill.values()].map((s) => [
        `<strong>${esc(s.name)}</strong><div class="muted">${esc(s.description)}</div>`,
        esc(s.owners.length === data.agents.length ? "Everyone" : s.owners.join(", ")),
        s.live ? `<span class="pill pill-ok">Live</span>` : `<span class="pill pill-warn">Off until A/B tested</span>`,
        esc(s.reply_model || "—"),
        `${esc(s.loads)}<div class="pale">${esc(tokens(s.chars))}</div>`,
      ]);
      return `<div class="stack">
        <div class="notice">A runbook under 8,000 characters rides in the prompt. A longer one shows its description until the skill is first used in a conversation. The reply model is the cheapest model that matched Claude on the skill's A/B test.</div>
        ${table(["Skill", "Employees", "Status", "Reply model", "Loads"], rows)}
      </div>`;
    },
  },

  brain: {
    title: "Brain",
    subtitle: () => `${data.brain.pages} pages. Every employee reads the core; each one also carries its own lane.`,
    render: () => {
      const b = data.brain;
      const lanes = Object.entries(b.lanes);
      return `<div class="stack">
        <div class="grid">
          <div class="card"><div class="layer-step">Core</div><div class="stat-value">${b.core.length}</div><div class="stat-label">pages in every prompt · ${esc(tokens(b.core_chars))}</div></div>
          <div class="card"><div class="layer-step">Lanes</div><div class="stat-value">${lanes.reduce((n, [, p]) => n + p.length, 0)}</div><div class="stat-label">pages in one employee's prompt</div></div>
          <div class="card"><div class="layer-step">Shelf</div><div class="stat-value">${b.shelf}</div><div class="stat-label">pages opened only when a message needs them</div></div>
          <div class="card"><div class="layer-step">Health</div><div class="stat-value">${b.broken_links}</div><div class="stat-label">broken links</div></div>
        </div>
        <div><p class="section-title">Core</p>${table(["Page", "Size"], b.core.map((p) => [`<code>brain/${esc(p.path)}</code>`, esc(tokens(p.chars))]))}</div>
        <div><p class="section-title">Lanes</p>${table(["Employee", "Lane pages"], lanes.map(([name, pages]) => [
          esc(agentLabel(name)), pages.length ? pages.map((p) => `<code>${esc(p)}</code>`).join(" ") : `<span class="pale">Core only</span>`,
        ]))}</div>
      </div>`;
    },
  },

  schedules: {
    title: "Schedules",
    subtitle: () => "Work that runs on its own, set in each employee's agent.yaml.",
    render: () => {
      const rows = data.agents.flatMap((a) => a.schedules.map((s) => [
        esc(a.label), `<code>${esc(s.skill)}</code>`, `${esc(s.at)} <span class="pale">${esc(s.timezone)}</span>`,
        esc((s.days || []).length === 7 ? "Every day" : (s.days || []).join(", ")), esc(s.channel ? `#${s.channel}` : ""),
      ]));
      rows.push(["System", "DataSift queue update", "Top of every hour", "While anything is queued", "The channel that asked"]);
      return `<div class="stack">${table(["Employee", "Runs", "At", "Days", "Posts to"], rows)}</div>`;
    },
  },

  costs: {
    title: "Costs",
    subtitle: () => `Model spend, last ${data.costs.days} days. Skills run on their A/B-picked model.`,
    render: () => {
      const entries = Object.entries(data.costs.by_agent);
      const top = Math.max(0.0001, ...entries.map(([, v]) => v));
      return `<div class="stack">
        <div class="card"><div class="stat-value">${money(data.costs.total_usd)}</div><div class="stat-label">All employees</div></div>
        ${entries.length ? `<div class="card stack">${entries.map(([name, value]) => `
          <div><div class="row"><strong>${esc(agentLabel(name))}</strong><span>${money(value)}</span></div>
          <div class="bar"><span style="width:${Math.round((value / top) * 100)}%"></span></div></div>`).join("")}</div>`
          : `<div class="empty">No finished work in this window yet.</div>`}
      </div>`;
    },
  },

  connections: {
    title: "Connections",
    subtitle: () => "Which keys this machine has. Values are never shown.",
    render: () => {
      const c = data.connections;
      const rows = [
        ["Anthropic (agent chat)", c.anthropic],
        ["OpenRouter (skill reply models)", c.openrouter],
        ["DataSift API", c.datasift],
        ["Database (task bus)", c.database],
        ["Slack", c.slack],
        [`Discord bots (${(c.discord_bots || []).length})`, (c.discord_bots || []).length > 0],
      ];
      return `<div class="stack">${table(["Connection", "Status"], rows.map(([name, on]) => [
        esc(name), on ? `<span class="pill pill-ok">Connected</span>` : `<span class="pill">Not set</span>`,
      ]))}<p class="muted">Keys go in <code>.env</code> on your computer, or in Fly secrets in the cloud. See <code>guides/API_KEYS_AND_SECRETS.md</code>.</p></div>`;
    },
  },

  learn: {
    title: "How SiftOS is built",
    subtitle: () => "Four parts. Each one is a folder you already have.",
    render: () => {
      const layers = [
        ["1 · Triggers", "Something happens", "A message in Discord or Slack, a webhook. It is saved to the task bus first so nothing is lost.", "app/gateway.py → app/bus.py"],
        ["2 · Schedules", "A time comes", "Jobs that run on their own, like Roma's 8:54 AM KPI check and the hourly DataSift queue update.", "agents/<name>/agent.yaml → app/scheduler.py"],
        ["3 · Agents", "Someone does the work", "Each employee owns skills. The platform agent will sit above them and hand out work.", "agents/ + Skills/ → app/runner.py"],
        ["4 · Context hub", "Everyone knows the company", "The brain: core pages for everyone, a lane per employee, and a shelf opened on demand.", "brain/ → app/brain.py"],
      ];
      return `<div class="stack">
        <div class="grid grid-wide">${layers.map(([step, title, body, where]) => `
          <div class="card"><div class="layer-step">${esc(step)}</div><h2>${esc(title)}</h2><p>${esc(body)}</p><p><code>${esc(where)}</code></p></div>`).join("")}</div>
        <div class="card"><h2>This screen</h2>
          <p>SiftOS only reads. It never starts an employee, so a bug here can't spend money or change your DataSift account. It reads <code>/os/api/state</code> from <code>app/siftos.py</code>, which reads the same files and tables the team uses.</p>
          <p>Build your own page: follow <code>guides/HOW_TO_BUILD_SIFTOS.md</code>.</p>
        </div>
      </div>`;
    },
  },

  agent: {
    title: (name) => agentLabel(name),
    subtitle: (name) => (data.agents.find((a) => a.name === name) || {}).role || "",
    render: (name) => {
      const a = data.agents.find((x) => x.name === name);
      if (!a) return `<div class="empty">No employee named ${esc(name)}.</div>`;
      const work = data.work.filter((w) => w.agent === name);
      return `<div class="stack">
        <div class="card"><h2>Job</h2><p>${esc(a.job)}</p>
          <p>Channel <code>${esc(a.channel)}</code> · Chat model <code>${esc(a.model)}</code></p></div>
        <div><p class="section-title">Skills</p>${table(["Skill", "Status", "Loads"], a.skills.map((s) => [
          `<strong>${esc(s.name)}</strong><div class="muted">${esc(s.description)}</div>`,
          s.live ? `<span class="pill pill-ok">Live · ${esc(s.reply_model)}</span>` : `<span class="pill pill-warn">Off</span>`,
          esc(s.loads),
        ]))}</div>
        <div class="grid grid-wide">
          <div class="card"><h2>Lane pages</h2>${a.lane.length ? `<ul class="list">${a.lane.map((p) => `<li><code>${esc(p.path)}</code></li>`).join("")}</ul>` : `<p>Core brain only.</p>`}</div>
          <div class="card"><h2>Schedules</h2>${a.schedules.length ? `<ul class="list">${a.schedules.map((s) => `<li><code>${esc(s.skill)}</code> at ${esc(s.at)}</li>`).join("")}</ul>` : `<p>None. Works when asked.</p>`}</div>
          <div class="card"><h2>Right now</h2>${work.length ? `<ul class="list">${work.map((w) => `<li>${esc(w.text || w.type)} <span class="pale">${esc(w.status)}</span></li>`).join("")}</ul>` : `<p>Idle.</p>`}</div>
        </div>
      </div>`;
    },
  },

  search: {
    title: "Search",
    subtitle: (q) => `Results for "${q}"`,
    render: (q) => {
      const needle = q.toLowerCase();
      const hits = [];
      for (const a of data.agents) {
        if (`${a.label} ${a.role} ${a.job}`.toLowerCase().includes(needle)) hits.push([`<a href="#/agent/${esc(a.name)}">${esc(a.label)}</a>`, "Employee", esc(a.role)]);
        for (const s of a.skills) if (`${s.name} ${s.description}`.toLowerCase().includes(needle)) hits.push([`<a href="#/agent/${esc(a.name)}">${esc(s.name)}</a>`, "Skill", esc(a.label)]);
      }
      const pages = [...data.brain.core.map((p) => p.path), ...Object.values(data.brain.lanes).flat()];
      for (const p of new Set(pages)) if (p.toLowerCase().includes(needle)) hits.push([`<code>${esc(p)}</code>`, "Brain page", ""]);
      return hits.length ? table(["Result", "Kind", ""], hits) : `<div class="empty">Nothing matched.</div>`;
    },
  },
};

function table(head, rows) {
  if (!rows.length) return `<div class="empty">Nothing here yet.</div>`;
  return `<table><thead><tr>${head.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
}

function agentCard(a) {
  const live = a.skills.filter((s) => s.live).length;
  return `<a class="card" href="#/agent/${esc(a.name)}" style="text-decoration:none;color:inherit">
    <div class="row"><h2>${esc(a.label)}</h2>${busy(a.name) ? `<span class="pill pill-blue">Working</span>` : `<span class="pill">Idle</span>`}</div>
    <p>${esc(a.role)}</p>
    <p class="pale">${live} live skill${live === 1 ? "" : "s"} · ${esc(a.channel)}</p>
  </a>`;
}

// ── Shell ────────────────────────────────────────────────────────────

function route() {
  const [, view = "home", arg = ""] = location.hash.split("/");
  return { view: PAGES[view] ? view : "home", arg: decodeURIComponent(arg) };
}

function renderRoster() {
  const { view, arg } = route();
  document.getElementById("roster").innerHTML = data.agents.map((a) => `
    <a class="nav-item agent-row ${view === "agent" && arg === a.name ? "active" : ""}" href="#/agent/${esc(a.name)}" title="${esc(a.role)}">
      <span class="icon"><span class="letter">${esc(a.label[0])}</span></span>
      <span class="nav-text">${esc(a.label)}</span>
      <span class="status-dot ${busy(a.name) ? "is-working" : ""}" title="${busy(a.name) ? "Working" : "Idle"}"></span>
    </a>`).join("");
  const waiting = data.needs_you.length;
  const badge = document.getElementById("inbox-badge");
  badge.hidden = !waiting;
  badge.textContent = waiting;
}

function render() {
  const { view, arg } = route();
  document.querySelectorAll(".nav-item[data-view]").forEach((el) => el.classList.toggle("active", el.dataset.view === view));
  if (!data) return;
  renderRoster();
  const page = PAGES[view];
  const title = typeof page.title === "function" ? page.title(arg) : page.title;
  document.getElementById("title").textContent = title;
  document.getElementById("subtitle").textContent = page.subtitle(arg);
  document.title = `${title} · SiftOS`;
  const errors = Object.entries(data.errors || {});
  document.getElementById("page").innerHTML =
    (errors.length ? `<div class="notice notice-danger" style="margin-bottom:16px">Some parts couldn't be read: ${errors.map(([k, v]) => `${esc(k)} (${esc(v)})`).join("; ")}</div>` : "") +
    page.render(arg);
}

async function load() {
  const live = document.getElementById("live");
  try {
    const response = await fetch(`/os/api/state${KEY ? `?key=${encodeURIComponent(KEY)}` : ""}`);
    const body = await response.json();
    if (!response.ok) throw new Error(body.error || `HTTP ${response.status}`);
    data = body;
    live.textContent = `Updated ${new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`;
    live.classList.remove("is-off");
    document.getElementById("ask-room").textContent = data.os.chat === "slack" ? "#general in Slack" : "#general in Discord";
    render();
  } catch (error) {
    live.textContent = "Offline";
    live.classList.add("is-off");
    if (!data) document.getElementById("page").innerHTML = `<div class="notice notice-danger">${esc(error.message)}</div>`;
  }
}

document.querySelectorAll("[data-icon]").forEach((el) => { el.innerHTML = icon(el.dataset.icon); });
document.getElementById("collapse").innerHTML = icon("collapse");
document.getElementById("collapse").addEventListener("click", () => {
  const shell = document.getElementById("shell");
  shell.classList.toggle("is-collapsed");
  localStorage.setItem("siftos-collapsed", shell.classList.contains("is-collapsed") ? "1" : "");
});
if (localStorage.getItem("siftos-collapsed")) document.getElementById("shell").classList.add("is-collapsed");
document.getElementById("ask").addEventListener("click", () => document.getElementById("ask-modal").showModal());
document.getElementById("page").addEventListener("click", (event) => {
  const tab = event.target.closest("[data-tab]");
  if (tab) { inboxTab = tab.dataset.tab; render(); }
});
const search = document.getElementById("search");
search.addEventListener("input", () => {
  const q = search.value.trim();
  location.hash = q ? `#/search/${encodeURIComponent(q)}` : "#/home";
});
document.addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") { event.preventDefault(); search.focus(); }
});
window.addEventListener("hashchange", render);
load();
setInterval(load, REFRESH_MS);
