# Wallpaper-first UI and reliable controls Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Deliver a wallpaper-forward tablet UI, notification history, and reliable audio controls over slow or temporarily interrupted Wi-Fi in one app milestone.

**Architecture:** Keep the existing Flutter-to-`Pc` command/topic path and Python hub modules. Hydrate notification state in the hub, coalesce idempotent volume writes in the app, relax WebSocket keepalives, and redesign the existing dashboard/media/page shell without adding dependencies or changing the wire protocol.

**Tech Stack:** Flutter/Dart, `flutter_test`, Python `unittest`, aiohttp WebSocket hub.

---

### Task 1: Hydrate notification history

**Files:**
- Create: `server/tests/test_notifications_history.py`
- Modify: `server/notifications.py`

**Step 1: Write failing notification-history tests**

Add async tests using `unittest.IsolatedAsyncioTestCase` and `unittest.mock.patch`:
- Given more than 50 valid `axctl notification list` entries, the initial
  snapshot contains only the newest 50, ordered newest first, with normalized
  `app`, `title`, `body`, `urgency`, and Unix-second `time` fields.
- A new D-Bus notification is appended to the seeded history and the combined
  list remains capped at 50 with unique client-side IDs.
- Invalid JSON/fields or a `CommandError` from `axctl` logs a warning, publishes
  an empty initial history, and still starts the live D-Bus monitor.

Mock `notifications.sh` and `asyncio.create_subprocess_exec`; use a fake
`busctl` stream that ends after a known message. Do not include real notification
contents in test fixtures.

**Step 2: Run the tests and verify the expected failure**

Run from `server/`:

```bash
python3 -m unittest discover -s tests -p test_notifications_history.py -v
```

Expected: FAIL because notification history is not loaded before the initial
snapshot.

**Step 3: Implement history loading**

In `server/notifications.py`, load `axctl notification list` before publishing
the initial snapshot. Normalize valid entries, assign IDs from the module's
local counter, retain only the newest 50, and continue the existing monitor.
Catch only expected command/parse failures, log a warning, and continue live
monitoring.

**Step 4: Run the focused and full server tests**

Run the focused command above, then:

```bash
python3 -m unittest discover -s tests -v
```

Expected: all tests pass, including the existing 24 server tests.

**Step 5: Commit**

```bash
git add server/notifications.py server/tests/test_notifications_history.py
git commit -m "feat: hydrate recent notification history"
```

### Task 2: Start pairing when a PC is selected

**Files:**
- Create: `app/test/pairing_view_test.dart`
- Modify: `app/lib/views/pairing_view.dart`

**Step 1: Write a failing widget test**

Build `PairingView` with injected discovery and pairing callbacks, wrapped in
`MaterialApp`, `AppTheme`, and `SceneScope`. Return one `FoundPc`, tap its row,
and assert the pairing callback receives that PC once. Also test that a failed
pair-start displays the error and lets the user return to PC selection.

**Step 2: Run the test and verify the expected failure**

Run from `app/`:

```bash
flutter test test/pairing_view_test.dart
```

Expected: FAIL because selecting a PC currently only selects it and does not
call `Pc.startPairing`.

**Step 3: Implement automatic pair start**

Call `Pc.instance.startPairing(pc)` as soon as a discovered PC is selected.
Keep the code-entry view disabled while the request is in progress; surface
pair-start errors in the pairing view and let the user return to PC selection
to retry without requiring a manual hub command. Keep the callbacks injectable
for the focused widget test.

**Step 4: Run the pairing test and app analysis**

Run `flutter test test/pairing_view_test.dart`, then `flutter analyze --no-pub`.

Expected: test passes and analysis reports no issues.

**Step 5: Commit**

```bash
git add app/lib/views/pairing_view.dart app/test/pairing_view_test.dart
git commit -m "fix: start pairing when selecting a PC"
```

### Task 3: Coalesce volume slider commands

**Files:**
- Create: `app/lib/core/volume_command_queue.dart`
- Create: `app/test/volume_command_queue_test.dart`
- Modify: `app/lib/views/media_bar.dart`
- Modify: `app/lib/views/media_view.dart`

**Step 1: Write failing queue tests**

Cover these observable behaviors:
- Rapid changes retain only the latest unsent value and send no more than one
  intermediate update per 250 ms.
- Only one send is in flight; while it awaits an acknowledgement, newer values
  replace the single pending value rather than forming a backlog.
- Releasing always flushes the exact final value.
- If disconnected, retain only the released value and send it after reconnect.
- Disposing the slider cancels timers and sends no stale update.

Drive timers with Flutter test time; keep the sender callback async so a
`Completer<void>` can model a delayed acknowledgement without a network.

**Step 2: Run the tests and verify the expected failure**

Run from `app/`:

```bash
flutter test test/volume_command_queue_test.dart
```

Expected: FAIL because there is no coalescing queue yet.

**Step 3: Implement the queue and wire all volume sliders**

Implement a small queue with a 250 ms cadence, a single in-flight send, one
latest pending value, a release flush, and a connected-state update. Connect
master and per-app sliders to it while preserving immediate local thumb
movement. Do not add a dependency or automatically retry media transport
commands.

**Step 4: Run focused app tests and analysis**

Run `flutter test test/volume_command_queue_test.dart` and
`flutter analyze --no-pub`.

Expected: queue tests pass and analysis reports no issues.

**Step 5: Commit**

