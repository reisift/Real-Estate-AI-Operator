import { useEffect, useMemo, useState } from "react";
import { useStore } from "../state/store";
import type { FilterPreset } from "../types";

type Props = {
  open: boolean;
  onClose: () => void;
};

export function AddSavedFiltersModal({ open, onClose }: Props) {
  const { pinnedIds, togglePin, loadPresets } = useStore();
  const [presets, setPresets] = useState<FilterPreset[]>([]);
  const [pages, setPages] = useState<number[]>([]);
  const [more, setMore] = useState(false);
  const [failure, setFailure] = useState("");
  const [generation, refresh] = useState(0);
  const offset = pages[pages.length - 1] || 0;
  const [query, setQuery] = useState("");
  const [draftPins, setDraftPins] = useState<string[]>([]);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [refreshing, setRefreshing] = useState(false);

  useEffect(() => {
    if (!open) { setPages([]); return; }
    setDraftPins([...pinnedIds]);
    setQuery("");
  }, [open, pinnedIds]);

  useEffect(() => {
    if (!open) return;
    let closed = false;
    setRefreshing(true);
    setFailure("");
    setPresets([]);
    setMore(false);
    void loadPresets(offset).then(page => {
      if (closed) return;
      setPresets(page.results);
      setMore(page.more);
      setExpanded({});
    }).catch(err => { if (!closed) setFailure(err.message); })
      .finally(() => { if (!closed) setRefreshing(false); });
    return () => { closed = true; };
  }, [open, offset, generation, loadPresets]);

  const folders = useMemo(() => {
    const q = query.trim().toLowerCase();
    const filtered = q
      ? presets.filter((p) => {
          const hay = `${p.title || ""} ${p.name || ""} ${p.folderTitle || ""}`.toLowerCase();
          return hay.includes(q);
        })
      : presets;
    return groupByFolder(filtered);
  }, [presets, query]);

  // While searching, auto-expand folders that have matches
  useEffect(() => {
    if (!open) return;
    if (!query.trim()) return;
    setExpanded((prev) => {
      const next = { ...prev };
      for (const f of folders) next[f.key] = true;
      return next;
    });
  }, [open, query, folders]);

  const addedCount = draftPins.filter((id) => !pinnedIds.includes(id)).length;
  const removedCount = pinnedIds.filter((id) => !draftPins.includes(id)).length;
  const changeCount = addedCount + removedCount;
  const selectedNewCount = addedCount;
  const alreadyPinned = pinnedIds.length;

  if (!open) return null;

  function toggleFolder(key: string) {
    setExpanded((prev) => ({ ...prev, [key]: !prev[key] }));
  }

  function toggleDraft(uuid: string) {
    setDraftPins((prev) =>
      prev.includes(uuid) ? prev.filter((id) => id !== uuid) : [...prev, uuid],
    );
  }

  function apply() {
    const toAdd = draftPins.filter((id) => !pinnedIds.includes(id));
    const toRemove = pinnedIds.filter((id) => !draftPins.includes(id));
    for (const id of toAdd) togglePin(id);
    for (const id of toRemove) togglePin(id);
    onClose();
  }

  return (
    <div className="modal-backdrop" role="presentation" onClick={onClose}>
      <div
        className="modal-panel add-filters-modal"
        role="dialog"
        aria-labelledby="add-filters-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-intro">
          <div className="modal-head">
            <h2 id="add-filters-title">Add saved filters</h2>
            <button
              type="button"
              className="modal-close"
              onClick={onClose}
              aria-label="Close"
            >
              <img src="/assets/icon-x-drawer.svg" alt="" width={20} height={20} />
            </button>
          </div>
          <p className="modal-sub">
            Choose existing presets from your Sift account to pin to this view.
            This does not create or edit filters in Sift.
          </p>
        </div>

        <div className="modal-browser">
          <div className="modal-toolbar">
            <div className="search-field">
              <img
                src="/assets/icon-search-drawer.svg"
                alt=""
                width={16}
                height={16}
              />
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search this page"
              />
            </div>
            <button
              type="button"
              className="btn btn-secondary"
              disabled={refreshing}
              onClick={() => refresh(n => n+1)}
            >
              {refreshing ? "Refreshing…" : "Refresh list"}
            </button>
          </div>

          {failure && <p role="alert">{failure}</p>}
          <div className="preset-pager">
            <button type="button" disabled={refreshing || !pages.length} onClick={() => setPages(pages.slice(0,-1))}>Previous presets</button>
            <span>{presets.length ? (offset+1) + "–" + (offset+presets.length) : ""}</span>
            <button type="button" disabled={refreshing || !more} onClick={() => setPages([...pages,offset+presets.length])}>Next presets</button>
          </div>
          <div className="modal-list-meta">
            <span>
              {presets.length} presets · {alreadyPinned} already pinned
            </span>
            <span>Records</span>
          </div>

          <div className="modal-filter-scroll">
            {folders.length === 0 ? (
              <p className="muted">No presets found.</p>
            ) : (
              folders.map((folder) => {
                const isOpen = expanded[folder.key] === true;
                return (
                  <div key={folder.key} className="modal-folder">
                    <button
                      type="button"
                      className="modal-folder-head"
                      onClick={() => toggleFolder(folder.key)}
                      aria-expanded={isOpen}
                    >
                      <img
                        className={`modal-folder-chevron ${isOpen ? "open" : ""}`}
                        src="/assets/icon-chevron-down-drawer.svg"
                        alt=""
                        width={16}
                        height={16}
                      />
                      <img
                        src="/assets/icon-folder-drawer.svg"
                        alt=""
                        width={16}
                        height={16}
                      />
                      <strong>{folder.title}</strong>
                    </button>
                    {isOpen ? (
                      <div className="modal-folder-body">
                        {folder.presets.map((p) => {
                          const checked = draftPins.includes(p.uuid);
                          const wasPinned = pinnedIds.includes(p.uuid);
                          const newlySelected = checked && !wasPinned;
                          return (
                            <label
                              key={p.uuid}
                              className={`modal-preset-row ${newlySelected ? "selected" : ""}`}
                            >
                              <span
                                className={`ds-checkbox ${checked ? "checked" : ""} ${wasPinned && checked ? "pinned" : ""}`}
                                aria-hidden
                              >
                                {checked ? (
                                  <img
                                    src={
                                      wasPinned
                                        ? "/assets/icon-checkmark-disabled.svg"
                                        : "/assets/icon-checkmark.svg"
                                    }
                                    alt=""
                                    width={20}
                                    height={20}
                                  />
                                ) : null}
                              </span>
                              <input
                                type="checkbox"
                                className="sr-only"
                                checked={checked}
                                onChange={() => toggleDraft(p.uuid)}
                              />
                              <span className="modal-preset-name">
                                {p.title || p.name || p.uuid}
                              </span>
                              {wasPinned && checked ? (
                                <span className="pinned-badge">Pinned</span>
                              ) : null}
                              {typeof p.count === "number" ? (
                                <span className="modal-preset-count">{p.count}</span>
                              ) : null}
                            </label>
                          );
                        })}
                      </div>
                    ) : null}
                  </div>
                );
              })
            )}
          </div>
        </div>

        <div className="modal-foot">
          <div className="modal-note">
            <img
              src="/assets/icon-info-drawer.svg"
              alt=""
              width={16}
              height={16}
            />
            <p>
              Records load on demand when you select a pinned filter. Only
              preset IDs and preferences are saved locally, not a separate
              property database.
            </p>
          </div>
          <div className="modal-actions">
            <div className="modal-selection-summary">
              <strong>
                {selectedNewCount
                  ? `${selectedNewCount} filter${selectedNewCount === 1 ? "" : "s"} selected`
                  : changeCount
                    ? `${changeCount} change${changeCount === 1 ? "" : "s"}`
                    : `${draftPins.length} pinned`}
              </strong>
              <a
                className="manage-link"
                href="https://app.reisift.io"
                target="_blank"
                rel="noreferrer"
              >
                Manage in Sift ↗
              </a>
            </div>
            <div className="modal-action-btns">
              <button type="button" className="btn btn-secondary" onClick={onClose}>
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={!changeCount}
                onClick={apply}
              >
                {addedCount
                  ? `Add ${addedCount} filter${addedCount === 1 ? "" : "s"}`
                  : changeCount
                    ? "Save pins"
                    : "Add filters"}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function groupByFolder(presets: FilterPreset[]) {
  const map = new Map<
    string,
    { key: string; title: string; presets: FilterPreset[] }
  >();
  for (const p of presets) {
    const key = p.folderUuid || "ungrouped";
    const title = p.folderTitle || "Ungrouped";
    if (!map.has(key)) map.set(key, { key, title, presets: [] });
    map.get(key)!.presets.push(p);
  }
  return Array.from(map.values()).sort((a, b) => a.title.localeCompare(b.title));
}
