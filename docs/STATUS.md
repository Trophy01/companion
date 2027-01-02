# Status

Update this file in the same commit as the work it describes.

## Works (checked)

- A release APK was previously built for the blank Flutter template only; this app slice
  has no verified APK.
- Capturing desktop notifications with `busctl --user monitor`.
- Reading media, volume, sensors and the wallpaper path on the PC by hand.

- The app core had previously passed `flutter analyze`; the current full-app analyzer
  run could not execute in this workspace (see the tablet integration milestone below).

## Server foundation milestone (2027-01-01)

- Fixed the `stats.py` syntax error that prevented the hub from importing stats,
  imported `asyncio` for the polling loop, and repaired CPU/core counter arithmetic,
  default-route metric parsing, and fan-file reading. Network counters now match exact
  device names; absent or incomplete counters return zero rates without replacing the
  last valid baseline. Unavailable disks remain `None`; optional sensors continue to
  return `None`.
- Added regression tests proving the five implemented modules load while the
  intentionally absent `system` and `agents` modules are skipped, plus focused CPU,
  per-core, and network-rate sampling tests, including prefix collisions and missing
  network counters.
- Verified:
  - `cd server && python3 -m unittest discover -v` — all 7 server tests passed; the
    expected missing-module warnings for `system` and `agents` were logged.
  - `cd server && python3 -m compileall -q .` — passed.
- Not yet verified on the real PC: running the hub, live topic publication and commands,
  and actual hardware sensor/network readings. No service was installed or left running,
  and no APK was built.

## Server command-contract milestone (2027-01-01)

- Added a cross-language regression test that extracts literal `runCommand` names
  from `app/lib` and verifies they are registered by the implemented server modules.
- Media now registers `media.player`, keeps an explicitly selected discovered player
  active until it disappears, falls back to the current player selection, and rejects
  invalid seek positions.
- Audio registers the app's fully qualified `audio.*` commands and validates volume
  bounds, mute types, currently available outputs, and current sink-input IDs.
- Notifications registers the app's `notifications.*` commands, publishes an initial
  snapshot, handles malformed hints safely, rejects boolean IDs, and preserves task
  cancellation during monitor shutdown.
- Wallpaper versions now reflect the active image's path, modification time, and size;
  unchanged snapshots are not republished.
- Verified from `server/`:
  - `python3 -m unittest discover -s tests -v` — all 18 tests passed; the expected
    missing-module warnings for `system` and `agents` were logged.
  - `python3 -m compileall -q .` — passed.
- Not yet verified on the real PC: hub startup, live command handling and topic
  publication, desktop notification monitoring, audio/media integrations, and wallpaper
  metadata changes against the actual wallpaper file. No service was left running, and
  no APK was built.

## Server review follow-up (2027-01-01)

- Media seek now rejects positions past the selected player's known length and rejects
  players that do not support seeking, in addition to its existing numeric checks.
- Notification parsing now substitutes safe strings for malformed app/title/body fields
  (empty body), skips payloads with invalid container types or field counts, and ignores
  valid JSON monitor messages that are not objects.
- Verified from `server/`:
  - `python3 -m unittest discover -s tests -v` — all 22 tests passed; the expected
    missing-module warnings for `system` and `agents` were logged.
  - `python3 -m compileall -q .` — passed.
- Real-PC integration remains unrun. No service was left running, and no APK was built.

## Notification history startup follow-up (2027-01-01)

- History entries with missing or malformed urgency now remain visible with the safe
  default urgency `1`.
- `axctl notification list` exposes integer notification IDs. `busctl` JSON includes
  the call sender/cookie and return destination/reply-cookie; its `payload.data`
  contains the D-Bus arguments, and Notify returns the notification ID as `u`. The
  monitor captures those returns and reconciles exact, non-replacing IDs against the
  initial 50-item history snapshot. Each history ID can match only once; calls with a
  nonzero `replaces_id` are retained.
- No content fingerprint or timestamp heuristic is used. If a call/reply or history ID
  is missing or malformed, the live item is retained and a duplicate may remain. The
  history contract has no daemon-generation token, so ID reuse across service restarts
  cannot be ruled out; reconciliation is limited to IDs present in the startup snapshot
  and is one-for-one.
- Verified from `server/`:
  - `python3 -m unittest discover -s tests -p test_notifications_history.py -v` — all
    9 notification-history tests passed.
  - `python3 -m unittest discover -s tests -p test_command_contract.py -v` — all 16
    command-contract tests passed.
  - `python3 -m unittest discover -s tests -v` — all 34 server tests passed; expected
    warnings for missing `system` and `agents` modules were logged.
- No Flutter or APK work was performed. Real-PC notification monitoring remains
  unverified.

## Media time-unit follow-up (2027-01-01)

- MPRIS `mpris:length` and `position` arrive in microseconds; media snapshots now
  convert both to seconds, which is the app protocol unit. `media.seek` continues to
  pass seconds directly to `playerctl`, and length checks compare seconds to seconds.
