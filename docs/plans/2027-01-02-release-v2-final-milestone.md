# Release V2 Final Milestone Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Complete the safe Agent experience and wallpaper-first tablet UI on `release/v2`, run one integrated release-candidate verification cycle, and produce one APK on the cloud PC.

**Architecture:** Continue on the single `release/v2` branch from `integration/agents-ui`, preserving the existing uncommitted chat work. Keep Flutter connected through the existing `Pc` topic/command layer and keep the Python hub authoritative for Hermes jobs, approvals, and finished-job recovery. Verify all features before the comprehensive test pass; do not build intermediate APKs.

**Tech Stack:** Flutter/Dart, `flutter_test`, Python `unittest`, aiohttp WebSocket hub, Hermes PC-local API (only if its approval contract is verified).

---

## Working rules and baseline

- Work only in `/home/trophy/companion/.worktrees/release-v2` on `release/v2`.
- The known base is local commit `175eb74`, based on `integration/agents-ui`
  `694ccf5`. The prompt-2 changes are currently uncommitted in:
  `server/agent_providers/hermes.py`, `server/agents.py`,
  `server/tests/test_agents.py`, `app/lib/main.dart`,
  `app/lib/views/agent_view.dart`, `app/test/agent_view_test.dart`, plus
  untracked `app/lib/core/chat_store.dart` and `app/test/chat_store_test.dart`.
- Preserve this work. Do not reset, clean, cherry-pick already included feature
  branches, or overwrite the user's/agent's edits.
- The push of `175eb74` previously failed because GitHub DNS was unavailable.
  Check remote state and push `release/v2` once connectivity is available.
- Do not build an APK on this laptop. Do not expose or log API keys, notification
  contents, or other local agent data.
- Write focused tests before behavior changes and run those focused tests during
  development. Avoid repeating full suites. Run one comprehensive full sweep
  only after features are integrated; batch-fix failures and rerun the affected
  checks plus the full suites before the single APK build.
- A stopped/stalled test command is not a pass. Diagnose the existing
  `test_agents` stall instead of omitting that suite.
- Keep out of scope for this release: systemd auto-start, `server/system.py`,
  paired-device management, GitHub Actions, and signing-key infrastructure.

### Task 1: Audit and finish fail-closed Hermes API integration

**Files:**
- Modify: `server/agent_providers/hermes.py`
- Modify: `server/agents.py`
- Test: `server/tests/test_agents.py`

**Step 1: Inspect the current uncommitted chat diff and establish the API contract**

Read the current implementation in the two server files and inspect the actual
Hermes API documentation/source available on the target PC or installed Hermes
package. Confirm exact authenticated request paths and response shapes for:
capability discovery, run submission, run status, stop/cancel, pending approval
listing, and approve/deny. Confirm the capability means approvals are enforced
by the server and not automatically accepted.

Do not print secrets. Do not infer the contract from the current client code.

**Step 2: Write tests for unverified and unsafe API behavior**

Add tests proving:
- Missing configuration, remote bind address, missing key, unavailable API, or
  missing approval capability causes chat to be disabled and submissions to be
  rejected with a clear non-secret error.
- No tablet chat path invokes Hermes CLI with `-z` or any auto-approval option.
- A server status that does not prove explicit pending-control approval remains
  disabled.

**Step 3: Run the focused tests and verify the expected failure**

Run from `server/`:

```bash
python3 -m unittest tests.test_agents -v
```

Expected: new tests fail against any currently assumed/unverified API behavior.
If the test module itself hangs, isolate and diagnose the specific blocking test
with a named test selector before changing production code.

**Step 4: Implement only the verified API contract**

Use the authenticated PC-local API only if Step 1 verified its approval
semantics. Load its key from PC-local configuration/environment, require a
loopback bind, and fail closed on every unsupported or uncertain capability.
Do not add an HTTP endpoint or response shape based on guesswork. Preserve
explicit approval/deny commands bound to the exact run/control identity. If the
installed Hermes API cannot be verified or configured, disable tablet chat
visibly and leave CLI chat unavailable to the tablet.

