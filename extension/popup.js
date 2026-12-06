"use strict";

async function checkStatus() {
  const el = document.getElementById("status");
  if (!el) return;
  try {
    const resp = await fetch("http://127.0.0.1:47892/status");
    if (resp.ok) {
      el.textContent = "Listening — click Play on the video tab.";
      el.className = "status ok";
      return;
    }
  } catch {
    // Listener is idle.
  }
  el.textContent = "Idle — click 'Sniff Stream' in YT-DLP-GUI to start.";
  el.className = "status idle";
}

void checkStatus();
