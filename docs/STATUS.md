# Status

Update this file in the same commit as the work it describes.

## Works (checked)

- Cloud toolchain builds a release APK. Only the blank Flutter template has been built so far.
- Capturing desktop notifications with `busctl --user monitor`.
- Reading media, volume, sensors and the wallpaper path on the PC by hand.

## Written, never run

- `server/main.py`, `server/base.py`
- `app/lib/core/pc.dart`, `app/lib/core/look.dart`, `app/lib/ui/kit.dart`
- `cody/cody.py`

## Next, in order

1. **PC modules (Cody):** run `cody/jobs.json` to get media, audio, stats, notifications and
   wallpaper. Review each one, then run the hub on the PC and check every topic publishes.
2. **Compile the app core:** add `crypto`, `shared_preferences` and `wakelock_plus`. The template
   imports `package:material_ui/material_ui.dart`; the core files import
   `package:flutter/material.dart`. Pick one. Then make `flutter analyze` clean.
3. **App shell:** immersive landscape, dimmed wallpaper with cross-fade, top-right view switcher,
   calls to `Pc.pause()` / `Pc.resume()` on lifecycle changes, "PC asleep" state.
   The manifest needs the `INTERNET` permission for release builds.
4. **Pairing screen:** discover, `startPairing`, enter the 6-digit code shown on the PC.
5. **Main view**, then **Media view**.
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
