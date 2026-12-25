# TheTechNetwork fork of Bambuddy

This fork tracks [maziggy/bambuddy](https://github.com/maziggy/bambuddy) with a small privacy patch on top.
Keep the patch small so upstream releases can be merged with few conflicts.

## Changes from upstream

| What | Upstream default | Fork default | Where |
|---|---|---|---|
| Announcements feed (raw.githubusercontent.com) | on | **off** (Settings → turn on) | `backend/app/services/announcements.py`, `backend/app/schemas/settings.py` |
| Native installer / updater source | maziggy/bambuddy | **TheTechNetwork/bambuddy** (override with `BAMBUDDY_REPO`) | `install/install.sh`, `install/update.sh` |
| Bug-report relay (bambuddy.cool) | set | **unset**; the button returns "not configured" unless `BUG_REPORT_RELAY_URL` is set | `backend/app/core/config.py` |

Tests updated to match: `backend/tests/unit/test_announcements_service.py`, `backend/tests/integration/test_announcements_api.py`.

## Obico allowed hosts

The fork's `obico-ml-api` image fetches snapshots only from the hosts in its `ML_API_ALLOWED_HOSTS` variable. Settings → Failure Detection shows the exact line to set there, from Bambuddy Internal URL (or External URL when that is empty), and **Test** fails with the missing entry when the container refuses it.

## Dependencies

Drag and drop (print queue, statistics dashboard) uses `@dnd-kit/react`, the maintained successor of upstream's `@dnd-kit/core` and `@dnd-kit/sortable`, which have had no release since December 2024. When a sync conflicts in `QueuePage.tsx` or `Dashboard.tsx`, keep the fork's drag code.

`renovate.json` extends the shared `github>unabandoned/renovate-config` preset: dependencies stay current, security fixes merge right away, GitHub Actions are pinned to digests. Audit on 2026-12-20: `npm audit` (frontend) and `pip-audit` (requirements.txt) report no known vulnerabilities.

Markdown (folder READMEs, slicer instructions) is rendered with `markdown-to-jsx` instead of upstream's `react-markdown`, whose dependency tree has some 25 packages with no release for over a year. When a sync conflicts in `frontend/src/components/MarkdownContent.tsx`, keep the fork's renderer and take upstream's styling.

## Images

`Dockerfile.fork` builds `ghcr.io/thetechnetwork/bambuddy`, following home-operations/containers: rootless as `nobody:nogroup` (65534), one config volume at `/config` (database, archives, logs), `catatonit` as init, one process, runs with a read-only root filesystem given a writable `/tmp`. No gosu/PUID entrypoint and no Tailscale CLI. Upstream's `Dockerfile` is untouched so syncs stay simple.

`.github/workflows/fork-image.yml` builds it for amd64 and arm64 on every push to main, smoke-tests it read-only and rootless, then publishes tags from `APP_VERSION` (`1.4.0`, `1.4`, `1`) plus `rolling`; pin the digest. Each image carries build provenance and an SBOM attestation (`gh attestation verify --repo TheTechNetwork/bambuddy oci://ghcr.io/thetechnetwork/bambuddy:rolling`) and is scanned with grype. The upstream `cleanup-ghcr.yml` is limited to maziggy/bambuddy so it never prunes the fork's images.

The virtual printer binds 990 through a file capability on python3; under no-new-privileges or with every capability dropped it needs a port above 1024.

## Outbound call review (upstream v1.4.0, Dec 2026)

**No telemetry.** The old `telemetry.py` service (installation ID + version + printer model counts to telemetry.bambuddy.cool, on by default in v0.1.x) is gone upstream. Nothing in the backend reports usage, and the web UI loads no third-party scripts, fonts or analytics.

**On by default** (nothing about the install is sent beyond the IP address of the request):

- `github.com`: update check on startup. Setting: *Check for updates*.
- `bambulab.com` / `wiki.bambulab.com`: printer firmware version check. Setting: *Check printer firmware*.

**Only when you turn it on or use it:**

- `bambuddy.cool`: bug-report relay (description, optional email, screenshot, support info). Off in this fork.
- `raw.githubusercontent.com/maziggy/bambuddy-notifications`: signed announcements feed, fetched and filtered locally. Off in this fork.
- `push.getnotifyapp.com`: Notify! iOS push, Live Activities and widgets (third-party relay).
- Notification providers: Discord, ntfy.sh, Pushover, Bark (api.day.app), CallMeBot, Telegram, webhooks.
- `gadget-pv1-oeapi.octoeverywhere.com`: OctoEverywhere AI failure detection. **Sends camera snapshots to a third party.** Needs an API key.
- Obico: self-hosted URL only.
- Bambu Cloud (`api.bambulab.com/.cn`), MakerWorld, OrcaSlicer cloud, 3dfilamentprofiles.com (OAuth), filamentcolors.xyz, OrcaSlicer profiles on GitHub, GitHub/GitLab/Gitea backups, Home Assistant, Spoolman, WLED/Tasmota/smart plugs: all user-configured.

To block everything else, run the container with outbound traffic allowed only to the printers and Tailscale.

## Syncing with upstream

```sh
git fetch upstream
git rebase upstream/main   # replays the privacy patch
```

The pre-1.4.0 fork history is kept on branch `archive/pre-1.4.0`.
