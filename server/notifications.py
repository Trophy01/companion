from base import Module, CommandError, sh
import asyncio
import json
import re
import html
import time
import copy

class Notifications(Module):
    topic = "notifications"

    def __init__(self, publish):
        super().__init__(publish)
        self.items = []
        self.next_id = 1
        self.last_read_time = 0.0
        self.process = None

    async def run(self):
        try:
            self.process = await asyncio.create_subprocess_exec(
                "busctl", "--user", "--json=short", "monitor",
                "--match", "type='method_call',interface='org.freedesktop.Notifications',member='Notify'",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                limit=8 * 1024 * 1024
            )
            while True:
                line = await self.process.stdout.readline()
                if not line:
                    break
                try:
                    msg = json.loads(line.decode("utf-8"))
                except (json.JSONDecodeError, UnicodeDecodeError):
                    continue
                if msg.get("member") != "Notify":
                    continue
                payload = msg.get("payload", {})
                if not isinstance(payload, list) or len(payload) < 8:
                    continue
                app_name, _, _, summary, body, _, hints, _ = payload
                if not isinstance(hints, dict):
                    hints = {}
                if hints.get("transient", {}).get("data", False):
                    continue
                body = self._clean_body(body)
                urgency = hints.get("urgency", {}).get("data", 1)
                if urgency not in (0, 1, 2):
                    urgency = 1
                now = time.time()
                if self.items:
                    newest = self.items[0]
                    if (app_name == newest.get("app") and
                        summary == newest.get("title") and
                        body == newest.get("body") and
                        (now - newest.get("time", 0)) < 1.0):
                        continue
                item = {
                    "id": self.next_id,
                    "app": app_name,
                    "title": summary,
                    "body": body,
                    "urgency": urgency,
                    "time": now
                }
                self.next_id += 1
                self.items.insert(0, item)
                if len(self.items) > 50:
                    self.items.pop()
                await self._publish()
        finally:
            if self.process:
                self.process.kill()
                try:
                    await self.process.wait()
                except Exception:
                    pass
            raise CommandError("Bus monitor ended unexpectedly")

    def _clean_body(self, body):
        if not body:
            return ""
        body = re.sub(r'<[^>]+>', '', body)
        body = html.unescape(body)
        return body[:600]

    async def _publish(self):
        snapshot = {
            "items": copy.deepcopy(self.items),
            "unread": sum(1 for i in self.items if i["time"] > self.last_read_time)
        }
        await self.publish(snapshot)

    async def notifications_dismiss(self, args):
        item_id = args.get("id")
        if not isinstance(item_id, int):
            raise CommandError("id must be int")
        self.items = [i for i in self.items if i["id"] != item_id]
        await self._publish()

    async def notifications_clear(self, args):
        self.items = []
        await self._publish()

    async def notifications_mark_read(self, args):
        self.last_read_time = time.time()
        await self._publish()