**Step 5: Run focused API tests and commit**

Run the new focused tests and the directly related existing tests. Commit only
the server/API safety changes and tests:

```bash
git add server/agent_providers/hermes.py server/agents.py server/tests/test_agents.py
git commit -m "fix: fail closed on unverified Hermes approval API"
```

If chat is safely disabled because the API cannot be verified, record that
limitation in `docs/STATUS.md`; do not block the rest of the V2 UI on enabling
chat.

### Task 2: Persist chat state, recover finished jobs, and harden lifecycle

**Files:**
- Modify: `server/agents.py`
- Modify: `server/tests/test_agents.py`
- Create/modify: `app/lib/core/chat_store.dart`
- Modify: `app/lib/main.dart`
- Modify: `app/lib/views/agent_view.dart`
- Create/modify: `app/test/chat_store_test.dart`
- Modify: `app/test/agent_view_test.dart`

**Step 1: Add server tests for finished-job recovery and session continuity**

Test that:
- The agents snapshot carries at most 20 finished Hermes jobs, newest first,
  with `job_id`, terminal status/result, prompt preview, profile, and
  `session_id`.
- Repeated completion updates upsert by `job_id`, rather than duplicating.
- A follow-up submission passes the previous `session_id` and returns the
  resulting session ID to the client.
- Completion is recorded even if event publication fails.

**Step 2: Add server tests for polling errors and shutdown**

Test that transient collector or snapshot-publish failures do not cancel active
jobs. Test that explicit hub/module shutdown cancels and awaits every active job,
stops remote runs where supported, and cleans task/job maps even if cancellation
or process termination raises.

**Step 3: Run only the focused server tests and implement the minimal fixes**

Run the named new tests and relevant existing chat tests. Preserve concurrency
limits and bounded finished-job history. Do not move all polling work to a
blocking or unbounded worker pool. Catch errors at the polling boundary; only
shutdown may cancel and await job tasks.

**Step 4: Test the app-level `ChatStore`**

Test that the store:
- Exists above the `PageView` lifetime and remains active while `AgentView` is
  disposed/recreated during page navigation.
- Consumes result events and topic snapshots.
- Upserts by `job_id`, so an event followed by snapshot recovery does not
  duplicate a result.
- Recovers the last 20 terminal jobs and active jobs from snapshots after
  reconnect.
- Cancels its event subscription on app shutdown.

**Step 5: Integrate Agent chat with the shared store**

Use the root-owned store from `main.dart` in `AgentView`; retain dependency
injection for widget tests. On submit, add a running local entry and preserve
the returned `session_id` for subsequent chat prompts. Display disabled-chat
reason and pending approval actions only when the verified API says approval is
available. Never show an enabled composer when chat is fail-closed.

**Step 6: Run focused tests and commit**

Run only the changed Python and Dart test selectors. Do not run full suites yet.
Commit:

```bash
git add server/agents.py server/tests/test_agents.py app/lib/core/chat_store.dart app/lib/main.dart app/lib/views/agent_view.dart app/test/chat_store_test.dart app/test/agent_view_test.dart
git commit -m "feat: recover Hermes chat state across reconnects"
```

### Task 3: Correct media and connection edge cases

**Files:**
- Modify: `app/lib/core/pc.dart`
- Modify: `app/lib/core/volume_command_queue.dart`
- Modify: `app/lib/views/media_bar.dart`
- Modify: `app/lib/views/media_view.dart`
- Modify: `server/main.py`
- Modify: `server/agent_providers/hermes.py`
- Test: `app/test/volume_command_queue_test.dart`
- Test: `app/test/volume_slider_reconnect_test.dart`
- Test: new focused media/widget tests
- Test: `server/tests/test_hub.py` and relevant Hermes provider tests

