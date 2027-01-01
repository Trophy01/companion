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

1. **PC modules (Cody):** first versions come from `cody/jobs.json`. The first `media.py` and
   `audio.py` had real bugs; `python3 cody/cody.py cody/jobs_fix.json server` sends the review notes
   back. Review stats, notifications and wallpaper the same way, then run the hub on the PC and check
   that every topic publishes and every command works.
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
