# Companion

A fullscreen landscape Flutter app for a Samsung Galaxy Tab A8 that shows and controls an
Arch Linux PC (Hyprland + Ambxst) over home Wi-Fi, with Hermes as its AI agent.

**Taking over this project? Read this file, then [docs/STATUS.md](docs/STATUS.md).**
STATUS says what works, what is untested, and what to build next.

## What the owner wants

- Opens fullscreen in landscape, showing the PC's current wallpaper, slightly dimmed.
- View switcher at the top right: **Main**, **Media**, **Agent**.
- Main: status area on top (notifications, active AI agents, network speed, PC stats);
  media bar at the bottom (play/pause, volume, audio output).
- The tablet can control the PC, not only watch it.
- It should look as good as possible: smooth animation, polished graphics.
- Either screen can turn off at any time without breaking the app.
- AI features use Hermes. An equaliser comes later.

## How it fits together

```
Flutter app  <-- HTTPS + WebSocket, home Wi-Fi only -->  Python hub on the PC
                                                          |- playerctl, pactl, busctl, /proc
                                                          '- Hermes API (key stays on the PC)
```

| Path | Purpose |
|---|---|
| `server/main.py` | Hub: pairing, tokens, LAN check, WebSocket, images, discovery |
| `server/base.py` | `Module` contract that every PC feature follows |
| `server/<topic>.py` | One feature each: media, audio, stats, notifications, wallpaper, system, agents |
| `app/lib/core/pc.dart` | The only connection code: reconnect, pairing, commands |
| `app/lib/core/look.dart` | Palette and wallpaper, including the single pre-blurred copy |
| `app/lib/ui/kit.dart` | Glass card, press animation, command helper, topic builder |
| `cody/` | Runs small coding jobs on the owner's Qwen model |

### Protocol

Port 8787 is TLS with a self-signed certificate that the app pins at pairing. UDP 8788 is discovery.

- PC to tablet: `{"type":"state","topic":"media","data":{...}}`, always a full snapshot;
  `{"type":"event",...}` for one-off items; `{"type":"ack","id","ok","result"|"error"}`.
- Tablet to PC: `{"type":"cmd","id":"1","name":"media.next","args":{}}`.
- Snapshot fields and commands for each topic are specified in `cody/jobs.json`.

### Adding a PC feature

1. Create `server/<topic>.py` with a `Module` subclass (see `base.py`).
2. Add it to `MODULES` in `server/main.py`.
3. In the app, read it with `TopicBuilder('<topic>', ...)` and act with `runCommand(...)`.

## Rules that keep it working

- Snapshots only, never deltas: a tablet that wakes up is correct after one message.
- Only `pc.dart` touches sockets. Views must render with missing or stale data.
- Do not use live `BackdropFilter` blur. `Glass` samples one pre-blurred image, which the
  tablet's Mali-G52 GPU can animate smoothly.
- No shell strings on the PC. Use `sh("program", "arg")` and validate every argument.
- The hub accepts only the home network. Do not open it to VPN interfaces.
- This repo is public: never commit keys, tokens, private hostnames or pairing data.

## Building the app

The PC is short on disk space, so the APK is built on the Hermes cloud machine.

```
. /opt/data/toolchain/env.sh          # Flutter 3.50.4, JDK 17, Android SDK 36
cd app && flutter build apk --release --target-platform android-arm64
```

The APK lands in `app/build/app/outputs/flutter-apk/`. Install it from the PC with
`adb install -r app-release.apk` after turning on USB debugging on the tablet.

## Running the hub on the Arch PC

Install Python 3 and the hub dependency and PC utilities (Arch packages):

```
sudo pacman -S python-aiohttp playerctl libpulse systemd iproute2 openssl libnotify
```

From the project directory, start the hub in the foreground:

```
python3 server/main.py
```

The tablet and PC must be on the same home LAN. The hub uses TLS TCP port **8787**
for pairing, state, and commands, and UDP port **8788** for discovery; allow these
ports on the PC firewall for the home LAN only. Press **Ctrl+C** in the terminal to
stop it. A systemd auto-start service is **not included yet**.

## Working with Cody

The owner wants Cody (Qwen) to write most of the code and a stronger model to specify and review it.

- Run on the PC: `setsid -f bash cody/queue.sh`, progress in `.cody/queue.log`. Rerunning skips finished
  jobs; delete `.cody/<jobs file>.<name>.done` to redo one.
- Limits: 16k context in total, and replies above 2,048 tokens per request are only known to
  fail at 3,072 and higher. Ask for one file under 150 lines per job.
- Running Cody through `hermes -p cody` with full tools stalls, because the prompt is too large.
- Review and run everything he writes before marking it done in STATUS.
