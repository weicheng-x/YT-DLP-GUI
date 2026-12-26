"use strict";
async function refresh() {
  const status = document.getElementById("status");
  const stop = document.getElementById("stop");
  const allowed = await browser.extension.isAllowedIncognitoAccess();
  const { active, sent } = await browser.runtime.sendMessage("status");
  status.className = active ? "status ok" : "status idle";
  status.textContent = !allowed ? "Allow private windows in about:addons to connect."
    : !active ? "Ready. Click Sniff Stream in the desktop app."
    : sent ? "Checking the selected stream…" : "Listening in the private tab opened by the app. Press Play.";
  stop.hidden = !active;
  stop.onclick = async () => { await browser.runtime.sendMessage("stop"); await refresh(); };
}
void refresh();
