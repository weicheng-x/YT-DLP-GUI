"use strict";

// The app opens one local setup page in a private tab. No request listeners
// exist until that tab has redeemed its one-use invitation.
const PROTOCOL = 2;
const MAX_CHOICES = 24;
let current = null;
let connecting = false;

function invitation(raw) {
  try {
    const page = new URL(raw);
    if (page.protocol !== "file:" || page.host || page.search ||
        !/\/yt-dlp-gui-pair-[a-z0-9_-]+\/connect-firefox\.html$/i.test(page.pathname)) return null;
    const match = /^#v2\.(\d{1,5})\.([A-Za-z0-9_-]{43})$/.exec(page.hash);
    if (!match || Number(match[1]) < 1024 || Number(match[1]) > 65535) return null;
    return { endpoint: "http://127.0.0.1:" + match[1] + "/v2", key: match[2] };
  } catch {
    return null;
  }
}

async function post(session, action, fields = {}) {
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), 3000);
  try {
    const response = await fetch(session.endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-YTDLP-Session": session.key },
      body: JSON.stringify({ action, tab: session.tab, ...fields }),
      cache: "no-store",
      credentials: "omit",
      redirect: "error",
      referrerPolicy: "no-referrer",
      signal: abort.signal,
    });
    if (!response.ok) throw new Error("Disconnected");
    return await response.json();
  } finally {
    clearTimeout(timer);
  }
}

function getHeader(headers, name) {
  return (headers || []).find(h => h.name.toLowerCase() === name)?.value || "";
}

function inspectResponse(details) {
  if (details.statusCode < 200 || details.statusCode >= 300 ||
      !Number.isInteger(details.statusCode) || details.method !== "GET") return null;
  let url;
  try { url = new URL(details.url); } catch { return null; }
  if (!["http:", "https:"].includes(url.protocol) || url.username || url.password) return null;
  const path = url.pathname.toLowerCase();
  if (/\.(ts|m4s|vtt|srt|key|cmfa|cmfv)$/.test(path)) return null;
  const type = getHeader(details.responseHeaders, "content-type").split(";")[0].trim().toLowerCase();
  if (["text/html", "application/json", "application/xhtml+xml"].includes(type)) return null;
  const range = getHeader(details.responseHeaders, "content-range").match(/\/(\d+)$/);
  const value = range ? range[1] : getHeader(details.responseHeaders, "content-length").trim();
  const size = /^\d{1,15}$/.test(value) ? Number(value) : null;
  const raw = path + url.search.toLowerCase();
  let kind;
  if (["application/vnd.apple.mpegurl", "application/x-mpegurl"].includes(type) || raw.includes(".m3u8")) {
    kind = "HLS";
  } else if (type === "application/dash+xml" || raw.includes(".mpd")) {
    kind = "DASH";
  } else if (type === "video/mp4" || path.endsWith(".mp4")) {
    if (size !== null && size < 50000) return null;
    kind = "MP4";
  } else {
    return null;
  }
  const hint = /preview|trailer|teaser|preroll/.test(path) ? "preview" : /master|multivariant/.test(path) ? "master" : "";
  return { kind, hint, size, type, host: url.hostname.replace(/^\[|\]$/g, ""), url: url.href };
}

function removeListeners(s) {
  if (!s.headers) return;
  browser.webRequest.onHeadersReceived.removeListener(s.headers);
  s.headers = null;
}

function end(s, notify = false) {
  if (current !== s) return;
  current = null;
  clearTimeout(s.timer);
  clearTimeout(s.expiry);
  removeListeners(s);
  browser.tabs.onUpdated.removeListener(s.navigation);
  browser.tabs.onRemoved.removeListener(s.closed);
  if (notify) void post(s, "stop").catch(() => {});
  s.choices.clear();
  s.key = s.page = "";
}

function samePage(tab, s) {
  return tab.id === s.tab && tab.incognito && tab.url === s.page;
}

