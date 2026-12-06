# YT-DLP-GUI Companion Firefox Extension

This lightweight Firefox WebExtension works with YT-DLP-GUI's **Sniff Stream** button to capture `.m3u8`, `.mpd`, and `video/mp4` streams directly from your native Firefox browser — avoiding Cloudflare Turnstile / WebDriver bot detection.

## One-Time Setup in Firefox

1. Open Firefox and navigate to `about:debugging#/runtime/this-firefox`.
2. Click **Load Temporary Add-on...** and select `extension/manifest.json` (or install the packaged `.zip` if using Firefox Developer Edition / Nightly with `xpinstall.signatures.required = false`).
3. Open `about:addons`, click **YT-DLP-GUI Stream Sniffer**, and set **Run in Private Windows** to **Allow**.

## How It Works

1. Paste a video page URL in YT-DLP-GUI and click **Sniff Stream**.
2. YT-DLP-GUI starts a loopback-only listener on `http://127.0.0.1:47892` (for up to 60 seconds) and opens the URL in a native Firefox Private Window.
3. Click **Play** on the video. As soon as a stream manifest (`.m3u8` / `.mpd`) or `.mp4` stream is detected, the extension forwards the stream URL + headers (`User-Agent`, `Referer`, `Cookie`, page title) to YT-DLP-GUI and automatically closes just that tab.
4. When YT-DLP-GUI is not actively sniffing, the extension does nothing and never closes any tabs.
