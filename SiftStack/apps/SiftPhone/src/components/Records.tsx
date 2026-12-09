import { useEffect, useMemo, useState } from "react";
import {
  mailingAddress,
  ownerName,
  propertyAddress,
  propertyStatusLabel,
} from "../lib/phone";
import { useStore } from "../state/store";
import type { SiftProperty } from "../types";
import { FilterRecordsDrawer } from "./FilterRecordsDrawer";

function listCount(p: SiftProperty): number | null {
  const raw = p.list_count ?? p.lists_count ?? p.lists;
  if (typeof raw === "number" && Number.isFinite(raw)) return raw;
  if (Array.isArray(raw)) return raw.length;
  if (raw != null && Number.isFinite(Number(raw))) return Number(raw);
  return null;
}

function statusTone(label: string): string {
  const key = label.toLowerCase();
  if (key.includes("hot")) return "hot";
  if (key.includes("warm")) return "warm";
  if (key.includes("cold")) return "cold";
  if (key.includes("ghost")) return "ghost";
  if (key.includes("dead")) return "dead";
  if (key.includes("no contact")) return "nocontact";
  if (key.includes("new")) return "new";
  if (label === "—" || !label) return "empty";
  return "default";
}

function skiptraceLabel(p: SiftProperty): string {
  const raw =
    p.skiptrace_ago ??
    p.last_skiptrace ??
    p.skip_traced_at ??
    p.updated_at ??
    null;
  if (raw == null || raw === "") return "—";
  if (typeof raw === "string" && /ago|never/i.test(raw)) return raw;
  return "—";
}