**Step 1: Add regression tests for playback, seek, and album-art loading**

Test that play/pause reflects the active player's status; previous/play/next
depend on player availability, not `can_seek`; seeking remains disabled when
`can_seek` is false; album art requests begin when the widget is first mounted;
and incoming media-position updates do not overwrite a seek drag in progress.

**Step 2: Add regression tests for stale offline volume and 10-second heartbeats**

Test that an explicitly released volume value may be buffered offline but is
discarded if older than 10 seconds when reconnection occurs. Preserve the
interrupted-drag rule: do not send a stale interrupted gesture, and allow a
fresh gesture even before the next topic update when current design permits.
Assert both the Flutter ping interval and aiohttp heartbeat are 10 seconds.

**Step 3: Add a focused test for cron attention aging**

Use representative Hermes cron history to prove old failures no longer
contribute to `needs_attention` after 24 hours, while recent failures and
failures after the last success remain visible according to available
timestamps. Treat missing/invalid timestamps safely without inventing a
recent failure.

**Step 4: Run focused tests and implement each minimal fix**

Run only the new targeted tests for each changed behavior. Keep the 10-second
interval consistent on both client and server, retain reconnect backoff, and
do not introduce retries for non-idempotent media commands.

**Step 5: Commit media and connection fixes**

```bash
git add app/lib/core/pc.dart app/lib/core/volume_command_queue.dart app/lib/views/media_bar.dart app/lib/views/media_view.dart server/main.py server/agent_providers/hermes.py app/test server/tests
git commit -m "fix: harden media controls and reconnect behavior"
```

### Task 4: Implement the wallpaper-first screen design

**Files:**
- Modify: `app/lib/views/main_view.dart`
- Modify: `app/lib/views/media_bar.dart`
- Modify: `app/lib/views/media_view.dart`
- Modify: `app/lib/views/agent_view.dart`
- Modify: `app/lib/main.dart`
- Create/modify: `app/test/main_view_test.dart`
- Create/modify: `app/test/media_view_test.dart`
- Create/modify: app shell/navigation widget tests

**Step 1: Add landscape-size layout tests**

Create widget tests with representative stats, notification, media, audio, and
actual map-shaped agents topic data. Set the test viewport to 1280x800 and
1920x1200. Assert screens build without exceptions/overflow and display readable
system/agent/notification information. Do not rely only on synthetic data that
differs from `server/agents.py`.

**Step 2: Add interaction tests for disc and swipe navigation**

Assert the disc rotates while playing and stops while paused; transport controls
remain centered; a page change displays a transient destination title and then
hides it; and no persistent tab pill remains.

**Step 3: Replace Main's card grid**

Use the wallpaper as the canvas with the existing dark scrim and no live
backdrop blur. Replace the three-column cards with a compact, labeled system
summary and a broad scrollable notification region. Include agent summary from
the real map-shaped topic; use provider `label`, and classify `running`/`active`
as active. Keep latest notification clear/dismiss behavior.

**Step 4: Redesign bottom media bar and Media view**

Arrange track details/art on one side, transport controls at the visual center,
and volume/output controls on the other. Make album art a CD-like disc and
rotate only while playback is active. On Media, enlarge the disc, center the
track controls, and put outputs/per-app audio controls in one compact panel.
Use 48px touch targets and at least 14px text for primary Agent controls.

**Step 5: Remove persistent tabs and complete polish**

Remove `_Tabs`; preserve horizontal `PageView` swiping and briefly show the
settled destination page name. Correct Agent contrast by using the existing
faint color without reapplying alpha. Animate the palette through `AppTheme`
without rebuilding `MaterialApp` on every animation frame. Keep the Agent view
split limited to what is needed for correctness; avoid an unrelated 1,368-line
refactor if it delays a working release.

**Step 6: Run focused widget tests and commit**

