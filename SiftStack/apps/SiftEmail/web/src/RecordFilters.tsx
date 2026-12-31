import { useState } from "react";
import "./filters.css";

type Catalog = { mode: string; offset: number; more: boolean; presets: {uuid: string; title: string; folderTitle: string}[] };
type Page = { mode: string; count: number; results: {uuid: string; address: string}[] };

export function RecordFilters() {
  const [catalog, setCatalog] = useState<Catalog>();
  const [preset, choose] = useState("");
  const [page, show] = useState<Page>();
  const [offset, move] = useState(0);
  const [history, remember] = useState<number[]>([]);
  const [recordsHistory, rememberRecords] = useState<number[]>([]);
  const [busy, wait] = useState(false);
  const [error, warn] = useState("");

  async function read(start?: number, listOffset = 0) {
    wait(true);
    warn("");
    if (start === 0) show(undefined);
    try {
      const list = start === undefined;
      const res = await fetch("/api/sift/" + (list ? "presets?offset=" + listOffset : "properties/search"), {
        headers: {"Content-Type": "application/json", "X-Sift-Preview": "1"},
        method: list ? "GET" : "POST", cache: "no-store",
        body: list ? undefined : JSON.stringify({ presetUuid: preset, offset: start }),
      });
      if (res.status === 429) {
        warn("DataSift rate limit reached. Try again in " + (res.headers.get("Retry-After") || "60") + " seconds.");
        return;
      }
      if (!res.ok) throw new Error();
      const data = await res.json();
      if (list) {
        remember(!catalog || listOffset === 0 ? [] : listOffset < catalog.offset ?
          history.slice(0, -1) : [...history, catalog.offset]);
        setCatalog(data);
        show(undefined);
        choose("");
      } else {
        if (data.mode !== catalog?.mode) throw new Error();
        rememberRecords(start === 0 ? [] : start < offset ? recordsHistory.slice(0, -1) : [...recordsHistory, offset]);
        move(start);
        show(data);
      }
    } catch {
      warn("Could not verify the preset. Check the connection and saved filter in DataSift.");
    } finally { wait(false); }
  }

  return <section className="record-filters" aria-label="Record filters">
    <div className="filter-bar">
      <strong>Record filters</strong>
      {catalog ? <>
        <span>{catalog.mode === "demo" ? "Demo" : "DataSift · Read only"}</span>
        <select disabled={busy} aria-label="Saved preset" value={preset} onChange={e => {
            choose(e.target.value); show(undefined); warn("");
          }}>
          <option value="">{catalog.presets.length ? "Choose a saved preset" : "No saved presets"}</option>
          {catalog.presets.map(p => <option key={p.uuid} value={p.uuid}>{p.folderTitle} / {p.title}</option>)}
        </select>
        {(history.length > 0 || catalog.more) && <>
          <button disabled={busy || !history.length} onClick={() => read(undefined, history[history.length - 1])}>Previous presets</button>
          <span>Presets {catalog.offset + 1}–{catalog.offset + catalog.presets.length}</span>
          <button disabled={busy || !catalog.more} onClick={() => read(undefined, catalog.offset + catalog.presets.length)}>Next presets</button>
        </>}
        <button disabled={!preset || busy} onClick={() => read(0)}>Preview records</button>
        <button disabled={busy} onClick={() => {setCatalog(undefined); show(undefined); warn("");}}>Close filters</button>
      </> : <button disabled={busy} onClick={() => read()}>Browse saved presets</button>}
    </div>
    {busy && <p role="status">Loading…</p>}
    {error && <p role="alert">{error}</p>}
    {page && <>
      <p role="status">{page.count.toLocaleString()} matches · Preview only. No records selected or queued.</p>
      {page.results.map(row => <div className="filter-record" key={row.uuid}>
        <span>{row.address}</span><code>{row.uuid}</code>
      </div>)}
      {(offset > 0 || page.count > page.results.length) && <div className="filter-bar">
        <button disabled={busy || !offset} onClick={() => read(recordsHistory[recordsHistory.length - 1])}>Previous</button>
        <span>{offset + 1}–{offset + page.results.length}</span>
        <button disabled={busy || offset + page.results.length >= page.count} onClick={() => read(offset+page.results.length)}>Next</button>
      </div>}
    </>}
  </section>;
}
