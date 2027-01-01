# Companion First Usable Slice

Date: 2027-01-01

## Goal

Make the existing tablet-to-PC path work as one dependable first slice: the Python
hub starts, the paired tablet receives current state, and supported media/audio
controls reach the PC. Keep the work backend-first and avoid repeated release APK
builds.

## Architecture

Preserve the current Flutter client and Python hub architecture. The hub remains
the only PC-side service; it serves authenticated, certificate-pinned TLS over
TCP 8787 and LAN discovery over UDP 8788. The app continues to own connection,
pairing, reconnection, and topic snapshots in `app/lib/core/pc.dart`.

Repair the existing implementation rather than replacing it. The initial hub
scope is media, audio, stats, notifications, and wallpaper. The absent System
and Hermes Agent modules remain future work and must not prevent this first slice
from starting.

## Delivery order

1. Make the Python hub and currently implemented modules load and behave correctly.
   Resolve syntax/import blockers, validate module commands and snapshots, and add
   focused automated tests for behavior that is currently broken.
2. Align Flutter command names and arguments with the hub. Verify pairing and a
   representative state/control round trip using fast checks and tests.
3. Update `docs/STATUS.md` with what was actually verified, what remains untested,
   and the next milestone. Commit each coherent milestone locally; do not push
   automatically.
4. Build one release APK after the integrated checks pass. Record the artifact
   result and leave physical tablet installation/network checks clearly marked
   until they can be performed.

## Validation and error handling

Prefer focused Python tests and compilation, followed by Dart formatting and
analysis. Exercise external commands through mocks or controlled test doubles so
tests do not modify the host PC. Invalid commands should return explicit protocol
errors; module failures must not be silently converted into apparently valid
snapshots. Run the release APK build once at the integration checkpoint because
it is slow.

## Out of scope

Implementing System controls, Hermes chat/agent activity, the equaliser, automatic
systemd startup, visual polish, and routine APK builds after every milestone.
These remain tracked as later work in the status document.