async function offer(s, details) {
  if (current !== s || s.sent || details.tabId !== s.tab || details.incognito === false) return;
  const item = inspectResponse(details);
  if (!item || s.choices.has(item.url) || s.choices.size >= MAX_CHOICES) return;
  const tab = await browser.tabs.get(s.tab);
  if (current !== s || !samePage(tab, s) || s.sent || s.choices.has(item.url) || s.choices.size >= MAX_CHOICES) return;
  const number = s.choices.size;
  s.choices.set(item.url, { ...item, number });
  const { kind, hint, size, host } = item;
  // No URL, headers or query parameters in a preview.
  try {
    await post(s, "offer", { number, kind, hint, size, host });
  } catch {
    // A late response may cross the app's selection. The poll settles it.
  }
}

async function poll(s) {
  if (current !== s) return;
  try {
    const next = await post(s, "poll");
    if (current !== s) return;
    if (next.action === "choose" && !s.sent) {
      const selected = Array.from(s.choices.values()).find(c => c.number === next.number);
      const tab = await browser.tabs.get(s.tab);
      if (!selected || current !== s || !samePage(tab, s)) return end(s, true);
      s.sent = true;
      removeListeners(s);
      s.choices.clear();
      await post(s, "deliver", {
        number: selected.number, url: selected.url, type: selected.type, title: (tab.title || "").slice(0,400),
      });
    } else if (next.action === "close" || next.action === "stop") {
      if (s.sent && next.action === "close") {
        const tab = await browser.tabs.get(s.tab);
        if (current === s && samePage(tab, s)) await browser.tabs.remove(s.tab);
      }
      return end(s);
    }
    if (current === s) s.timer = setTimeout(() => void poll(s), 500);
  } catch {
    end(s);
  }
}

async function connect(tabId, change, tab) {
  if (current || connecting || !change.url || tabId < 0 || tab.url !== change.url) return;
  const link = invitation(change.url);
  if (!link) return;
  connecting = true;
  const s = { ...link, tab: tabId, choices: new Map(), sent: false, arrived: false };
  try {
    const allowed = tab.incognito && await browser.extension.isAllowedIncognitoAccess();
    const result = await post(s, "connect", { protocol: PROTOCOL, private: Boolean(allowed) });
    if (!allowed || result.protocol !== PROTOCOL || !/^[A-Za-z0-9_-]{43}$/.test(result.key)) return;
    const page = new URL(result.page);
    if (!["http:", "https:"].includes(page.protocol) || page.username || page.password) return;
    const fresh = await browser.tabs.get(tabId);
    if (!fresh.incognito || fresh.url !== change.url) return;
    s.key = result.key;
    s.page = page.href;
    current = s;
    s.headers = details => { void offer(s, details).catch(() => end(s, true)); };
    s.closed = id => { if (id === s.tab) end(s, true); };
    s.navigation = (id, changes) => {
      if (id !== s.tab || current !== s) return;
      if (changes.url === s.page) s.arrived = true;
      else if (changes.url && changes.url !== change.url) end(s, true);
      else if (s.arrived && changes.status === "loading" && !changes.url && s.sent) end(s, true);
    };
    s.expiry = setTimeout(() => end(s, true), 300000);
    browser.tabs.onUpdated.addListener(s.navigation, { tabId });
    browser.tabs.onRemoved.addListener(s.closed);
    browser.webRequest.onHeadersReceived.addListener(s.headers, {
      tabId, incognito: true, urls: ["http://*/*","https://*/*"],
    }, ["responseHeaders"]);
    await browser.tabs.update(tabId, { url: s.page });
    void poll(s);
  } catch {
    end(s, true);
  } finally {
    connecting = false;
  }
}

browser.tabs.onUpdated.addListener(connect, {
  urls: ["file:///*/yt-dlp-gui-pair-*/connect-firefox.html*"], properties: ["url"],
});
browser.runtime.onMessage.addListener((message, sender) => {
  if (sender.id !== browser.runtime.id) return undefined;
  if (message === "stop" && current) end(current, true);
  return Promise.resolve({ active: Boolean(current), sent: Boolean(current?.sent) });
});
