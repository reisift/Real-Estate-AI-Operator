import express from "express";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { agentAuthorized, createAgentKey, readAgentKey } from "./agentKey.js";
import { claimNext, enqueue, finishJob, readJobs, storeName } from "./jobs.js";

const PORT = Number(process.env.PORT || 8789);
const app = express();
app.use(express.json({ limit: "1mb" }));

const here = path.dirname(fileURLToPath(import.meta.url));
const dist = path.join(here, "..", "dist");

function requireAgent(req: express.Request, res: express.Response, next: express.NextFunction) {
  if (!readAgentKey()) {
    res.status(401).json({ error: "No agent key yet. Create one on the SiftDeep page." });
    return;
  }
  if (!agentAuthorized(req.header("authorization"))) {
    res.status(401).json({ error: "Bad agent key." });
    return;
  }
  next();
}

function takeAddresses(body: { address?: string; addresses?: string[] }): string[] {
  const many = Array.isArray(body.addresses) ? body.addresses : [];
  const one = typeof body.address === "string" ? [body.address] : [];
  return [...one, ...many].map((row) => String(row || "").trim()).filter(Boolean);
}

app.get("/api/health", (_req, res) => {
  res.json({ ok: true, store: storeName() });
});

app.get("/api/jobs", async (_req, res) => {
  res.json({ jobs: await readJobs(), store: storeName() });
});

app.post("/api/jobs", async (req, res) => {
  const addresses = takeAddresses(req.body || {});
  if (!addresses.length) {
    res.status(400).json({ error: "Send address or addresses." });
    return;
  }
  res.json({ jobs: await enqueue(addresses), store: storeName() });
});

app.post("/api/agent/jobs", requireAgent, async (req, res) => {
  const addresses = takeAddresses(req.body || {});
  if (!addresses.length) {
    res.status(400).json({ error: "Send address or addresses." });
    return;
  }
  res.json({ jobs: await enqueue(addresses), store: storeName() });
});

app.post("/api/jobs/claim", requireAgent, async (_req, res) => {
  const result = await claimNext();
  if (result.busy) {
    res.status(409).json({ error: "A job is already running.", job: result.busy });
    return;
  }
  res.json({ job: result.job });
});

app.post("/api/jobs/:id/finish", requireAgent, async (req, res) => {
  const job = await finishJob(req.params.id, req.body || {});
  if (!job) {
    res.status(404).json({ error: "No job with that id." });
    return;
  }
  res.json({ job });
});

app.get("/api/agent-key", (_req, res) => {
  const stored = readAgentKey();
  res.json({ set: Boolean(stored), hint: stored?.hint || "" });
});

app.post("/api/agent-key", (_req, res) => {
  const stored = createAgentKey();
  res.json({ key: stored.key, hint: stored.hint });
});

app.use(express.static(dist));
app.get("*", (req, res, next) => {
  if (req.path.startsWith("/api")) {
    next();
    return;
  }
  const index = path.join(dist, "index.html");
  if (!fs.existsSync(index)) {
    res.status(404).type("text").send("Page is not built. Run npm run dev.");
    return;
  }
  res.sendFile(index);
});

app.listen(PORT, () => {
  console.log(`SiftDeep API http://localhost:${PORT}`);
});
