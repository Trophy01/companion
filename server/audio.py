from base import Module, CommandError, sh
import asyncio
import json

class Audio(Module):
    topic = "audio"

    def __init__(self, publish):
        super().__init__(publish)
        self._subprocess = None
        self._outputs = []
        self._apps = []
        self.commands = {
            "audio.set_volume": self.set_volume,
            "audio.set_mute": self.set_mute,
            "audio.set_output": self.set_output,
            "audio.set_app_volume": self.set_app_volume,
            "audio.set_app_mute": self.set_app_mute,
        }

    @staticmethod
    def _check_int(val, name):
        if val is None:
            raise CommandError(f"Missing {name}")
        if isinstance(val, bool) or not isinstance(val, int):
            raise CommandError(f"Invalid {name}")
        return val

    @staticmethod
    def _check_bool(val, name):
        if val is None:
            raise CommandError(f"Missing {name}")
        if not isinstance(val, bool):
            raise CommandError(f"Invalid {name}")
        return val

    @classmethod
    def _check_volume(cls, val):
        volume = cls._check_int(val, "volume")
        if not 0 <= volume <= 100:
            raise CommandError("volume must be between 0 and 100")
        return volume

    async def _get_sinks(self):
        out = await sh("pactl", "-f", "json", "list", "sinks")
        return json.loads(out)

    async def _get_inputs(self):
        out = await sh("pactl", "-f", "json", "list", "sink-inputs")
        return json.loads(out)

    async def _get_default(self):
        return (await sh("pactl", "get-default-sink")).strip()

    def _parse_volume(self, vol_dict):
        if not vol_dict:
            return 0
        return max(int(v.get("value_percent", "0%").rstrip("%")) for v in vol_dict.values())

    def _parse_mute(self, mute_val):
        return bool(mute_val)

    def _get_kind(self, name):
        n = name.lower()
        if "bluez" in n:
            return "bluetooth"
        if "hdmi" in n:
            return "hdmi"
        return "speaker"

    async def _refresh(self):
        sinks = await self._get_sinks()
        inputs = await self._get_inputs()
        default_name = await self._get_default()

        outputs = []
        for s in sinks:
            if "easyeffects" in s.get("name", "").lower():
                continue
            outputs.append({
                "name": s["name"],
                "label": s.get("description", ""),
                "volume": self._parse_volume(s.get("volume")),
                "muted": self._parse_mute(s.get("mute")),
                "kind": self._get_kind(s["name"])
            })

        apps = []
        for inp in inputs:
            props = inp.get("properties", {})
            name = props.get("application.name") or props.get("media.name") or "App"
            if "easyeffects" in name.lower():
                continue
            apps.append({
                "id": inp["index"],
                "name": name,
                "volume": self._parse_volume(inp.get("volume")),
                "muted": self._parse_mute(inp.get("mute"))
            })

        self._outputs = outputs
        self._apps = apps

        snapshot = {
            "default": default_name,
            "volume": self._parse_volume(next((s.get("volume") for s in sinks if s["name"] == default_name), {})),
            "muted": self._parse_mute(next((s.get("mute") for s in sinks if s["name"] == default_name), "no")),
            "outputs": outputs,
            "apps": apps
        }
        await self.publish(snapshot)

    async def run(self):
        await self._refresh()
        try:
            self._subprocess = await asyncio.create_subprocess_exec(
                "pactl", "subscribe",
                stdout=asyncio.subprocess.PIPE
            )
            while self._subprocess.returncode is None:
                line = await self._subprocess.stdout.readline()
                if not line:
                    break
                text = line.decode().strip()
                if "sink" in text or "server" in text:
                    await asyncio.sleep(0.08)
                    await self._refresh()
        finally:
            if self._subprocess and self._subprocess.returncode is None:
                self._subprocess.kill()
                await self._subprocess.wait()
        raise CommandError("Subscribe process ended unexpectedly")

    async def set_volume(self, args):
        vol = self._check_volume(args.get("volume"))
        output = args.get("output", "@DEFAULT_SINK@")
        current_outputs = [o["name"] for o in self._outputs]
        if output != "@DEFAULT_SINK@" and output not in current_outputs:
            raise CommandError("Invalid output")
        await sh("pactl", "set-sink-volume", output, f"{vol}%")
        await self._refresh()

    async def set_mute(self, args):
        muted = self._check_bool(args.get("muted"), "muted")
        output = args.get("output", "@DEFAULT_SINK@")
        current_outputs = [o["name"] for o in self._outputs]
        if output != "@DEFAULT_SINK@" and output not in current_outputs:
            raise CommandError("Invalid output")
        cmd = "set-sink-mute"
        val = "on" if muted else "off"
        await sh("pactl", cmd, output, val)
        await self._refresh()

    async def set_output(self, args):
        output = args.get("output")
        if not output:
            raise CommandError("Missing output")
        current_outputs = [o["name"] for o in self._outputs]
        if output not in current_outputs:
            raise CommandError("Invalid output")
        await sh("pactl", "set-default-sink", output)
        await self._refresh()

    async def set_app_volume(self, args):
        vol = self._check_volume(args.get("volume"))
        app_id = self._check_int(args.get("id"), "id")
        current_apps = [a["id"] for a in self._apps]
        if app_id not in current_apps:
            raise CommandError("Invalid app id")
        await sh("pactl", "set-sink-input-volume", str(app_id), f"{vol}%")
        await self._refresh()

    async def set_app_mute(self, args):
        muted = self._check_bool(args.get("muted"), "muted")
        app_id = self._check_int(args.get("id"), "id")
        current_apps = [a["id"] for a in self._apps]
        if app_id not in current_apps:
            raise CommandError("Invalid app id")
        val = "1" if muted else "0"
        await sh("pactl", "set-sink-input-mute", str(app_id), val)
        await self._refresh()