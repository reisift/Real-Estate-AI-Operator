import { useEffect, useMemo, useState } from "react";
import { useStore } from "../state/store";
import type { FilterPreset } from "../types";

type Props = {
  open: boolean;
  onClose: () => void;
};

export function FilterRecordsDrawer({ open, onClose }: Props) {
  const {
    session,
    loadPresets,
    activePresetId,
    loadProperties,
    propertiesError,
  } = useStore();

  const [draftId, setDraftId] = useState<string | null>(activePresetId);
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});

  const [presets, setPage] = useState<FilterPreset[]>([]);
  const [history, setHistory] = useState<number[]>([]);
  const [more, setMore] = useState(false);
  const [loading, setLoading] = useState(false);
  const offset = history[history.length - 1] ?? 0;

  useEffect(() => {
    if (!open) { setHistory([]); return; }
    setDraftId(activePresetId);
    setCollapsed({});
  }, [open, activePresetId, loadPresets]);

  useEffect(() => {
    if (!open || (!session?.siftConnected && !session?.demoMode)) return;
    let disposed = false;
    setError(null);
    setLoading(true);
    setPage([]);
    setMore(false);
    void loadPresets(offset, session.demoMode ? 5 : 25).then(page => {
      if (!disposed) {
        setPage(page.results);
        setMore(page.more);
      }
    }).catch((err) => {
      if (!disposed) setError(err instanceof Error ? err.message : "Failed to load presets");
    }).finally(() => { if (!disposed) setLoading(false); });
    return () => { disposed = true; };
  }, [open, offset, session?.siftConnected, session?.demoMode, loadPresets]);

  const folders = useMemo(() => groupByFolder(presets), [presets]);

  if (!open) return null;

  async function apply() {
    if (!draftId) return;
    setApplying(true);
    setError(null);
    try {
      await loadProperties({
        presetUuid: draftId,
        offset: 0,
        search: "",
      });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not apply filter");
    } finally {
      setApplying(false);
    }
  }

  return (
    <>
      <button
        type="button"
        className="filter-drawer-scrim"
        aria-label="Close filter drawer"
        onClick={onClose}
      />
      <aside className="filter-drawer" aria-label="Filter Records">
        <header className="filter-drawer-head">
          <h2>Filter Records</h2>
          <button
            type="button"
            className="filter-drawer-close"
            onClick={onClose}
            aria-label="Close"
          >
            <img src="/assets/icon-x-drawer.svg" alt="" width={20} height={20} />
          </button>
        </header>

        <div className="filter-drawer-body">
          <div className="preset-pager">
            <button type="button" className="btn btn-secondary" disabled={loading || !history.length}
              onClick={() => {setDraftId(null); setHistory(history.slice(0, -1));}}>Previous presets</button>
            <span aria-live="polite">{loading ? "Loading…" : presets.length ? (offset+1) + "–" + (offset+presets.length) : "No results"}</span>
            <button type="button" className="btn btn-secondary" disabled={loading || !more}
              onClick={() => {setDraftId(null); setHistory([...history, offset + presets.length]);}}>Next presets</button>
          </div>
          {error || propertiesError ? (
            <p className="banner error" role="alert">
              {error || propertiesError}
            </p>
          ) : null}

          {!session?.siftConnected && !session?.demoMode ? (
            <p className="muted">Connect DataSift to load filter presets.</p>
          ) : loading || error ? null : folders.length === 0 ? (
            <p className="muted">No filter presets found for this account.</p>
          ) : (
            folders.map((folder) => {
              const key = folder.title;
              const isCollapsed = Boolean(collapsed[key]);
              return (
                <div key={key} className="filter-folder">
                  <button
                    type="button"
                    className="filter-folder-toggle"
                    onClick={() =>
                      setCollapsed((prev) => ({ ...prev, [key]: !prev[key] }))
                    }
                  >
                    <span>{folder.title}</span>
                    <img
                      src={
                        isCollapsed
                          ? "/assets/icon-chevron-down-drawer.svg"
                          : "/assets/icon-chevron-up-drawer.svg"
                      }
                      alt=""
                      width={20}
                      height={20}
                    />
                  </button>
                  {!isCollapsed ? (
                    <ul className="filter-preset-list">
                      {folder.items.map((p) => {
                        const selected = draftId === p.uuid;
                        const label = p.title || p.name || "Untitled preset";
                        return (
                          <li key={p.uuid}>
                            <button
                              type="button"
                              className={`filter-preset-row ${selected ? "is-selected" : ""}`}
                              onClick={() => setDraftId(p.uuid)}
                            >
                              {label}
                            </button>
                          </li>
                        );
                      })}
                    </ul>
                  ) : null}
                </div>
              );
            })
          )}
        </div>

        <footer className="filter-drawer-footer">
          <button
            type="button"
            className="btn btn-primary filter-apply"
            disabled={!draftId || applying || loading || !presets.some(p => p.uuid === draftId)}
            onClick={() => void apply()}
          >
            <span>{applying ? "Applying…" : "Apply Filters"}</span>
            <img
              src="/assets/icon-chevron-right.svg"
              alt=""
              width={18}
              height={18}
            />
          </button>
        </footer>
      </aside>
    </>
  );
}

function groupByFolder(presets: FilterPreset[]) {
  const map = new Map<string, FilterPreset[]>();
  for (const p of presets) {
    const title = (p.folderTitle || "Default").trim() || "Default";
    const list = map.get(title) ?? [];
    list.push(p);
    map.set(title, list);
  }
  return Array.from(map.entries()).map(([title, items]) => ({ title, items }));
}
