import { useEffect, useMemo, useState } from "react";
import { useStore } from "../state/store";
import type { FilterPreset } from "../types";
import { AddSavedFiltersModal } from "./AddSavedFiltersModal";

export function SavedFiltersNav() {
  const {
    session,
    presets,
    pinnedIds,
    activePresetId,
    loadPresets,
    loadProperties,
    setView,
    propertiesError,
    loadingProperties,
  } = useStore();
  const [modalOpen, setModalOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!session?.siftConnected && !session?.demoMode) return;
    void loadPresets().catch((err) => {
      setError(err instanceof Error ? err.message : "Failed to load presets");
    });
  }, [session?.siftConnected, session?.demoMode, session?.siftUser?.uuid, loadPresets]);

  const pinned = useMemo(
    () => presets.filter((p) => pinnedIds.includes(p.uuid)),
    [presets, pinnedIds],
  );

  const folders = useMemo(() => groupByFolder(pinned), [pinned]);

  async function selectPreset(uuid: string) {
    setError(null);
    // Switch immediately so Records shows loading / errors.
    setView("records");
    try {
      await loadProperties(uuid);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load records");
    }
  }

  const canUse = Boolean(session?.siftConnected || session?.demoMode);
  const displayError = error || propertiesError;

  return (
    <>
      <div className="saved-filters-nav">
        <div className="saved-filters-head">
          <p className="sidebar-label">Saved filters</p>
          <button
            type="button"
            className="add-preset-btn"
            disabled={!canUse}
            onClick={() => setModalOpen(true)}
          >
            <span>+</span>
            <span>Add preset</span>
          </button>
        </div>

        {!canUse ? (
          <div className="saved-filters-empty">
            <p className="sidebar-copy">
              Connect DataSift to access your saved filter presets.
            </p>
            <p className="sidebar-copy dim">Records unavailable</p>
          </div>
        ) : (
          <div className="saved-filters-scroll">
            {displayError ? (
              <p className="sidebar-copy dim" role="alert">
                {displayError}
              </p>
            ) : null}
            {loadingProperties ? (
              <p className="sidebar-copy dim">Loading records…</p>
            ) : null}
            {pinned.length === 0 ? (
              <p className="sidebar-copy">
                No pinned filters yet. Use + Add preset to pin from your Sift
                account.
              </p>
            ) : (
              folders.map((folder) => (
                <div key={folder.key} className="sf-folder">
                  <div className="sf-folder-label">{folder.title}</div>
                  <div className="sf-folder-body">
                    {folder.presets.map((p) => (
                      <button
                        key={p.uuid}
                        type="button"
                        className={`sf-preset ${activePresetId === p.uuid ? "active" : ""}`}
                        onClick={() => void selectPreset(p.uuid)}
                      >
                        <span className="sf-preset-name">
                          {p.title || p.name || p.uuid}
                        </span>
                        {typeof p.count === "number" ? (
                          <span className="sf-preset-count">{p.count}</span>
                        ) : null}
                      </button>
                    ))}
                  </div>
                </div>
              ))
            )}
          </div>
        )}

        <div className="from-sift-row">
          <span>From your Sift account</span>
          <a
            className="from-sift-manage"
            href="https://app.reisift.io"
            target="_blank"
            rel="noreferrer"
          >
            Manage
          </a>
        </div>
      </div>

      <AddSavedFiltersModal open={modalOpen} onClose={() => setModalOpen(false)} />
    </>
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
