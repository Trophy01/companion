# Companion First Usable Slice Implementation Plan

> **For Copilot:** REQUIRED SKILL: Use executing-plans to implement this plan task-by-task.

**Goal:** Make the existing Python hub start reliably and make the tablet’s existing pairing, state, and media/audio controls agree with the hub protocol.

**Architecture:** Keep the Flutter client as the sole owner of its pinned-TLS/WebSocket connection and the Python hub as the LAN-only source of full topic snapshots and validated commands. Repair the current modules and their protocol contracts; leave System controls and Hermes Agent support out of this first working slice.

**Tech Stack:** Python 3.11, asyncio, aiohttp, Python `unittest`/`unittest.mock`, Dart 3, Flutter, Android arm64 release APK.

---

## Milestones and build policy

- **Server milestone:** server tests and module startup checks pass; update `docs/STATUS.md` and commit once.
- **Tablet integration milestone:** Flutter callers match registered hub commands; format/analyze and protocol tests pass; update `docs/STATUS.md` and commit once.
- **Release checkpoint:** attempt one release APK build after integration. Do not build an APK after individual module fixes. Record the result and remaining physical-device checks in `docs/STATUS.md`.
- Do not push commits, install the APK, or leave the hub running as a background service.

## Task 1: Establish server tests and repair stats startup blockers

**Files:**
- Create: `server/tests/__init__.py`
- Create: `server/tests/test_hub.py`
- Create: `server/tests/test_stats.py`
- Modify: `server/stats.py`

**Step 1: Add a hub module-loading regression test**

Create a `unittest` test that loads `Hub` from `main`, calls `Hub.load()`, and asserts the five implemented modules (`media`, `audio`, `stats`, `notifications`, `wallpaper`) load. Missing `system` and `agents` modules are expected to remain absent without stopping the hub.

**Step 2: Run the test to confirm the startup failure**

Run from the repository root:

```bash
cd server && python3 -m unittest tests.test_hub -v
```

Expected initially: import fails with the existing `SyntaxError` in `stats.py`.

**Step 3: Add focused stats behavior tests**

Test CPU utilization across two `/proc/stat` samples, per-core parsing, and network rate initialization/change handling with mocked reads and a controlled monotonic clock. Assert first-sample rates are zero and subsequent rates are nonnegative numeric values.

**Step 4: Repair stats parsing and state initialization**

In `server/stats.py`, fix the malformed fan-file `open`, import `asyncio` at module scope, initialize CPU/core samples in `Stats.__init__`, parse `/proc/stat` counters as integers before summing, update samples on each valid reading, and parse the default-route metric according to `/proc/net/route`. Preserve `None` for unavailable optional sensors and disks rather than crashing the polling task.

**Step 5: Run the targeted server tests**

Run:

```bash
cd server && python3 -m unittest tests.test_hub tests.test_stats -v
python3 -m compileall -q .
```

Expected: both test modules pass and compilation emits no errors.

## Task 2: Make server commands match the existing controls

**Files:**
- Create: `server/tests/test_command_contract.py`
- Modify: `server/media.py`
- Modify: `server/audio.py`
- Modify: `server/notifications.py`
- Modify: `server/wallpaper.py`

**Step 1: Add a cross-language command-contract test**

Load the registered commands from the implemented modules and extract literal `runCommand(context, '…')` names from `app/lib`. Assert every command called by the shipped views is registered by the hub.

**Step 2: Run the contract test and record the current mismatch**

Run:

```bash
cd server && python3 -m unittest tests.test_command_contract -v
```

Expected initially: fail for the audio/notification command registrations and the media-player chooser.

**Step 3: Correct media command registration and player selection**

Keep the current UI command name `media.player`; register it on `Media`, validate that the selected player is a current player, and make the selected player the active player until it disappears. Preserve fallback selection when no explicit active player remains. Reject booleans, non-numeric values, NaN/infinity, and negative seek positions.

**Step 4: Correct audio command registration and argument validation**

Register the fully qualified `audio.*` names already used by the app. Validate volume as a non-boolean integer from 0 through 100, mute as a boolean, output names against current outputs, and app IDs as non-boolean integers among current sink inputs.

**Step 5: Register notification commands and protect monitor lifecycle**

Register `notifications.dismiss`, `notifications.clear`, and `notifications.mark_read`; reject boolean/non-integer IDs; publish an initial snapshot; tolerate malformed hint values; and ensure monitor shutdown does not mask cancellation. Keep newest-first ordering, the 50-item limit, transient filtering, and unread semantics.

**Step 6: Add wallpaper file-change coverage**

Test that a change to the current wallpaper file’s modification time/size produces a changed snapshot version even when its path is unchanged. Track the relevant file metadata during polling and publish only when the snapshot changes.

**Step 7: Run server regression tests**

Run:

```bash
cd server && python3 -m unittest discover -s tests -v
python3 -m compileall -q .
```

Expected: all tests pass and all server modules compile.

**Step 8: Document and commit the server milestone**

Update `docs/STATUS.md` with the server fixes, exact test commands/results, what remains unrun on the real PC, and that no service has been installed or left running. Commit the tests, server changes, and status update together.

## Task 3: Verify tablet/server integration without repeated APK builds

**Files:**
- Modify only if needed: `app/lib/core/pc.dart`
- Modify only if needed: `app/lib/views/media_view.dart`
- Modify only if needed: `app/lib/views/media_bar.dart`
- Modify: `README.md`
- Modify: `docs/STATUS.md`

**Step 1: Review command strings against registered server commands**

Run the command-contract test from Task 2 and inspect any failure before editing the client. Keep command names and argument shapes consistent with the server; do not duplicate socket logic outside `pc.dart`.

**Step 2: Run Dart formatting and static analysis**

From `app/`, run:

```bash
dart format --output=none --set-exit-if-changed lib
flutter analyze --no-pub
```

Expected: formatting check and static analysis pass. If a local Flutter launcher/toolchain failure blocks either command, record its exact output and do not claim the app passed analysis.

**Step 3: Document manual hub startup and prerequisites**

Add concise README instructions for running the hub in the foreground on the target Arch PC, required Python dependency and PC utilities, expected TCP/UDP ports, and how to stop it. State explicitly that systemd auto-start is not included yet.

**Step 4: Update status and commit tablet integration**

Record server and Dart checks, unresolved cloud/device-only checks, and the next roadmap item in `docs/STATUS.md`. Commit coherent tablet/documentation changes together.

## Task 4: One release APK checkpoint

**Files:**
- Modify: `docs/STATUS.md`

**Step 1: Run the release build once**

From `app/`, run the documented arm64 release build:

```bash
flutter build apk --release --target-platform android-arm64
```

Expected: exit code 0 and APK at `app/build/app/outputs/flutter-apk/app-release.apk`. If this environment’s Flutter launcher or SDK cache prevents the build, record the exact error and do not retry alternate builds here.

**Step 2: Record the build and device-test state**

Update `docs/STATUS.md` with the actual APK result, artifact path if produced, and explicitly unverified physical checks: pairing on the home Wi-Fi, state updates, media/audio controls, screen-off/resume, Wi-Fi loss, and PC suspend/reconnect.

**Step 3: Commit the release-checkpoint status**

Commit the status update without committing generated APKs or machine-specific pairing data.
