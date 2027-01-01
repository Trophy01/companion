# Release V2 final milestone design

**Status:** Approved
**Date:** 2027-01-02

## Goal

Finish a safe, wallpaper-forward V2 Companion release in one coherent feature
milestone, followed by one comprehensive verification cycle and one cloud-PC
APK build. Do not build an APK on this laptop.

## Branch and current work

- Use `release/v2` as the sole integration branch. It starts at local commit
  `175eb74` atop `integration/agents-ui` at `694ccf5`.
- Preserve the uncommitted Hermes API and app-level `ChatStore` work in the
  current release worktree. Audit and finish it; do not reset or discard it.
- The push of `175eb74` was previously blocked by DNS. Reconcile with the remote
  and push when GitHub is reachable. Do not merge the already included
  reliability/backend branches a second time.

## Scope and implementation order

1. Finish and review the current Agent chat work. Never use Hermes CLI
   auto-approval (`-z`) from the tablet. Verify the PC Hermes API contract for
   authenticated run submission, status, and explicit approval/deny. Keep its
   key only on the PC and require a loopback-bound server. If safe approval
   support cannot be verified or configured, fail closed and visibly disable
   tablet chat.
2. Preserve follow-up `session_id`. Keep the latest 20 finished jobs in the
   agents snapshot and reconcile events/snapshots in an app-level `ChatStore`
   by `job_id`. Status polling/publish failures must not cancel active chats;
   hub shutdown must cancel and await them.
3. Keep the existing Main fix for map-shaped agents data and representative
   snapshot test. Fix any remaining compile/test issues from review.
4. Fix reviewed media and connection behavior: correct play/pause state,
   separate transport availability from seeking capability, load album art on
   initial display, prevent stale volume replay after 10 seconds, ignore media
   position updates while seeking, age out old cron failures from attention
   status, and set client ping/server heartbeat to 10 seconds.
5. Implement the approved wallpaper-first Main/Media layout, centered media
   controls, playback-only rotating disc, and transient page title with no
   persistent tab pill. Improve Agent screen contrast, typography, and touch
   target sizes. Animate `AppTheme` without rebuilding the entire `MaterialApp`
   on each color-animation frame. Split Agent UI files only if this can be done
   without risking behavior or delaying the milestone.

Out of scope for this release: systemd auto-start, `server/system.py` controls,
device management, GitHub Actions, and signing-key infrastructure. Keep private
signing material out of Git. If the cloud APK is signed with a different key
from the installed copy, document whether reinstall requires uninstalling the
old app.

## Verification and release gate

- Write focused regression tests alongside changes. Avoid repeated full-suite
  runs and do not build intermediate APKs.
- After all features are integrated, run one comprehensive candidate sweep on
  the compatible cloud toolchain: Dart format, Flutter analyze/tests, all Python
  server tests, Python compile, and widget/layout checks at 1280x800 and
  1920x1200.
- Investigate and fix the reported `test_agents` stall; a stalled or terminated
  suite is not a pass.
- Batch-fix findings, then rerun the affected checks and full suites before
  building.
- If approval-capable Hermes API behavior cannot be validated on the PC, keep
  chat disabled and state that limitation explicitly.
- After the gate passes, build one release arm64 APK on the cloud PC and verify
  that the artifact exists. Do not build on this laptop.
- Install and smoke-test on the tablet: pairing, swipe navigation, notification
  history and new notifications, media/volume under weak Wi-Fi, tablet
  sleep/resume, and PC sleep/reconnect. Keep the hub manually started.
- Update `docs/STATUS.md` with verified results only. Clearly distinguish
  automated checks, cloud APK build, physical-device verification, and
  unverified behavior.
