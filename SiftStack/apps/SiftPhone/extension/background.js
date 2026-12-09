const DATA_SIFT = [
  "https://app.reisift.io/*",
  "https://*.reisift.io/*",
  "https://*.datasift.ai/*",
  "https://*.datasift.io/*",
];

let origin = "";

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function phoneOrigin() {
  if (origin) return origin;
  try {
    const res = await fetch(chrome.runtime.getURL("config.json"));
    const data = await res.json();
    origin = String(data.softphoneOrigin || "").replace(/\/$/, "");
  } catch {
    origin = "";
  }
  return origin || "http://localhost:5173";
}

async function ping(tabId) {
  try {
    return await chrome.tabs.sendMessage(tabId, { type: "ping" });
  } catch {
    return null;
  }
}

async function ensureBridge(tabId) {
  const existing = await ping(tabId);
  if (existing) return existing;
  try {
    await chrome.scripting.executeScript({
      target: { tabId },
      files: ["softphone.js"],
    });
  } catch {
    /* this page cannot take the bridge */
  }
  return ping(tabId);
}

async function findPhoneTab(base) {
  const tabs = await chrome.tabs.query({ url: `${base}/*` });
  let fallback = null;
  for (const tab of tabs) {
    if (tab.id == null) continue;
    if (!fallback) fallback = tab;
    const res = await ping(tab.id);
    if (res && res.ok && res.ready) return tab;
  }
  return fallback;
}

function waitUntilLoaded(tabId) {
  return new Promise((resolve) => {
    const done = () => {
      clearTimeout(timer);
      chrome.tabs.onUpdated.removeListener(onUpdated);
      resolve();
    };
    const timer = setTimeout(done, 15000);
    function onUpdated(id, info) {
      if (id === tabId && info.status === "complete") done();
    }
    chrome.tabs.onUpdated.addListener(onUpdated);
    chrome.tabs.get(tabId).then((tab) => {
      if (tab.status === "complete") done();
    }).catch(done);
  });
}

async function openPhone(base) {
  let tab = await findPhoneTab(base);
  const created = !tab;
  if (!tab) {
    tab = await chrome.tabs.create({ url: `${base}/`, active: true });
  }
  if (tab.id == null) return null;
  await chrome.tabs.update(tab.id, { active: true });
  if (tab.windowId != null) {
    try {
      await chrome.windows.update(tab.windowId, {
        focused: true,
        drawAttention: true,
      });
    } catch {
      /* the window is already in front */
    }
  }
  if (created) await waitUntilLoaded(tab.id);
  await ensureBridge(tab.id);
  return tab;
}

async function ask(tabId, payload) {
  let last = {
    ok: false,
    error: "Sign in on the SiftPhone tab. It is open.",
  };
  for (let i = 0; i < 40; i++) {
    try {
      const res = await chrome.tabs.sendMessage(tabId, payload);
      if (res && res.ok) return res;
      if (res && res.pending) {
        last = res;
        await sleep(400);
        continue;
      }
      if (res && !res.skip) return res;
    } catch {
      await sleep(400);
    }
  }
  return last;
}

async function pushState(state) {
  const tabs = await chrome.tabs.query({ url: DATA_SIFT });
  await Promise.all(
    tabs.map((tab) =>
      tab.id == null
        ? Promise.resolve()
        : chrome.tabs.sendMessage(tab.id, { type: "state", state }).catch(() => undefined),
    ),
  );
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg && msg.type === "state") {
    void pushState(msg.state);
    return;
  }
  if (!msg || (msg.type !== "dial" && msg.type !== "hangup" && msg.type !== "focus")) {
    return;
  }
  void (async () => {
    const base = await phoneOrigin();
    const tab = await openPhone(base);
    if (!tab || tab.id == null) {
      sendResponse({ ok: false, error: "Could not open the SiftPhone tab." });
      return;
    }
    if (msg.type === "focus") {
      sendResponse({ ok: true });
      return;
    }
    sendResponse(
      await ask(tab.id, {
        type: msg.type,
        number: msg.number || "",
        recordUuid: msg.recordUuid || "",
      }),
    );
  })();
  return true;
});
