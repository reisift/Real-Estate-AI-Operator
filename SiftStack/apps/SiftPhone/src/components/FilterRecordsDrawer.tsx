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
    presets,
    loadPresets,
    activePresetId,
    loadProperties,
    propertiesError,
  } = useStore();

  const [draftId, setDraftId] = useState<string | null>(activePresetId);
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});

  useEffect(() => {
    if (!open) return;
    setDraftId(activePresetId);
    setError(null);
    if (!session?.siftConnected && !session?.demoMode) return;
    void loadPresets().catch((err) => {
      setError(err instanceof Error ? err.message : "Failed to load presets");
    });
  }, [open, activePresetId, session?.siftConnected, session?.demoMode, session?.siftUser?.uuid, loadPresets]);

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
          {error || propertiesError ? (
            <p className="banner error" role="alert">
              {error || propertiesError}
            </p>
          ) : null}

          {!session?.siftConnected && !session?.demoMode ? (
            <p className="muted">Connect DataSift to load filter presets.</p>
          ) : folders.length === 0 ? (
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
            disabled={!draftId || applying}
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
