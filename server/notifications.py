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

MAX_PENDING_NOTIFY_CALLS = 256


class Notifications(Module):
    topic = "notifications"

    def __init__(self, publish):
        super().__init__(publish)
        self.items = []
        self.next_id = 1
        self.last_read_time = 0.0
        self.process = None
        self._history_notification_ids = []
        self._history_id_by_item = {}
        self._pending_notify_items = {}
        self.commands = {
            "notifications.dismiss": self.notifications_dismiss,
            "notifications.clear": self.notifications_clear,
            "notifications.mark_read": self.notifications_mark_read,
        }

    async def run(self):
        self.process = None
        self._pending_notify_items = {}
        try:
            try:
                self.process = await asyncio.create_subprocess_exec(
                    "busctl", "--user", "--json=short", "monitor",
                    "--match", "type='method_call',interface='org.freedesktop.Notifications',member='Notify'",
                    "--match", "type='method_return',sender='org.freedesktop.Notifications'",
                    "--match", "type='error'",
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
                if not isinstance(msg, dict):
                    continue
                if msg.get("type") in ("method_return", "error"):
                    await self._handle_notify_reply(msg)
                    continue
                if msg.get("member") != "Notify":
                    continue
                payload = self._payload_data(msg)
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
                self._track_notify_call(msg, payload, item["id"])
                if len(self.items) > 50:
                    removed = self.items.pop()
                    self._forget_history_item(removed["id"])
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
        self._history_notification_ids = []
        self._history_id_by_item = {}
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
        malformed_urgency = False
        for entry in entries:
            if not isinstance(entry, dict):
                malformed = True
                continue
            app_name = entry.get("appName")
            title = entry.get("summary")
            body = entry.get("body")
            urgency = entry.get("urgency", 1)
            timestamp = entry.get("time")
            if (not isinstance(app_name, str) or
                not isinstance(title, str) or
                not isinstance(body, str) or
                isinstance(timestamp, bool) or
                not isinstance(timestamp, (int, float))):
                malformed = True
                continue
            if type(urgency) is not int or urgency not in (0, 1, 2):
                urgency = 1
                malformed_urgency = True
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
                "_history_id": entry.get("id"),
            })

        if malformed:
            log.warning("notification history contained malformed entries; skipped them")
        if malformed_urgency:
            log.warning("notification history contained malformed urgency; normalized to default")

        newest = sorted(normalized, key=lambda item: item["time"], reverse=True)[:50]
        for item in newest:
            item["id"] = self.next_id
            self.next_id += 1
            history_id = item.pop("_history_id")
            if self._valid_notification_id(history_id):
                self._history_notification_ids.append(history_id)
                self._history_id_by_item[item["id"]] = history_id
        return newest

    @staticmethod
    def _valid_notification_id(value):
        return type(value) is int and 0 <= value <= 0xFFFFFFFF

    def _track_notify_call(self, msg, payload, item_id):
        replaces_id = payload[1]
        sender = msg.get("sender")
        destination = msg.get("destination")
        cookie = msg.get("cookie")
        # A nonzero replaces_id is an update to an existing notification, not
        # proof that the live event is already represented by history.
        if (type(replaces_id) is not int or replaces_id != 0 or
                destination != "org.freedesktop.Notifications" or
                not isinstance(sender, str) or type(cookie) is not int or
                len(self._pending_notify_items) >= MAX_PENDING_NOTIFY_CALLS):
            return

        self._pending_notify_items[(sender, cookie)] = item_id

    async def _handle_notify_reply(self, msg):
        destination = msg.get("destination")
        reply_cookie = msg.get("reply_cookie")
        if not isinstance(destination, str) or type(reply_cookie) is not int:
            return

        # The reply's destination and reply_cookie identify the caller and its
        # method-call cookie; the uint32 payload is the notification's history ID.
        item_id = self._pending_notify_items.pop((destination, reply_cookie), None)
        if item_id is None or msg.get("type") != "method_return":
            return

        payload = self._payload_data(msg)
        if (not isinstance(payload, list) or len(payload) != 1 or
                not self._valid_notification_id(payload[0])):
            return

        notification_id = payload[0]
        try:
            self._history_notification_ids.remove(notification_id)
        except ValueError:
            return

        for history_item_id, history_id in list(self._history_id_by_item.items()):
            if history_id == notification_id:
                del self._history_id_by_item[history_item_id]
                break

        remaining = [item for item in self.items if item["id"] != item_id]
        if len(remaining) != len(self.items):
            self.items = remaining
            await self._publish()

    def _forget_history_item(self, item_id):
        notification_id = self._history_id_by_item.pop(item_id, None)
        if notification_id is not None:
            try:
                self._history_notification_ids.remove(notification_id)
            except ValueError:
                pass

    @staticmethod
    def _payload_data(msg):
        payload = msg.get("payload")
        if isinstance(payload, dict):
            payload = payload.get("data")
        return payload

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
        self._forget_history_item(item_id)
        self.items = [i for i in self.items if i["id"] != item_id]
        await self._publish()

    async def notifications_clear(self, args):
        self.items = []
        self._history_notification_ids = []
        self._history_id_by_item = {}
        await self._publish()

    async def notifications_mark_read(self, args):
        self.last_read_time = time.time()
        await self._publish()