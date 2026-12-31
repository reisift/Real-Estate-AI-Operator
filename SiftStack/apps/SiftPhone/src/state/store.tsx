import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { api, setSessionId, unwrapList } from "../lib/api";
import { loadLocalProfile } from "../lib/lines";
import { digitsOnly } from "../lib/phone";
import {
  loadCallAttemptSettings,
  saveCallAttemptSettings,
  type CallAttemptSettings,
} from "../lib/callAttempts";
import {
  loadDispositions,
  syncCredsWithServer,
  loadPinnedPresetIds,
  patchCredsMeta,
  saveDispositions,
  savePinnedPresetIds,
} from "../lib/storage";
import type {
  DispositionMapping,
  FilterPreset,
  SessionInfo,
  SettingsTab,
  SiftProperty,
  View,
} from "../types";

export type SoftphoneMode = "contact" | "dialpad" | null;

export const DEFAULT_PAGE_SIZE = 10;

function sameCaller(a: string, b: string) {
  const left = digitsOnly(a);
  const right = digitsOnly(b);
  return Boolean(left) && (left === right || left === `1${right}` || right === `1${left}`);
}

type Store = {
  view: View;
  setView: (v: View) => void;
  settingsTab: SettingsTab;
  setSettingsTab: (t: SettingsTab) => void;
  session: SessionInfo | null;
  siftError: string | null;
  twilioError: string | null;
  connectingSift: boolean;
  connectingTwilio: boolean;
  bootstrap: () => Promise<void>;
  connectDatasift: (apiKey: string) => Promise<void>;
  clearDatasift: () => Promise<void>;
  connectTwilio: (payload: {
    twilioAccountSid: string;
    twilioApiKeySid: string;
    twilioApiKeySecret: string;
    publicBaseUrl?: string;
  }) => Promise<void>;
  selectNumber: (phoneNumber: string) => Promise<void>;
  refreshNumbers: () => Promise<void>;
  refreshingNumbers: boolean;
  enableDemo: () => Promise<void>;
  exitDemo: () => Promise<void>;
  disconnect: () => Promise<void>;
  applySession: (s: SessionInfo) => void;
  phoneTags: string[];
  loadPhoneTags: () => Promise<void>;
  presets: FilterPreset[];
  pinnedIds: string[];
  togglePin: (uuid: string) => void;
  loadPresets: (offset?: number, limit?: number) => Promise<{results: FilterPreset[]; more: boolean}>;
  properties: SiftProperty[];
  propertiesTotal: number;
  propertiesError: string | null;
  loadingProperties: boolean;
  activePresetId: string | null;
  propertiesOffset: number;
  propertiesPageSize: number;
  propertiesSearch: string;
  setPropertiesPageSize: (n: number) => void;
  loadProperties: (
    opts?:
      | string
      | null
      | {
          presetUuid?: string | null;
          offset?: number;
          search?: string;
          pageSize?: number;
        },
  ) => Promise<void>;
  clearActiveFilter: () => void;
  selectedIds: string[];
  selectedRecords: SiftProperty[];
  toggleSelect: (uuid: string) => void;
  clearSelection: () => void;
  selectAllVisible: () => void;
  queue: SiftProperty[];
  enterFocus: (props?: SiftProperty[]) => void;
  exitFocus: () => void;
  focusIndex: number;
  setFocusIndex: (i: number) => void;
  currentProperty: SiftProperty | null;
  setCurrentProperty: (p: SiftProperty | null) => void;
  dispositions: DispositionMapping[];
  setDispositions: (m: DispositionMapping[]) => void;
  lastDialedNumber: string | null;
  setLastDialedNumber: (n: string | null) => void;
  softphoneProperty: SiftProperty | null;
  softphoneMode: SoftphoneMode;
  openSoftphone: (property: SiftProperty) => void;
  openDialpad: () => void;
  closeSoftphone: () => void;
  callAttemptSettings: CallAttemptSettings;
  setCallAttemptSettings: (s: CallAttemptSettings) => void;
  statuses: string[];
  loadStatuses: () => Promise<void>;
};