Run only the new layout/navigation/media widget tests while developing. Format
changed Dart files with the compatible cloud toolchain. Commit:

```bash
git add app/lib/main.dart app/lib/views/main_view.dart app/lib/views/media_bar.dart app/lib/views/media_view.dart app/lib/views/agent_view.dart app/test
git commit -m "feat: deliver wallpaper-first tablet interface"
```

### Task 5: Run one integrated release-candidate test sweep

**Files:**
- Modify if necessary: files identified by failures
- Modify: `docs/STATUS.md` after verification results are known

**Step 1: Confirm candidate branch and working tree**

Check `git status`, commit list, and remote tracking. Ensure all implementation
work is committed on `release/v2`; push it if network access is available.
Preserve any unexpected local changes and resolve their ownership before
staging.

**Step 2: Run the full Python suite once**

From `server/`:

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall -q .
```

Expected: complete exit, no hangs, all tests pass, compilation passes. If
`test_agents` stalls, capture the exact last test/output, isolate it with a
single-test invocation, and fix its root cause. Do not mark a killed or timed
out run as passed.

**Step 3: Run all Flutter checks in a compatible cloud toolchain**

From `app/`:

```bash
dart format --output=none --set-exit-if-changed lib test
flutter analyze --no-pub
flutter test
```

Expected: formatting clean, analyzer clean, and every test passes. The local
Flutter 3.47/Dart 3.13 environment previously emitted `unionfs failed` and
cannot satisfy the app's Dart `^3.14.4` requirement; do not treat local
launcher exit status as verification.

**Step 4: Render both target sizes**

Run the approved widget/screenshot harness at 1280x800 and 1920x1200. Verify no
overflow, clipping, unusably small text, gauge overflow, or empty media layout.
Inspect Main, Media, Agent, pairing, connection notice, and dialog layouts.

**Step 5: Batch-fix findings, then rerun the full suites**

Collect all failures from the integrated pass, fix related root causes in a
single coherent patch, and add regressions. Rerun the affected focused checks
and then repeat the full Python and Flutter suites plus both size renders.
Proceed only when every required command completes successfully.

**Step 6: Commit fixes and verified status**

Record only checks that actually completed and passed in `docs/STATUS.md`;
distinguish automated tests, API availability, cloud APK, and physical-device
results. Commit the code fixes and status note with an accurate summary.

### Task 6: Build one cloud APK and verify on the tablet

**Files:**
- Modify: `docs/STATUS.md` after build/device results

**Step 1: Confirm signing/install path on cloud PC**

Before building, check whether the cloud PC's existing debug signing key can
update the installed APK. Do not copy a signing key into the repository. If the
signature does not match, plan an uninstall/reinstall unless the user separately
approves secure signing-key setup.

**Step 2: Build exactly one release APK**

On the cloud PC, after Task 5 is green:

```bash
flutter build apk --release --target-platform android-arm64
```

Expected: success and a non-empty
`app/build/app/outputs/flutter-apk/app-release.apk`. No laptop APK build and no
intermediate build.

**Step 3: Install and perform the tablet smoke pass**

With the hub manually started on the PC, verify:
- pairing code starts automatically after selecting the PC;
- swipe navigation, transient titles, and layout at tablet resolution;
- notification history (latest 50) and new incoming notifications;
- Agent screen state, and chat only if the PC API's approval behavior was
  verified; otherwise confirm chat is visibly disabled;
- CD rotation/paused state, seek, play/pause, output selection, and volume;
- weak-Wi-Fi audio response and reconnect;
- tablet screen off/resume and PC sleep/reconnect with 10-second keepalives.

Do not claim real-PC/API behavior as verified from mocks.

**Step 4: Record the release outcome**

Update `docs/STATUS.md` with APK path/build result, install/signing outcome,
device checks passed/failed, and any remaining limitations. Commit the handoff.

```bash
git add docs/STATUS.md
git commit -m "docs: record release v2 verification"
```
