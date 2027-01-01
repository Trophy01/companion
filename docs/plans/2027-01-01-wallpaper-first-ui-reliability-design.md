# Wallpaper-first UI and reliable controls

**Status:** Approved design
**Date:** 2027-01-01

## Goal

Polish Companion's tablet interface while keeping the wallpaper prominent, making
media controls easy to use, showing notification history, and making audio
controls more tolerant of a slow or temporarily interrupted Wi-Fi link. Keep the
work in one coherent milestone so the tablet needs only one final APK build.

## Approved design

### Main and media screens

- Use the wallpaper as the canvas with a dark gradient scrim for readability.
  Do not use live backdrop blur; the tablet GPU is a constraint.
- Replace Main's three-column card grid with two broad, mostly unboxed regions:
  a compact system summary grouping CPU, memory, network, temperature, battery,
  and agent status, plus a scrollable notification feed.
- Seed the feed with the latest 50 entries from `axctl notification list`; keep
  appending new notifications from the existing D-Bus monitor, with a combined
  maximum of 50. Show a few entries at once and allow scrolling through the rest.
- Keep the bottom media bar. Place track details and CD-style art on one side,
  transport controls at the visual center, and volume/output controls on the
  other side. Rotate the disc only while playback is active and stop it when
  paused.
- Make Media a wallpaper-forward player with a prominent disc, readable track
  details, progress, and transport controls. Put output and per-app audio
  settings behind one compact audio panel rather than separate cards.
- Keep the swipeable pages, remove the persistent tab pill, and briefly show the
  destination page name after a swipe. Use restrained transitions and avoid
  continuous wallpaper effects.

### Connection and command behavior

- Keep slider movement responsive locally. Coalesce master and per-app volume
  changes to at most about four intermediate updates per second; discard
  superseded intermediate values and always flush the final value on release.
  Serialize updates per slider with at most one latest pending value, so slow
  acknowledgements cannot create an unbounded command backlog.
- Reapply only the latest desired volume value after reconnection; setting a
  level is idempotent. Do not automatically retry play/pause, previous, or next,
  since the PC may already have received those non-idempotent commands.
- Increase client ping and server heartbeat intervals to about 30 seconds. Keep
  the existing reconnect backoff and last-known topic snapshots.
- Replace the raw “Lost connection to PC” snackbar with a dark, gentle
  “Check connection” drop-down on link trouble. Let it fade after recovery; if
  the PC remains unreachable, show “Reconnecting…” until the link returns.
  Preserve actual server command errors.
- The slow-Wi-Fi issue has not been reproduced in this workspace. The command
  coalescing and relaxed heartbeat target observed risks; verification must
  exercise delayed acknowledgements and disconnect/reconnect behavior rather
  than assume these are the only possible causes.

### Pairing and architecture

- When a user selects a discovered PC, start pairing automatically so the
  six-digit code is shown without a manual hub command.
- Preserve the current split: Flutter reads topics and sends commands through
  `Pc`; the Python hub owns notification history, live D-Bus monitoring, and
  audio operations. No wire-protocol changes or new dependencies are planned.
- Import notification history before publishing the initial snapshot. If
  history retrieval or parsing fails, log a clear warning and continue live
  monitoring; do not prevent the hub from starting.
- The hub remains manually started. Service installation/auto-start, the
  unfinished Agent implementation, and other system-control features are out of
  scope.

## Verification and release

- Add server tests for importing the latest 50 history entries, malformed or
  unavailable history, and new notifications arriving after startup.
- Add Flutter tests for slider coalescing, latest-value and release flushing,
  connection recovery/error messaging, and transient page titles.
- Render the redesigned views at the tablet's landscape resolution and check
  for overflow and legible text.
- Exercise delayed acknowledgements and a temporary disconnect/reconnect. On the
  tablet, verify pairing, swiping, playback animation, volume control, and
  notification updates while the hub runs on the PC.
- Run server tests first, then Flutter analysis/tests and one release APK build
  using the cloud toolchain. The local Flutter launcher previously failed with
  `unionfs failed`, so local Flutter results are not considered verification.
- Update `docs/STATUS.md` with the integrated results. Do not spend a separate
  APK build on an intermediate app state.
