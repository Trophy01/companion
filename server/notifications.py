from base import Module, CommandError, sh
import asyncio
import json
import re
import html
import logging
import math
import time
import copy

log = logging.getLogger(__name__)


class Notifications(Module):
    topic = "notifications"

    def __init__(self, publish):
        super().__init__(publish)
        self.items = []
        self.next_id = 1
        self.last_read_time = 0.0
        self.process = None
        self.commands = {
            "notifications.dismiss": self.notifications_dismiss,
            "notifications.clear": self.notifications_clear,
            "notifications.mark_read": self.notifications_mark_read,
        }

    async def run(self):
        self.process = None
        try:
            try:
                self.process = await asyncio.create_subprocess_exec(
                    "busctl", "--user", "--json=short", "monitor",
                    "--match", "type='method_call',interface='org.freedesktop.Notifications',member='Notify'",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                    limit=8 * 1024 * 1024
                )
            except OSError:
                log.warning("could not start notification monitor; will retry after publishing history")

            self.items = await self._load_history()
            await self._publish()
            if self.process is None:
                raise CommandError("Bus monitor could not be started")

            while True:
                line = await self.process.stdout.readline()
                if not line:
                    break
                try:
                    msg = json.loads(line.decode("utf-8"))
                except (json.JSONDecodeError, UnicodeDecodeError):
                    continue
                if not isinstance(msg, dict) or msg.get("member") != "Notify":
                    continue
                payload = msg.get("payload", {})
                if not isinstance(payload, list) or len(payload) != 8:
                    continue
                app_name, _, _, summary, body, _, hints, _ = payload
                app_name = app_name if isinstance(app_name, str) and app_name else "Unknown"
                summary = summary if isinstance(summary, str) else ""
                body = body if isinstance(body, str) else ""
                if not isinstance(hints, dict):
                    hints = {}
                if self._hint_data(hints, "transient", False) is True:
                    continue
                body = self._clean_body(body)
                urgency = self._hint_data(hints, "urgency", 1)
                if type(urgency) is not int or urgency not in (0, 1, 2):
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
                try:
                    if self.process.returncode is None:
                        self.process.kill()
                    await self.process.wait()
                except Exception:
                    pass
        raise CommandError("Bus monitor ended unexpectedly")

    async def _load_history(self):
        try:
            output = await sh("axctl", "notification", "list")
            entries = json.loads(output)
        except (CommandError, OSError):
            log.warning("could not load notification history; continuing live monitoring")
            return []
        except (json.JSONDecodeError, TypeError):
            log.warning("notification history output was malformed; continuing live monitoring")
            return []

        if not isinstance(entries, list):
            log.warning("notification history output was malformed; continuing live monitoring")
            return []

        normalized = []
        malformed = False
        for entry in entries:
            if not isinstance(entry, dict):
                malformed = True
                continue
            app_name = entry.get("appName")
            title = entry.get("summary")
            body = entry.get("body")
            urgency = entry.get("urgency")
            timestamp = entry.get("time")
            if (not isinstance(app_name, str) or
                not isinstance(title, str) or
                not isinstance(body, str) or
                isinstance(urgency, bool) or not isinstance(urgency, int) or
                urgency not in (0, 1, 2) or
                isinstance(timestamp, bool) or
                not isinstance(timestamp, (int, float))):
                malformed = True
                continue
            try:
                unix_time = timestamp / 1000
            except OverflowError:
                malformed = True
                continue
            if not math.isfinite(unix_time):
                malformed = True
                continue
            normalized.append({
                "app": app_name or "Unknown",
                "title": title,
                "body": self._clean_body(body),
                "urgency": urgency,
                "time": unix_time,
            })

        if malformed:
            log.warning("notification history contained malformed entries; skipped them")

        newest = sorted(normalized, key=lambda item: item["time"], reverse=True)[:50]
        for item in newest:
            item["id"] = self.next_id
            self.next_id += 1
        return newest

    @staticmethod
    def _hint_data(hints, name, default):
        value = hints.get(name, default)
        if isinstance(value, dict):
            value = value.get("data", default)
        return value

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
        if isinstance(item_id, bool) or not isinstance(item_id, int):
            raise CommandError("id must be int")
        self.items = [i for i in self.items if i["id"] != item_id]
        await self._publish()

    async def notifications_clear(self, args):
        self.items = []
        await self._publish()

    async def notifications_mark_read(self, args):
        self.last_read_time = time.time()
        await self._publish()