```bash
git add app/lib/core/volume_command_queue.dart app/test/volume_command_queue_test.dart app/lib/views/media_bar.dart app/lib/views/media_view.dart
git commit -m "fix: coalesce volume slider commands"
```

### Task 4: Relax keepalives and improve connection feedback

**Files:**
- Create: `app/lib/ui/connection_notice.dart`
- Create: `app/test/connection_notice_test.dart`
- Modify: `app/lib/core/pc.dart`
- Modify: `app/lib/main.dart`
- Modify: `app/lib/ui/kit.dart`
- Modify: `server/main.py`

**Step 1: Write failing connection-feedback tests**

Test that a link interruption shows a dark “Check connection” notice, recovery
fades it away, a continuing outage shows “Reconnecting…”, and a real server
command error remains visible. Inject observable connection state so the tests
do not depend on a real WebSocket.

**Step 2: Run the test and verify the expected failure**

Run from `app/`:

```bash
flutter test test/connection_notice_test.dart
```

Expected: FAIL because the app currently uses the persistent link badge and a
generic snackbar for all `PcException`s.

**Step 3: Implement the notice and keepalive changes**

Set the Flutter ping interval and aiohttp heartbeat to 30 seconds; retain the
existing reconnect backoff. Replace the prominent persistent host text with a
small connection affordance and transient notice. Route link-loss messages to
that notice, while preserving actual command errors and the retry behavior in
`Pc`.

**Step 4: Verify connection feedback and server behavior**

Run `flutter test test/connection_notice_test.dart`,
`flutter analyze --no-pub`, then from `server/`:

```bash
python3 -m unittest discover -s tests -v
```

Expected: focused UI tests and all server tests pass.

**Step 5: Commit**

```bash
git add app/lib/core/pc.dart app/lib/main.dart app/lib/ui/kit.dart app/lib/ui/connection_notice.dart app/test/connection_notice_test.dart server/main.py
git commit -m "fix: tolerate slower companion links"
```

### Task 5: Redesign dashboard, media, and swipe navigation

**Files:**
- Create: `app/test/main_view_test.dart`
- Create: `app/test/media_view_test.dart`
- Modify: `app/lib/views/main_view.dart`
- Modify: `app/lib/views/media_bar.dart`
- Modify: `app/lib/views/media_view.dart`
- Modify: `app/lib/main.dart`

**Step 1: Write failing landscape layout and navigation tests**

Use a shared test harness with `AppTheme` and `SceneScope`, set tablet dimensions
to 1920x1200, and provide representative topic data. Assert no render overflow,
the Main screen exposes readable system and notification regions, media controls
are centered, the page title appears after a swipe, and no persistent tab pill
remains. Assert the disc rotates while playing and stays still while paused.

**Step 2: Run the tests and verify the expected failure**

Run from `app/`:

```bash
flutter test test/main_view_test.dart test/media_view_test.dart
```

Expected: FAIL on the existing card layout, persistent tabs, and missing page
title behavior.

**Step 3: Implement the approved visual design**

Replace Main's card grid with the two wallpaper-forward regions; retain the
existing notification clear/dismiss actions. Rework the media bar into left
track details, centered transport controls, and right-side audio controls.
Render circular album art as a disc that rotates only while the player status is
`Playing`. Rebuild Media around the disc and track controls, with output and
per-app settings in one compact panel. Remove `_Tabs`; show a short animated
destination label when `PageView` settles on a different page. Keep existing
theme colors, gradient contrast, and pre-blurred wallpaper constraint.

**Step 4: Run layout tests, format, and analysis**

Run the two focused Flutter tests, then:

```bash
dart format --output=none --set-exit-if-changed lib test
flutter analyze --no-pub
```

Expected: no layout overflow, format check clean, and no analyzer issues.

**Step 5: Commit**

```bash
git add app/lib/main.dart app/lib/views/main_view.dart app/lib/views/media_bar.dart app/lib/views/media_view.dart app/test/main_view_test.dart app/test/media_view_test.dart
git commit -m "feat: redesign wallpaper-first tablet screens"
```

### Task 6: Integrated verification and milestone handoff

**Files:**
- Modify: `docs/STATUS.md`

**Step 1: Run all server tests and compilation**

From `server/`, run:

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall -q .
```

Expected: all tests pass and Python compilation succeeds.

**Step 2: Run full Flutter verification in the cloud toolchain**

From `app/`, run:

```bash
dart format --output=none --set-exit-if-changed lib test
flutter analyze --no-pub
flutter test
```

Expected: formatting, analysis, and all app tests pass. Do not interpret the
local `unionfs failed` launcher result as success.

**Step 3: Build one release APK**

After all app changes and tests are integrated, run once in the cloud toolchain:

```bash
flutter build apk --release --target-platform android-arm64
```

Expected: `build/app/outputs/flutter-apk/app-release.apk` exists and the command
exits successfully.

**Step 4: Verify on the PC and tablet**

Start the hub manually on the PC and install the single APK. Check automatic
pairing, Main/Media/Agent swipes and transient labels, layout at tablet
resolution, rotating/stopped disc behavior, the latest 50 plus new
notifications, and volume changes during delayed acknowledgements and a
temporary Wi-Fi disconnect/reconnect. Confirm play/pause and skip commands are
not duplicated after reconnect.

**Step 5: Record verified results**

Update `docs/STATUS.md` with the server, Flutter, APK, and physical-device
results. Mark any unavailable test as unverified rather than passed.

**Step 6: Commit the milestone handoff**

```bash
git add docs/STATUS.md
git commit -m "docs: record wallpaper-first UI milestone"
```
