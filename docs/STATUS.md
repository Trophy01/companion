# Status

Update this file in the same commit as the work it describes.

## Works (checked)

- Cloud toolchain builds a release APK. Only the blank Flutter template has been built so far.
- Capturing desktop notifications with `busctl --user monitor`.
- Reading media, volume, sensors and the wallpaper path on the PC by hand.

- App core passes `flutter analyze` (compiles; not yet run on a device).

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

## Current handoff (2027-01-01)

- Repaired the screen draft's duplicate Flutter/material imports, duplicate pairing type,
  `runCommand` argument mismatch, malformed `BoxDecoration`, bad palette access, invalid
  numeric/list typing, and other reported compile issues.
- Python compilation passes and Dart's formatter can parse the app sources. Full
  `flutter analyze` and APK build remain unverified: this workspace's Flutter launcher
  reports `unionfs failed`, and the read-only SDK cannot update its engine cache. The
  cloud toolchain and Hermes laptop session are not connected to this workspace.
- No APK has been produced or transferred from this workspace.

## Not yet run as applications

- `server/main.py`, `server/base.py`
- `app/lib/core/pc.dart`, `app/lib/core/look.dart`, `app/lib/ui/kit.dart`
- `app/lib/main.dart` (shell, lifecycle, tabs)

## Next, in order

1. **PC modules:** run the hub on the real PC and verify live topic publication and every
   registered command, including media player selection, audio controls, notifications,
   and wallpaper updates.
2. **Screens (Cody):** `python3 cody/cody.py cody/jobs_ui.json app/lib/views` writes the pairing,
   media bar, main and media screens. Review, then `flutter analyze` and build in the cloud.
3. `app/lib/views/agent_view.dart` is a placeholder; the real one is step 8.
4. Replace the template's `app/test/widget_test.dart` with real tests.
5. Render the screens with sample data and polish them.
6. **First install on the tablet.** Test with each screen off, Wi-Fi off, and the laptop suspended.
7. **`server/system.py`:** lock, suspend, workspaces, brightness, wallpaper picker.
   Suspend and power actions need a confirmation on the tablet.
8. **`server/agents.py` and Agent view:** Hermes chat, live tool activity, stop, approve/deny,
   scheduled jobs. The Hermes API server is currently turned off on the PC.
9. Start the hub automatically as a systemd user service.
10. Equaliser through EasyEffects (no presets exist yet).

## Known facts

- Wallpaper: `~/.cache/ambxst/wallpapers.json` key `currentWall`; theme: `~/.cache/ambxst/colors.json`.
- The notification daemon is `axctl`. Watch it, do not replace it.
- Tablet: 1920x1200, Unisoc T618, Android 14 at most on most units.
- The PC's own Flutter launcher fails with `unionfs failed`. Build in the cloud instead.