- Regression coverage uses MPRIS values of 120,000,000 µs and 30,000,000 µs, asserting
  120/30-second snapshots, a 30-second playerctl seek, and a seconds-based length bound.
- Verified from `server/`:
  - `python3 -m unittest discover -s tests -v` — all 23 tests passed; the expected
    missing-module warnings for `system` and `agents` were logged.
  - `python3 -m compileall -q .` — passed.
- Build/device limitations: the Flutter app has not been rebuilt or installed, media
  seeking has not been verified on a tablet or against live PC MPRIS, and no service was
  started or left running. No APK was built.

## Wallpaper poller runtime follow-up (2027-01-01)

- A temporary hub smoke test listened on ports 8787/8788 and loaded the modules, but
  the wallpaper poller repeatedly crashed with `NameError: name 'asyncio' is not
  defined` and restarted. The hub process was stopped, and both ports were confirmed
  no longer listening. The smoke test used an isolated test configuration.
- Imported `asyncio` at module scope in `wallpaper.py` and added a regression test that
  runs the real polling loop through its update and wait before stopping it with a test
  sentinel.
- Verified from `server/`:
  - `python3 -m unittest discover -s tests -v` — all 24 tests passed; the expected
    missing-module warnings for `system` and `agents` were logged.
  - `python3 -m compileall -q .` — passed.
- Live module data and tablet interaction remain unverified. No service was left running,
  no pairing credentials were used, and no APK was built.

## Post-fix temporary hub smoke test (2027-01-01)

- On Arch, the hub logged `listening on port 8787 with media, audio, stats,
  notifications, wallpaper`. The only expected warnings were that `system` and
  `agents` were absent. No wallpaper restart warning appeared during the observation
  interval.
- HTTPS `/ws` without a token returned 401. UDP `TABCOMPANION?` returned discovery
  information with port 8787.
- The hub was stopped and both ports were verified closed. The test used an isolated
  session-path configuration; its temporary certificate and key were removed. No
  persistent service remains.
- Authenticated WebSocket state/commands and tablet pairing were not tested. Local
  Flutter/build/device limitations described in the handoff above remain.

## Current handoff (2027-01-01)

- Repaired the screen draft's duplicate Flutter/material imports, duplicate pairing type,
  `runCommand` argument mismatch, malformed `BoxDecoration`, bad palette access, invalid
  numeric/list typing, and other reported compile issues.
- Python compilation passes. Flutter formatting and full `flutter analyze` remain
  unverified: the local commands returned `unionfs failed` with launcher exit status 0.
  The one release build attempt is recorded below; it did not produce an APK. The cloud
  toolchain and Hermes laptop session are not connected to this workspace.
- No APK has been produced or transferred from this workspace.

## Tablet integration milestone (2027-01-01)

- Reviewed the literal media/audio command names and argument maps in `pc.dart`,
  `media_view.dart`, and `media_bar.dart` against the registered hub commands. The
  Task 2 command-contract test passed, so no Dart command changes were needed. Socket
  access remains in `pc.dart`.
- Added Arch PC hub startup instructions to the README, including the `python-aiohttp`
  dependency, PC utilities, TCP/UDP ports, foreground stop procedure, and the fact that
  systemd auto-start is not included.
- Verified:
  - From `server/`, `python3 -m unittest tests.test_command_contract -v` — all 15
    tests passed, including the shipped-view command registration contract.
  - From `server/`, `python3 -m unittest discover -s tests -v` — all 22 tests passed;
    expected warnings for missing `system` and `agents` modules were logged.
  - From `server/`, `python3 -m compileall -q .` — passed.
  - From `app/`, `dart format --output=none --set-exit-if-changed lib` — printed
    `unionfs failed` (launcher exit status 0); formatter check could not be verified.
  - From `app/`, `flutter analyze --no-pub` — printed `unionfs failed` (launcher exit
    status 0); analysis could not be verified.
  - From `app/`, the single release build attempt,
    `flutter build apk --release --target-platform android-arm64` — printed
    `unionfs failed` (launcher exit status 0). Verified that
    `app/build/app/outputs/flutter-apk/app-release.apk` was absent; build success is
    not claimed.
- Still unverified: hub startup and live commands on the Arch PC; home-Wi-Fi
  pairing/discovery, state updates, media/audio controls, screen-off/resume, Wi-Fi loss,
  and PC suspend/reconnect on the physical tablet. No service is running or installed,
  no app has been installed on a device, and no APK is being committed.

## Agents backend milestone (2027-01-01, branch `feature/agents-backend`)

- Added `server/agents.py` (topic `"agents"`) and stdlib-only read-only adapters in
  `server/agent_providers/` for **Hermes** (deep collector + CLI controls), **Codex**,
  **Copilot CLI**, **Claude Code**, and **Antigravity** (IDE + CLI).