const Ctx = createContext<Store | null>(null);

export function StoreProvider({ children }: { children: ReactNode }) {
  const [view, setViewState] = useState<View>("settings");
  const [settingsTab, setSettingsTab] = useState<SettingsTab>("connections");
  const [session, setSession] = useState<SessionInfo | null>(null);
  const [siftError, setSiftError] = useState<string | null>(null);
  const [twilioError, setTwilioError] = useState<string | null>(null);
  const [connectingSift, setConnectingSift] = useState(false);
  const [connectingTwilio, setConnectingTwilio] = useState(false);
  const [refreshingNumbers, setRefreshingNumbers] = useState(false);
  const [presets, setPresets] = useState<FilterPreset[]>([]);
  const [pinnedIds, setPinnedIds] = useState<string[]>([]);
  const [properties, setProperties] = useState<SiftProperty[]>([]);
  const [propertiesTotal, setPropertiesTotal] = useState(0);
  const [propertiesError, setPropertiesError] = useState<string | null>(null);
  const [loadingProperties, setLoadingProperties] = useState(false);
  const [activePresetId, setActivePresetId] = useState<string | null>(null);
  const [propertiesOffset, setPropertiesOffset] = useState(0);
  const [propertiesPageSize, setPropertiesPageSizeState] =
    useState(DEFAULT_PAGE_SIZE);
  const [propertiesSearch, setPropertiesSearch] = useState("");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [selectedMap, setSelectedMap] = useState<Record<string, SiftProperty>>(
    {},
  );
  const [queue, setQueue] = useState<SiftProperty[]>([]);
  const [focusIndex, setFocusIndex] = useState(0);
  const [currentProperty, setCurrentProperty] = useState<SiftProperty | null>(
    null,
  );
  const [softphoneProperty, setSoftphoneProperty] =
    useState<SiftProperty | null>(null);
  const [softphoneMode, setSoftphoneMode] = useState<SoftphoneMode>(null);
  const [dispositions, setDispositionsState] =
    useState<DispositionMapping[]>(loadDispositions);
  const [lastDialedNumber, setLastDialedNumber] = useState<string | null>(null);
  const [callAttemptSettings, setCallAttemptSettingsState] =
    useState<CallAttemptSettings>(loadCallAttemptSettings);
  const [statuses, setStatuses] = useState<string[]>([]);
  const [phoneTags, setPhoneTags] = useState<string[]>([]);

  const setView = useCallback((v: View) => {
    setViewState(v);
    if (v === "settings") {
      /* keep last settings tab */
    }
    if (v === "connections") {
      // Legacy / onboarding route → Settings › Connections
      setSettingsTab("connections");
      setViewState("settings");
    }
  }, []);

  const applySession = useCallback((s: SessionInfo) => {
    setSessionId(s.sessionId);
    setSession(s);
  }, []);

  const datasiftTicket = useRef(0);

  const connectDatasift = useCallback(
    async (apiKey: string) => {
      const ticket = ++datasiftTicket.current;
      setConnectingSift(true);
      setSiftError(null);
      try {
        const s = await api.connectDatasift(apiKey);
        if (ticket !== datasiftTicket.current) return;
        applySession(s);
      } catch (err) {
        if (ticket !== datasiftTicket.current) return;
        setSiftError(err instanceof Error ? err.message : "DataSift connect failed");
        throw err;
      } finally {
        if (ticket === datasiftTicket.current) setConnectingSift(false);
      }
    },
    [applySession],
  );

  const clearDatasift = useCallback(async () => {
    const ticket = ++datasiftTicket.current;
    setSiftError(null);
    try {
      const next = await api.disconnectDatasift();
      if (ticket !== datasiftTicket.current) return;
      applySession(next);
    } catch {
      /* no phone session yet */
    }
    if (ticket !== datasiftTicket.current) return;
    setPresets([]);
    setProperties([]);
    setPropertiesTotal(0);
    setActivePresetId(null);
    setPinnedIds([]);
  }, [applySession]);

  const connectTwilio = useCallback(
    async (payload: {
      twilioAccountSid: string;
      twilioApiKeySid: string;
      twilioApiKeySecret: string;
      publicBaseUrl?: string;
    }) => {
      setConnectingTwilio(true);
      setTwilioError(null);
      try {
        patchCredsMeta({
          twilioAccountSid: payload.twilioAccountSid,
          twilioApiKeySid: payload.twilioApiKeySid,
          twilioApiKeySecret: payload.twilioApiKeySecret,
          publicBaseUrl: payload.publicBaseUrl || "",
        });
        const s = await api.connectTwilio(payload);
        const preferred = loadLocalProfile().defaultCallerId;
        const match = s.twilioNumbers.find(
          (n) => n.capabilities.voice && sameCaller(n.phoneNumber, preferred),
        );
        applySession(match ? await api.selectNumber(match.phoneNumber) : s);
      } catch (err) {
        setTwilioError(err instanceof Error ? err.message : "Twilio connect failed");
        throw err;
      } finally {
        setConnectingTwilio(false);
      }
    },
    [applySession],
  );

  const restoreSavedConnections = useCallback(async () => {
    const saved = await syncCredsWithServer(
      () => api.localCreds(),
      (body) => api.saveLocalCreds(body),
    );
    const cfg = await api.publicConfig().catch(() => ({ configured: false }));
    if (!cfg.configured && saved.datasiftApiKey) {
      try {
        setConnectingSift(true);
        const s = await api.connectDatasift(saved.datasiftApiKey);
        applySession(s);
      } catch (err) {
        setSiftError(
          err instanceof Error ? err.message : "Could not restore DataSift",
        );
      } finally {
        setConnectingSift(false);
      }
    }
    if (
      saved.twilioAccountSid &&
      saved.twilioApiKeySid &&
      saved.twilioApiKeySecret
    ) {
      try {
        await connectTwilio({
          twilioAccountSid: saved.twilioAccountSid,
          twilioApiKeySid: saved.twilioApiKeySid,
          twilioApiKeySecret: saved.twilioApiKeySecret,
          publicBaseUrl: saved.publicBaseUrl,
        });
      } catch {
        /* twilioError already set */
      }
    }
  }, [applySession, connectTwilio]);

  const selectNumber = useCallback(
    async (phoneNumber: string) => {
      try {
        applySession(await api.selectNumber(phoneNumber));
      } catch (err) {
        const message = err instanceof Error ? err.message : "";
        if (!message.includes("Missing session")) throw err;
        setSessionId(null);
        await restoreSavedConnections();
        applySession(await api.selectNumber(phoneNumber));
      }
    },
    [applySession, restoreSavedConnections],
  );

  const bootstrap = useCallback(async () => {
    try {
      if (getExisting()) {
        const s = await api.status();
        applySession(s);
        // Empty live session (e.g. page reload after server wipe) → restore keys.
        if (!s.siftConnected && !s.twilioConnected && !s.demoMode) {
          await restoreSavedConnections();
        }
        return;
      }
    } catch {
      setSessionId(null);
    }
    const s = await api.bootstrap();
    applySession(s);
    // Server forgot us — reconnect from saved keys.
    await restoreSavedConnections();
  }, [applySession, restoreSavedConnections]);

  useEffect(() => {
    void bootstrap().catch(() => {
      /* first paint without session is fine */
    });
  }, [bootstrap]);

  // Re-read dispositions after storage migrations (e.g. Title Case → snake_case).
  useEffect(() => {
    setDispositionsState(loadDispositions());
  }, []);

  const refreshNumbers = useCallback(async () => {
    setRefreshingNumbers(true);
    setTwilioError(null);
    try {
      const s = await api.refreshNumbers();
      applySession(s);
    } catch (err) {
      setTwilioError(
        err instanceof Error ? err.message : "Could not refresh numbers",
      );
      throw err;
    } finally {
      setRefreshingNumbers(false);
    }
  }, [applySession]);

  const enableDemo = useCallback(async () => {
    const s = await api.demo();
    applySession(s);
  }, [applySession]);

  const exitDemo = useCallback(async () => {
    try {
      await api.exitDemo();
    } catch {
      /* ignore */
    }
    setSessionId(null);
    setProperties([]);
    setQueue([]);
    setView("connections");
    const s = await api.bootstrap();
    applySession(s);
    await restoreSavedConnections();
  }, [applySession, restoreSavedConnections]);

  const disconnect = useCallback(async () => {
    try {
      await api.disconnect();
    } catch {
      /* ignore */
    }
    setSessionId(null);
    setSession(null);
    setProperties([]);
    setQueue([]);
    setView("connections");
    const s = await api.bootstrap();
    applySession(s);
  }, [applySession]);

  const currentConnection = useRef("");
  const connection = JSON.stringify([session?.sessionId, session?.siftUser?.uuid, session?.demoMode]);
  currentConnection.current = connection;
  const loadPresets = useCallback(async (offset = 0, limit = 25) => {
    const page = await api.presets(offset, limit);
    if (connection !== currentConnection.current) throw new Error("Connection changed. Reopen filters.");
    setPresets(previous => {
      const byId = new Map(previous.map(p => [p.uuid, p]));
      for (const preset of page.results) byId.set(preset.uuid, preset);
      return Array.from(byId.values());
    });
    return page;
  }, [connection]);

  const loadPhoneTags = useCallback(async () => {
    const data = await api.phoneTags();
    const list = unwrapList<{ title?: string; name?: string; uuid?: string }>(data);
    setPhoneTags(
      list
        .map((t) => t.title || t.name || "")
        .filter(Boolean),
    );
  }, []);

  const siftOwner = session?.siftUser?.uuid || session?.siftUser?.email || "";
  const pinOwner = useRef<string | null>(null);
  useEffect(() => {
    if (pinOwner.current === siftOwner) return;
    const previous = pinOwner.current;
    pinOwner.current = siftOwner;
    setPinnedIds(siftOwner ? loadPinnedPresetIds(siftOwner) : []);
    if (previous !== null) {
      setPresets([]);
      setProperties([]);
      setPropertiesTotal(0);
      setActivePresetId(null);
      setPropertiesOffset(0);
    }
  }, [siftOwner]);

  const togglePin = useCallback((uuid: string) => {
    const owner = session?.siftUser?.uuid || session?.siftUser?.email || "";
    setPinnedIds((prev) => {
      const next = prev.includes(uuid)
        ? prev.filter((id) => id !== uuid)
        : [...prev, uuid];
      savePinnedPresetIds(next, owner);
      return next;
    });
  }, [session?.siftUser?.uuid, session?.siftUser?.email]);

  const loadProperties = useCallback(
    async (
      opts?:
        | string
        | null
        | {
            presetUuid?: string | null;
            offset?: number;
            search?: string;
            pageSize?: number;
          },
    ) => {
      const normalized =
        typeof opts === "string" || opts == null
          ? { presetUuid: opts ?? null, offset: 0, search: "" }
          : opts;
      const presetUuid =
        "presetUuid" in normalized && normalized.presetUuid !== undefined
          ? normalized.presetUuid
          : activePresetId;
      if (!presetUuid) {
        setActivePresetId(null);
        setProperties([]);
        setPropertiesTotal(0);
        setPropertiesOffset(0);
        setPropertiesSearch("");
        setPropertiesError(null);
        return;
      }
      const offset = normalized.offset ?? 0;
      const search =
        "search" in normalized && normalized.search !== undefined
          ? (normalized.search ?? "")
          : propertiesSearch;
      const pageSize = normalized.pageSize ?? propertiesPageSize;
      const presetChanged = presetUuid !== activePresetId;

      setView("records");
      setLoadingProperties(true);
      setPropertiesError(null);
      setActivePresetId(presetUuid);
      setPropertiesOffset(offset);
      setPropertiesSearch(search);
      setPropertiesPageSizeState(pageSize);
      if (
        presetChanged ||
        (normalized.presetUuid !== undefined && offset === 0 && !search)
      ) {
        setSelectedIds([]);
        setSelectedMap({});
      }
      try {
        const data = await api.searchProperties({
          presetUuid,
          limit: pageSize,
          offset,
          ...(search.trim() ? { search: search.trim() } : {}),
        });
        const list = unwrapList<SiftProperty>(data);
        setProperties(list);
        const total =
          data && typeof data === "object"
            ? Number(
                (data as { total?: number; count?: number }).total ??
                  (data as { count?: number }).count ??
                  list.length,
              )
            : list.length;
        setPropertiesTotal(Number.isFinite(total) ? total : list.length);
        setPropertiesError(null);
      } catch (err) {
        setProperties([]);
        setPropertiesTotal(0);
        setPropertiesError(
          err instanceof Error ? err.message : "Failed to load records",
        );
        throw err;
      } finally {
        setLoadingProperties(false);
      }
    },
    [activePresetId, propertiesPageSize, propertiesSearch],
  );

  const clearActiveFilter = useCallback(() => {
    setActivePresetId(null);
    setProperties([]);
    setPropertiesTotal(0);
    setPropertiesOffset(0);
    setPropertiesSearch("");
    setPropertiesError(null);
    setSelectedIds([]);
    setSelectedMap({});
  }, []);

  const setPropertiesPageSize = useCallback(
    (n: number) => {
      const size = Math.max(1, n);
      setPropertiesPageSizeState(size);
      if (activePresetId) {
        void loadProperties({
          presetUuid: activePresetId,
          offset: 0,
          pageSize: size,
        });
      }
    },
    [activePresetId, loadProperties],
  );

  const toggleSelect = useCallback(
    (uuid: string) => {
      const row = properties.find((p) => p.uuid === uuid);
      setSelectedIds((prev) =>
        prev.includes(uuid)
          ? prev.filter((id) => id !== uuid)
          : [...prev, uuid],
      );
      setSelectedMap((prev) => {
        if (prev[uuid]) {
          const next = { ...prev };
          delete next[uuid];
          return next;
        }
        if (!row) return prev;
        return { ...prev, [uuid]: row };
      });
    },
    [properties],
  );

  const clearSelection = useCallback(() => {
    setSelectedIds([]);
    setSelectedMap({});
  }, []);

  const selectAllVisible = useCallback(() => {
    const pageIds = properties.map((p) => p.uuid);
    const allSelected =
      pageIds.length > 0 && pageIds.every((id) => selectedIds.includes(id));
    if (allSelected) {
      setSelectedIds((prev) => prev.filter((id) => !pageIds.includes(id)));
      setSelectedMap((prev) => {
        const next = { ...prev };
        for (const id of pageIds) delete next[id];
        return next;
      });
      return;
    }
    setSelectedIds((prev) => Array.from(new Set([...prev, ...pageIds])));
    setSelectedMap((prev) => {
      const next = { ...prev };
      for (const row of properties) next[row.uuid] = row;
      return next;
    });
  }, [properties, selectedIds]);

  const selectedRecords = useMemo(
    () =>
      selectedIds
        .map((id) => selectedMap[id])
        .filter(Boolean) as SiftProperty[],
    [selectedIds, selectedMap],
  );

  const enterFocus = useCallback(
    (props?: SiftProperty[]) => {
      const list = props ?? selectedRecords;
      if (!list.length) return;
      setQueue(list);
      setFocusIndex(0);
      setCurrentProperty(list[0] ?? null);
      setView("focus");
    },
    [selectedRecords],
  );

  const exitFocus = useCallback(() => {
    setView("records");
  }, []);

  const setDispositions = useCallback((m: DispositionMapping[]) => {
    setDispositionsState(m);
    saveDispositions(m);
  }, []);

  const openSoftphone = useCallback((property: SiftProperty) => {
    setSoftphoneProperty(property);
    setSoftphoneMode("contact");
    setLastDialedNumber(null);
  }, []);

  const openDialpad = useCallback(() => {
    setSoftphoneProperty(null);
    setSoftphoneMode("dialpad");
    setLastDialedNumber(null);
  }, []);

  const closeSoftphone = useCallback(() => {
    setSoftphoneProperty(null);
    setSoftphoneMode(null);
    setLastDialedNumber(null);
  }, []);

  const setCallAttemptSettings = useCallback((s: CallAttemptSettings) => {
    setCallAttemptSettingsState(s);
    saveCallAttemptSettings(s);
  }, []);

  const loadStatuses = useCallback(async () => {
    const data = await api.statuses();
    const list = unwrapList<{ uuid?: string; title?: string; name?: string }>(data);
    setStatuses(list.map((s) => s.title || s.name || "").filter(Boolean));
  }, []);

  useEffect(() => {
    if (!session?.siftConnected || session.demoMode) return;
    void loadStatuses().catch(() => undefined);
  }, [session?.siftConnected, session?.demoMode, loadStatuses]);

  // loadPhoneTags defined above near loadPresets

  const value = useMemo<Store>(
    () => ({
      view,
      setView,
      settingsTab,
      setSettingsTab,
      session,
      siftError,
      twilioError,
      connectingSift,
      connectingTwilio,
      bootstrap,
      connectDatasift,
      clearDatasift,
      connectTwilio,
      selectNumber,
      refreshNumbers,
      refreshingNumbers,
      enableDemo,
      exitDemo,
      disconnect,
      applySession,
      phoneTags,
      loadPhoneTags,
      presets,
      pinnedIds,
      togglePin,
      loadPresets,
      properties,
      propertiesTotal,
      propertiesError,
      loadingProperties,
      activePresetId,
      propertiesOffset,
      propertiesPageSize,
      propertiesSearch,
      setPropertiesPageSize,
      loadProperties,
      clearActiveFilter,
      selectedIds,
      selectedRecords,
      toggleSelect,
      clearSelection,
      selectAllVisible,
      queue,
      enterFocus,
      exitFocus,
      focusIndex,
      setFocusIndex,
      currentProperty,
      setCurrentProperty,
      dispositions,
      setDispositions,
      lastDialedNumber,
      setLastDialedNumber,
      softphoneProperty,
      softphoneMode,
      openSoftphone,
      openDialpad,
      closeSoftphone,
      callAttemptSettings,
      setCallAttemptSettings,
      statuses,
      loadStatuses,
    }),
    [
      view,
      settingsTab,
      setSettingsTab,
      session,
      siftError,
      twilioError,
      connectingSift,
      connectingTwilio,
      bootstrap,
      connectDatasift,
      clearDatasift,
      connectTwilio,
      selectNumber,
      refreshNumbers,
      refreshingNumbers,
      enableDemo,
      exitDemo,
      disconnect,
      applySession,
      phoneTags,
      loadPhoneTags,
      presets,
      pinnedIds,
      togglePin,
      loadPresets,
      properties,
      propertiesTotal,
      propertiesError,
      loadingProperties,
      activePresetId,
      propertiesOffset,
      propertiesPageSize,
      propertiesSearch,
      setPropertiesPageSize,
      loadProperties,
      clearActiveFilter,
      selectedIds,
      selectedRecords,
      toggleSelect,
      clearSelection,
      selectAllVisible,
      queue,
      enterFocus,
      exitFocus,
      focusIndex,
      currentProperty,
      dispositions,
      setDispositions,
      lastDialedNumber,
      softphoneProperty,
      softphoneMode,
      openSoftphone,
      openDialpad,
      closeSoftphone,
      callAttemptSettings,
      setCallAttemptSettings,
      statuses,
      loadStatuses,
    ],
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

function getExisting() {
  return Boolean(localStorage.getItem("softphone.sessionId"));
}

export function useStore() {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useStore outside provider");
  return ctx;
}
