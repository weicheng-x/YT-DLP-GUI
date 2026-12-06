"use strict";

const BRIDGE_BASE = "http://127.0.0.1:47892";
const CAPTURE_URL = `${BRIDGE_BASE}/capture`;

const IGNORED_EXTS = [".ts", ".m4s", ".vtt", ".srt", ".key"];
const STREAM_URL_KEYWORDS = [".m3u8", ".mpd", ".mp4"];
const STREAM_CONTENT_TYPES = [
  "application/vnd.apple.mpegurl",
  "application/x-mpegurl",
  "application/dash+xml",
  "video/mp4",
];
const MIN_MP4_BYTES = 50000;
const MAX_CACHED_REQUESTS = 500;

/** @type {Map<string, {userAgent: string, referer: string, cookie: string, url: string}>} */
const requestHeaderCache = new Map();

function getHeaderCI(headers, name) {
  if (!Array.isArray(headers)) return "";
  const target = name.toLowerCase();
  for (const h of headers) {
    if (h && typeof h.name === "string" && h.name.toLowerCase() === target) {
      return h.value || "";
    }
  }
  return "";
}

function isIgnoredPath(pathname) {
  const lower = pathname.toLowerCase();
  return IGNORED_EXTS.some((ext) => lower.endsWith(ext));
}

function isManifestUrl(rawUrl) {
  try {
    const parsed = new URL(rawUrl);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return false;
    if (isIgnoredPath(parsed.pathname)) return false;
    const p = parsed.pathname.toLowerCase();
    const q = parsed.search.toLowerCase();
    return p.includes(".m3u8") || p.includes(".mpd") || q.includes(".m3u8") || q.includes(".mpd");
  } catch {
    return false;
  }
}

function isStreamResponse(rawUrl, contentType, contentLength) {
  let parsed;
  try {
    parsed = new URL(rawUrl);
  } catch {
    return false;
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return false;
  if (isIgnoredPath(parsed.pathname)) return false;

  const p = parsed.pathname.toLowerCase();
  const q = parsed.search.toLowerCase();
  const ct = (contentType || "").split(";")[0].trim().toLowerCase();

  const urlMatched =
    STREAM_URL_KEYWORDS.some((kw) => p.includes(kw)) ||
    q.includes(".m3u8") ||
    q.includes(".mpd");
  const ctMatched = STREAM_CONTENT_TYPES.some((type) => ct.includes(type));
  if (!urlMatched && !ctMatched) return false;

  const isMp4 = ct.includes("video/mp4") || p.endsWith(".mp4");
  if (isMp4 && contentLength !== null && contentLength >= 0 && contentLength < MIN_MP4_BYTES) {
    return false;
  }
  return true;
}

async function sendCapturedStream(tabId, streamUrl, headers, contentType, contentLength) {
  if (tabId < 0) return;

  let pageUrl = headers.referer || "";
  let pageTitle = "";
  try {
    const tab = await browser.tabs.get(tabId);
    if (tab) {
      pageUrl = tab.url || pageUrl;
      pageTitle = tab.title || "";
    }
  } catch {
    // Tab may have navigated or closed.
  }

  const payload = {
    stream_url: streamUrl,
    page_url: pageUrl,
    page_title: pageTitle,
    user_agent: headers.userAgent || navigator.userAgent || "",
    referer: headers.referer || pageUrl,
    cookie: headers.cookie || "",
    content_type: contentType || "",
    content_length: contentLength,
  };

  try {
    const resp = await fetch(CAPTURE_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!resp.ok) return;
    const data = await resp.json();
    if (data && data.ok && data.close_tab) {
      try {
        await browser.tabs.remove(tabId);
      } catch {
        // Ignore if user already closed the tab.
      }
    }
  } catch {
    // YT-DLP-GUI listener is not active; do nothing.
  }
}

browser.webRequest.onBeforeSendHeaders.addListener(
  (details) => {
    if (details.tabId < 0) return;
    if (details.url.startsWith(BRIDGE_BASE)) return;

    const cached = {
      userAgent: getHeaderCI(details.requestHeaders, "user-agent"),
      referer: getHeaderCI(details.requestHeaders, "referer"),
      cookie: getHeaderCI(details.requestHeaders, "cookie"),
      url: details.url,
    };

    if (requestHeaderCache.size >= MAX_CACHED_REQUESTS) {
      const oldestKey = requestHeaderCache.keys().next().value;
      if (oldestKey) requestHeaderCache.delete(oldestKey);
    }
    requestHeaderCache.set(details.requestId, cached);

    if (isManifestUrl(details.url)) {
      void sendCapturedStream(details.tabId, details.url, cached, "", null);
    }
  },
  { urls: ["<all_urls>"] },
  ["requestHeaders"]
);

browser.webRequest.onHeadersReceived.addListener(
  (details) => {
    if (details.tabId < 0) return;
    if (details.url.startsWith(BRIDGE_BASE)) return;

    const cached = requestHeaderCache.get(details.requestId) || {
      userAgent: "",
      referer: "",
      cookie: "",
      url: details.url,
    };
    requestHeaderCache.delete(details.requestId);

    const contentType = getHeaderCI(details.responseHeaders, "content-type");
    const rawLen = getHeaderCI(details.responseHeaders, "content-length").trim();
    const contentLength = /^\d+$/.test(rawLen) ? parseInt(rawLen, 10) : null;

    if (isStreamResponse(details.url, contentType, contentLength)) {
      void sendCapturedStream(details.tabId, details.url, cached, contentType, contentLength);
    }
  },
  { urls: ["<all_urls>"] },
  ["responseHeaders"]
);

browser.webRequest.onErrorOccurred.addListener(
  (details) => {
    requestHeaderCache.delete(details.requestId);
  },
  { urls: ["<all_urls>"] }
);
