# Release V2 Verification

Date: 2027-01-02

## Server

Commands run:

- `python3 -m compileall -q server` — passed.
- `cd server && python3 -m unittest discover -s tests -v` — 69 tests ran; 68 passed and 1 failed.

The failure is `test_env_host_port_only_overlay_when_env_key_is_usable`, an obsolete combined-case test that incorrectly expects a remote `0.0.0.0` config host to be accepted with no environment key. This conflicts with the release safety rule: weak/missing environment key plus remote config host must fail closed. The three explicit Fix A tests pass:

- `test_weak_env_key_does_not_overlay_remote_config_host`
- `test_usable_env_key_overlays_config_host_port_and_key`
- `test_config_key_fallback_uses_config_host_and_port`

Additional passing server checks:

- `test_websocket_heartbeat_is_ten_seconds`
- `test_cron_attention_ages_failures_and_respects_last_success`
- Agents chat recovery, session continuity, bounded finished jobs, publish-error isolation, approval identity, concurrency and shutdown tests.

## Flutter

The local SDK is Flutter 3.47.0 / Dart 3.13.0. The app requires Dart `^3.14.4`, so the compatible-toolchain check could not produce a valid test run.

Commands attempted:

- `flutter --version` — launcher returned `unionfs failed`.
- `/opt/flutter/bin/flutter --version` — Flutter 3.47.0, Dart 3.13.0.
- `/opt/flutter/bin/dart --version` — Dart 3.13.0.

VS Code diagnostics reported no errors in the modified Flutter source files, but this is not a substitute for `flutter analyze` or `flutter test`.

## Layout/device

- Automated rendered layout checks at 1280×800 and 1920×1200: not run because the compatible Flutter SDK was unavailable.
- APK build: not run, per release rules.
- Physical tablet smoke test: not run.

## Unverified or failing

- Full server suite has one stale test failure described above; chat implementation itself remains fail closed and the explicit server regression cases pass.
- Flutter formatting, analysis and tests are unverified due to SDK incompatibility.
- Real Hermes approval API capability and approvals are unverified on this machine.
- Pairing, wallpaper, notification live delivery, 10-second keepalives under weak Wi-Fi, screen-off/resume and laptop suspend/reconnect are unverified.
