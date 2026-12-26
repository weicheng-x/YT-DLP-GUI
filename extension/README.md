# Sniff Stream for Firefox

Use this optional companion with **YT-DLP-GUI v2.0.0**. It connects the desktop app to a private Firefox tab that you control. The v1 companion uses a different protocol and cannot pair with v2.

## Set up Firefox

1. Launch Firefox normally. Open `about:debugging#/runtime/this-firefox` or use **Settings → Firefox → Copy setup address** in the app.
2. Remove the older temporary companion if it is still loaded. Select **Load Temporary Add-on**.
3. Select the `manifest.json` in this folder. You can also load the separate **yt-dlp-gui-firefox-extension.zip** directly. The Windows application archive is a different ZIP.
4. Open `about:addons`. Select **YT-DLP-GUI Stream Sniffer** and allow it to run in private windows.
5. Repeat the temporary installation after restarting Firefox. See [Mozilla’s temporary add-on instructions](https://extensionworkshop.com/documentation/develop/temporary-installation-in-firefox/).

## Capture a stream

1. Paste a page link into **New download** and select **Sniff Stream**.
2. The app opens a private Firefox tab and pairs it with this download. Use the page normally and start playback. Keep playback in that tab.
3. If several candidates appear, pick one and select **Use stream**. You can extend the time or stop capture. The companion popup can also stop a session.
4. Once analysis succeeds, choose your download options and select **Download**. The original page link stays in the app. If a temporary stream expires, use **Capture again** in Downloads.

**The tab stays open by default.** Settings → Firefox offers automatic closing of the paired tab after successful analysis. Other tabs stay open.

## If something goes wrong

- **The setup page stays open.** Check that the v2 companion is loaded in the Firefox profile launched by the app, check private window permission, then stop and start a new session. Never share the local setup address.
- **No streams appear.** Start the actual video, wait for playback to begin and check that the site did not open another tab. The companion looks for successful HLS playlists, DASH manifests and MP4 media responses. Individual fragments and subtitle files are ignored.
- **The app detects a stream but cannot open it.** The URL may have expired, or the site may require playback within its own player. The companion does not transfer sign-in cookies, solve website challenges or decrypt protected media. Use it only for media you are allowed to download.

## What the companion shares

The extension needs permission to observe media hosted on different domains. It attaches its media listener to the paired tab for the current session. A one-time invitation establishes a short-lived connection to a random port on `127.0.0.1`. The app first receives candidate descriptions. For the selected stream it receives the media URL, content type and page title. Treat stream URLs as private. Browser cookies and authorization headers are excluded. The extension has no external service or saved capture history.