- No UI files (`app/`) were modified. The backend is on branch `feature/agents-backend`
  and has not been merged or pushed to `main`.
- **What is collected (read-only SQLite `mode=ro` + JSON/JSONL tail + `/proc` liveness,
  no secrets read):**
  - **Hermes (`~/.hermes` + `profiles/*`):** gateway state/PID/RSS/OOM/version,
    per-platform connection and `needs_attention` errors, child processes from
    `spawn-ledger.json`, `ESTOP` pause sentinel/reason, multi-profile sessions/tokens/
    estimated cost/model usage, recent tool calls, cron jobs & executions, kanban task
    counts/tasks, and non-archived projects.
  - **Codex (`~/.codex`):** version, daemon PID liveness, threads, token totals,
    model breakdown, turn status counts, active goals, queue count, recent items.
  - **Copilot (`~/.copilot`):** sessions, live `inuse.<pid>` lock checks,
    `open-sessions-state.json` working flag, turns, checkpoints, usage events
    (tokens/duration/TTFT/model breakdown), and recent `events.jsonl` tail.
  - **Claude Code (`~/.claude`):** version, live `sessions/*.json` PIDs, recent
    project session metadata, titles, token usage, model breakdown, and activity.
  - **Antigravity (`~/.gemini/antigravity` + `antigravity-cli`):** IDE/CLI
    conversations, recent transcripts, model/tokens, tool-call counts, active status.
- **Registered commands:** `agents.refresh`, `agents.messages`, `agents.hermes.pause`,
  `agents.hermes.resume`, `agents.hermes.usage`, `agents.hermes.chat`,
  `agents.hermes.cancel`, `agents.hermes.cron`, `agents.hermes.kanban_list`.
- **Not yet tested live:** mutating Hermes CLI commands (`pause`, `resume`, `chat`,
  `cron` actions) were verified via mocked unit tests only; `app/lib/views/agent_view.dart`
  remains a placeholder until UI work begins.

## Not yet run as applications

- `server/main.py`, `server/base.py`
- `app/lib/core/pc.dart`, `app/lib/core/look.dart`, `app/lib/ui/kit.dart`
- `app/lib/main.dart` (shell, lifecycle, tabs)

## Next, in order

1. **PC modules:** run the hub in the foreground on the real PC and verify live topic
   publication and every registered command, including media player selection, audio
   controls, notifications, and wallpaper updates.
2. Verify formatting and analysis using the connected cloud toolchain, then render screens
   with sample data and polish them. Obtain a successful release APK before device testing.
3. **First install on the tablet.** Test pairing, state and media/audio controls, screen-off
   and resume, Wi-Fi loss, and PC suspend/reconnect.
4. `app/lib/views/agent_view.dart` is a placeholder; the real one is step 7.
5. Replace the template's `app/test/widget_test.dart` with real tests.
6. **`server/system.py`:** lock, suspend, workspaces, brightness, wallpaper picker.
   Suspend and power actions need a confirmation on the tablet.
7. **`server/agents.py` and Agent view:** Hermes chat, live tool activity, stop, approve/deny,
   scheduled jobs. The Hermes API server is currently turned off on the PC.
8. Start the hub automatically as a systemd user service.
9. Equaliser through EasyEffects (no presets exist yet).

## Known facts

- Wallpaper: `~/.cache/ambxst/wallpapers.json` key `currentWall`; theme: `~/.cache/ambxst/colors.json`.
- The notification daemon is `axctl`. Watch it, do not replace it.
- Tablet: 1920x1200, Unisoc T618, Android 14 at most on most units.
- The local Flutter launcher has printed `unionfs failed` for formatting, analysis, and
  the one release-build attempt; none of those results is verified as successful.

## Release V2 handoff (2027-01-02)

- `release/v2` contains the Hermes environment/key precedence fix, chat persistence and recovery work, media/connection fixes, and the wallpaper-first UI implementation.
- The PC-local Hermes API remains fail closed unless explicit approval support and loopback-only configuration are verified. Never run tablet chat through `hermes -z` or an auto-approve mode.
- Server verification: `python3 -m compileall -q server` passed. A full `cd server && python3 -m unittest discover -s tests -v` run completed 69 tests with 68 passing and one stale obsolete test failure. The remaining failure expects a remote config host to be accepted without a usable environment key, contrary to the release safety rule. The three explicit environment/key overlay tests pass, as do heartbeat and cron-aging regressions.
- Flutter verification: local SDK is Flutter 3.47.0 / Dart 3.13.0, below the app requirement Dart `^3.14.4`; `unionfs failed` is reported by the launcher and no compatible SDK was found, so `flutter analyze`, `flutter test`, layout screenshots and APK builds are unverified.
- Not run: rendered tablet layout checks, APK build, tablet installation and live pairing/media/Agent/notification/weak-Wi-Fi/suspend smoke tests. These remain owner/cloud-PC checks.