export function Records() {
  const {
    session,
    presets,
    activePresetId,
    properties,
    propertiesTotal,
    propertiesError,
    loadingProperties,
    propertiesOffset,
    propertiesPageSize,
    selectedIds,
    selectedRecords,
    toggleSelect,
    selectAllVisible,
    clearSelection,
    clearActiveFilter,
    enterFocus,
    exitDemo,
    loadProperties,
    setPropertiesPageSize,
    openSoftphone,
    loadPresets,
  } = useStore();

  const [drawerOpen, setDrawerOpen] = useState(false);
  const [sendOpen, setSendOpen] = useState(false);

  useEffect(() => {
    if (!session?.siftConnected && !session?.demoMode) return;
    void loadPresets().catch(() => undefined);
  }, [session?.siftConnected, session?.demoMode, session?.siftUser?.uuid, loadPresets]);

  const activePreset = presets.find((p) => p.uuid === activePresetId);
  const presetLabel = activePreset?.title || activePreset?.name || "Filter";
  const hasFilter = Boolean(activePresetId);
  const emptyUnfiltered = !hasFilter && !loadingProperties;
  const emptyMatch =
    hasFilter &&
    !loadingProperties &&
    !propertiesError &&
    properties.length === 0;

  const page = Math.floor(propertiesOffset / propertiesPageSize) + 1;
  const pageCount = Math.max(1, Math.ceil(propertiesTotal / propertiesPageSize));

  const selectedOnPage = useMemo(
    () => properties.filter((p) => selectedIds.includes(p.uuid)),
    [properties, selectedIds],
  );

  const allPageSelected =
    properties.length > 0 &&
    properties.every((p) => selectedIds.includes(p.uuid));

  if (!session?.siftConnected && !session?.demoMode) {
    return (
      <div className="banner">Connect DataSift on the Connections tab first.</div>
    );
  }

  return (
    <div className={`records-main ${drawerOpen ? "has-drawer" : ""}`}>
      {session.demoMode ? (
        <div className="banner">
          Demo mode is on.{" "}
          <button type="button" className="btn-ghost" onClick={() => void exitDemo()}>
            Exit demo &amp; reconnect
          </button>
        </div>
      ) : null}

      <div className="records-toolbar records-toolbar-filter-only">
        <button
          type="button"
          className="text-btn records-filter-link"
          onClick={() => setDrawerOpen(true)}
        >
          <img src="/assets/icon-filter.svg" alt="" width={24} height={24} />
          Filter Records
        </button>
      </div>

      {hasFilter ? (
        <div className="records-filter-chip-row">
          <p className="records-filtered-by">
            Filtered by · <strong>{presetLabel}</strong>
            <button
              type="button"
              className="chip-clear"
              aria-label="Clear filter"
              onClick={() => clearActiveFilter()}
            >
              ✕
            </button>
          </p>
        </div>
      ) : null}

      {selectedIds.length ? (
        <div className="selection-bar">
          <span>
            Selecting {selectedIds.length}{" "}
            {selectedIds.length === 1 ? "property" : "properties"}
            {selectedOnPage.length !== selectedIds.length
              ? ` (${selectedOnPage.length} on this page)`
              : ""}
          </span>
          <div className="send-to-wrap">
            <button
              type="button"
              className="btn btn-secondary send-to-btn"
              onClick={() => setSendOpen((v) => !v)}
              aria-expanded={sendOpen}
            >
              Send to…
              <img
                src="/assets/icon-chevron-down.svg"
                alt=""
                width={16}
                height={16}
              />
            </button>
            {sendOpen ? (
              <div className="send-to-menu" role="menu">
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setSendOpen(false);
                    enterFocus(selectedRecords);
                  }}
                  disabled={!selectedRecords.length}
                >
                  Enter Focus Mode
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setSendOpen(false);
                    clearSelection();
                  }}
                >
                  Clear Selection
                </button>
              </div>
            ) : null}
          </div>
        </div>
      ) : null}

      {propertiesError ? (
        <div className="banner error">{propertiesError}</div>
      ) : null}

      {emptyUnfiltered ? (
        <div className="records-empty-stage">
          <div className="table-wrap records-table records-table-figma records-table-headers-only">
            <table>
              <thead>
                <HeaderRow
                  allSelected={false}
                  onToggleAll={() => undefined}
                  disabled
                />
              </thead>
            </table>
          </div>
          <div className="records-empty-center">
            <div className="records-empty-card">
              <p className="records-empty-title">Choose a filter to load records</p>
              <p className="records-empty-copy">
                Open Filter Records and choose a preset from your DataSift
                account.
              </p>
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => setDrawerOpen(true)}
              >
                Filter Records
              </button>
              <p className="records-empty-hint">
                No records are downloaded when you open this page.
              </p>
            </div>
          </div>
        </div>
      ) : emptyMatch ? (
        <div className="records-empty-stage">
          <div className="records-empty-center">
            <div className="records-empty-card">
              <p className="records-empty-title">No property records found</p>
              <p className="records-empty-copy">
                <strong>{presetLabel}</strong> returned no matches on this page.
              </p>
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => setDrawerOpen(true)}
              >
                Filter Records
              </button>
            </div>
          </div>
        </div>
      ) : (
        <>
          <div className="table-wrap records-table records-table-figma">
            <table>
              <thead>
                <HeaderRow
                  allSelected={allPageSelected}
                  onToggleAll={selectAllVisible}
                  disabled={!properties.length || loadingProperties}
                />
              </thead>
              <tbody>
                {loadingProperties ? (
                  <tr>
                    <td colSpan={9} className="muted">
                      Loading a page of matching records…
                    </td>
                  </tr>
                ) : null}
                {!loadingProperties
                  ? properties.map((p) => {
                      const selected = selectedIds.includes(p.uuid);
                      const status = propertyStatusLabel(p.status);
                      const lists = listCount(p);
                      return (
                        <tr
                          key={p.uuid}
                          className={`records-row ${selected ? "is-selected" : ""}`}
                          onClick={() => openSoftphone(p)}
                        >
                          <td
                            className="col-check"
                            onClick={(e) => e.stopPropagation()}
                          >
                            <input
                              className="checkbox"
                              type="checkbox"
                              checked={selected}
                              onChange={() => toggleSelect(p.uuid)}
                              aria-label={`Select ${ownerName(p.owner)}`}
                            />
                          </td>
                          <td className="col-owner pii">{ownerName(p.owner)}</td>
                          <td className="col-addr muted pii">{mailingAddress(p)}</td>
                          <td className="col-addr pii">{propertyAddress(p)}</td>
                          <td className="col-info">
                            <img
                              src="/assets/icon-info.svg"
                              alt=""
                              width={16}
                              height={16}
                            />
                          </td>
                          <td>
                            <span
                              className={`status-chip status-${statusTone(status)}`}
                            >
                              {status}
                            </span>
                          </td>
                          <td className="col-skiptrace muted">
                            {skiptraceLabel(p)}
                          </td>
                          <td className="col-lists muted">
                            {lists != null ? (
                              <span className="lists-pill">
                                <img
                                  src="/assets/icon-lists.svg"
                                  alt=""
                                  width={14}
                                  height={14}
                                />
                                {lists}
                              </span>
                            ) : (
                              "—"
                            )}
                          </td>
                          <td className="col-actions" />
                        </tr>
                      );
                    })
                  : null}
              </tbody>
            </table>
          </div>

          {hasFilter && !loadingProperties ? (
            <div className="records-pagination">
              <label className="records-page-size">
                <select
                  value={propertiesPageSize}
                  onChange={(e) => setPropertiesPageSize(Number(e.target.value))}
                >
                  <option value={10}>10</option>
                  <option value={25}>25</option>
                  <option value={50}>50</option>
                </select>
              </label>
              <div className="records-page-nav">
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={page <= 1}
                  onClick={() =>
                    void loadProperties({
                      presetUuid: activePresetId,
                      offset: Math.max(0, propertiesOffset - propertiesPageSize),
                    })
                  }
                >
                  ‹
                </button>
                <span>
                  Page {page} of {pageCount}
                </span>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={page >= pageCount}
                  onClick={() =>
                    void loadProperties({
                      presetUuid: activePresetId,
                      offset: propertiesOffset + propertiesPageSize,
                    })
                  }
                >
                  ›
                </button>
              </div>
            </div>
          ) : null}
        </>
      )}

      <FilterRecordsDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
      />
    </div>
  );
}

function HeaderRow({
  allSelected,
  onToggleAll,
  disabled,
}: {
  allSelected: boolean;
  onToggleAll: () => void;
  disabled?: boolean;
}) {
  return (
    <tr>
      <th className="col-check">
        <input
          className="checkbox"
          type="checkbox"
          checked={allSelected}
          onChange={onToggleAll}
          aria-label="Select all on page"
          disabled={disabled}
        />
      </th>
      <th>Owner</th>
      <th>Mailing address</th>
      <th>Property address</th>
      <th className="col-info">Info</th>
      <th>Status</th>
      <th className="col-skiptrace">Skiptrace</th>
      <th className="col-lists">Lists</th>
      <th className="col-actions">
        <img src="/assets/icon-settings-nav.svg" alt="" width={20} height={20} />
      </th>
    </tr>
  );
}
