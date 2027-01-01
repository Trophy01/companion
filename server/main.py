"""Tab Companion hub: serves PC state to paired tablets and runs their commands."""
import asyncio
import hashlib
import importlib
import ipaddress
import json
import logging
import mimetypes
import os
import secrets
import socket
import ssl
import subprocess
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

from aiohttp import ClientSession, ClientTimeout, WSMsgType, web

from base import CommandError, sh

PORT = int(os.environ.get("TABC_PORT", 8787))
DISCOVERY_PORT = int(os.environ.get("TABC_DISCOVERY_PORT", 8788))
CONF = Path(os.environ.get("TABC_CONFIG", Path.home() / ".config/tab-companion"))
MODULES = [("media", "Media"), ("audio", "Audio"), ("stats", "Stats"),
           ("notifications", "Notifications"), ("wallpaper", "Wallpaper"),
           ("system", "System"), ("agents", "Agents")]
MAX_ART = 8 * 1024 * 1024
log = logging.getLogger("companion")


class Lan:
    """Peers are allowed only from subnets on the PC's default-route interfaces.

    VPN interfaces such as Tailscale and ZeroTier are therefore refused.
    """

    def __init__(self):
        self.nets, self.checked = [], 0.0

    def _refresh(self):
        def ip(*args):
            return json.loads(subprocess.run(["ip", "-j", "-4", *args], capture_output=True,
                                             text=True, timeout=3, check=True).stdout)
        try:
            devs = {r["dev"] for r in ip("route", "show", "default")
                    if not r["dev"].startswith(("tailscale", "zt", "wg", "tun", "docker", "br-"))}
            self.nets = [ipaddress.ip_network(f'{a["local"]}/{a["prefixlen"]}', strict=False)
                         for i in ip("addr") if i["ifname"] in devs
                         for a in i.get("addr_info", [])]
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            log.warning("cannot read LAN subnets: %s", exc)
        self.checked = time.monotonic()

    def allows(self, peer):
        try:
            addr = ipaddress.ip_address(peer)
        except ValueError:
            return False
        if addr.is_loopback:
            return True
        if time.monotonic() - self.checked > 10:
            self._refresh()
        return addr.is_private and any(addr in n for n in self.nets if n.version == addr.version)


class Tokens:
    """Stores only hashes of device tokens."""

    def __init__(self):
        self.file = CONF / "devices.json"
        self.devices = json.loads(self.file.read_text()) if self.file.exists() else {}

    @staticmethod
    def _hash(token):
        return hashlib.sha256(token.encode()).hexdigest()

    def valid(self, token):
        return bool(token) and self._hash(token) in self.devices

    def create(self, name):
        token = secrets.token_urlsafe(32)
        self.devices[self._hash(token)] = {"name": name, "paired": int(time.time())}
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.devices, indent=2))
        tmp.chmod(0o600)
        tmp.replace(self.file)
        return token


class Client:
    """Per-tablet outbox. Only the newest snapshot per topic is kept, so a slow
    or sleeping tablet never builds a backlog or blocks the others."""

    def __init__(self, ws):
        self.ws, self.topics, self.replies = ws, {}, []
        self.wake = asyncio.Event()

    def state(self, topic, data):
        self.topics.pop(topic, None)
        self.topics[topic] = data
        self.wake.set()

    def send(self, msg):
        self.replies.append(msg)
        self.wake.set()

    async def pump(self):
        while not self.ws.closed:
            await self.wake.wait()
            self.wake.clear()
            while self.replies or self.topics:
                if self.replies:
                    msg = self.replies.pop(0)
                else:
                    topic = next(iter(self.topics))
                    msg = {"type": "state", "topic": topic, "data": self.topics.pop(topic)}
                await asyncio.wait_for(self.ws.send_str(json.dumps(msg)), 10)


class Hub:
    def __init__(self):
        self.clients, self.state, self.modules, self.commands = set(), {}, {}, {}
        self.lan, self.tokens = Lan(), Tokens()
        self.pairing, self.pair_after = None, 0.0
        self.tasks = set()
        self.art_cache = (None, None, None)

    def load(self):
        for name, cls in MODULES:
            try:
                mod = getattr(importlib.import_module(name), cls)(self.publish)
            except ModuleNotFoundError as exc:
                if exc.name != name:
                    raise
                log.warning("module %s is not installed", name)
                continue
            mod.event = self.event
            self.modules[name] = mod
            self.commands.update(mod.commands)

    async def publish(self, topic, data):
        self.state[topic] = data
        for c in self.clients:
            c.state(topic, data)

    async def event(self, topic, data):
        """One-off event (agent text and the like) that must not be coalesced."""
        for c in self.clients:
            c.send({"type": "event", "topic": topic, "data": data})

    async def supervise(self, name, mod):
        delay = 1
        while True:
            started = time.monotonic()
            try:
                await mod.run()
                log.warning("%s stopped; restarting", name)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("%s failed: %r; restarting in %ss", name, exc, delay)
            delay = 1 if time.monotonic() - started > 60 else min(delay * 2, 30)
            await asyncio.sleep(delay)

    async def command(self, client, msg):
        reply = {"type": "ack", "id": msg.get("id"), "ok": True}
        try:
            handler = self.commands.get(msg.get("name"))
            args = msg.get("args") or {}
            if handler is None:
                raise CommandError("Unknown command")
            if not isinstance(args, dict):
                raise CommandError("Invalid arguments")
            result = await asyncio.wait_for(handler(args), 20)
            if result is not None:
                reply["result"] = result
        except CommandError as exc:
            reply.update(ok=False, error=str(exc)[:300])
        except asyncio.TimeoutError:
            reply.update(ok=False, error="The PC took too long to respond")
        except Exception:
            log.exception("command %s", msg.get("name"))
            reply.update(ok=False, error="Something went wrong on the PC")
        client.send(reply)

    def spawn(self, coro):
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    # --- HTTP -------------------------------------------------------------

    @web.middleware
    async def guard(self, request, handler):
        if not self.lan.allows(request.remote or ""):
            raise web.HTTPForbidden(text="Home network only")
        if not request.path.startswith("/pair/"):
            scheme, _, token = request.headers.get("Authorization", "").partition(" ")
            if scheme != "Bearer" or not self.tokens.valid(token):
                raise web.HTTPUnauthorized()
        return await handler(request)

    async def pair_start(self, request):
        now = time.monotonic()
        if now < self.pair_after:
            raise web.HTTPTooManyRequests(text="Wait a few seconds and try again")
        self.pair_after = now + 5
        code = f"{secrets.randbelow(10**6):06d}"
        self.pairing = {"code": code, "until": now + 120, "tries": 5}
        print(f"Pairing code: {code}", flush=True)
        try:
            await sh("notify-send", "-a", "Tab Companion", "-h", "boolean:transient:true",
                     "-t", "60000", "Pair tablet", f"Enter this code on the tablet: {code}")
        except CommandError as exc:
            log.warning("cannot show the pairing code: %s", exc)
        return web.json_response({"host": socket.gethostname()})

    async def pair_finish(self, request):
        try:
            body = await request.json()
            code, name = str(body["code"]), str(body.get("name", "Tablet"))[:60]
        except (ValueError, KeyError, TypeError, AttributeError):
            raise web.HTTPBadRequest(text="Invalid request")
        p = self.pairing
        if not p or time.monotonic() > p["until"]:
            self.pairing = None
            raise web.HTTPGone(text="The code expired. Request a new one.")
        if not secrets.compare_digest(code.encode(), p["code"].encode()):
            p["tries"] -= 1
            if p["tries"] <= 0:
                self.pairing = None
            raise web.HTTPForbidden(text="Wrong code")
        self.pairing = None
        return web.json_response({"token": self.tokens.create(name), "host": socket.gethostname()})

    async def ws(self, request):
        ws = web.WebSocketResponse(heartbeat=30, max_msg_size=1024 * 1024)
        await ws.prepare(request)
        client = Client(ws)
        client.send({"type": "hello", "host": socket.gethostname(), "version": 1,
                     "commands": sorted(self.commands)})
        for topic, data in self.state.items():
            client.state(topic, data)
        self.clients.add(client)

        async def pump():
            try:
                await client.pump()
            except (asyncio.TimeoutError, ConnectionError, RuntimeError):
                pass
            finally:
                await ws.close()
        sender = self.spawn(pump())
        try:
            async for msg in ws:
                if msg.type is not WSMsgType.TEXT:
                    continue
                try:
                    data = json.loads(msg.data)
                except ValueError:
                    continue
                if isinstance(data, dict) and data.get("type") == "cmd":
                    self.spawn(self.command(client, data))
        finally:
            self.clients.discard(client)
            sender.cancel()
        return ws

    async def wallpaper(self, request):
        path = getattr(self.modules.get("wallpaper"), "path", None)
        if not path or not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Cache-Control": "private, max-age=31536000"})

    async def thumb(self, request):
        mod = self.modules.get("wallpaper")
        try:
            path = mod.thumb(request.query.get("name", "")) if mod else None
        except CommandError:
            path = None
        if not path or not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(path)

    async def wallpapers(self, request):
        mod = self.modules.get("wallpaper")
        return web.json_response(mod.list_images() if mod else [])

    async def art(self, request):
        """Album art, only for a URL that a current player is reporting."""
        url = request.query.get("url", "")
        players = (self.state.get("media") or {}).get("players") or []
        if not url or url not in {p.get("art_url") for p in players}:
            raise web.HTTPNotFound()
        if self.art_cache[0] != url:
            self.art_cache = (url, *await self._load_art(url))
        return web.Response(body=self.art_cache[1], content_type=self.art_cache[2])

    async def _load_art(self, url):
        parts = urlparse(url)
        if parts.scheme == "file":
            path = Path(unquote(parts.path))
            kind = mimetypes.guess_type(path.name)[0] or "image/jpeg"
            if not kind.startswith("image/") or not path.is_file() or path.stat().st_size > MAX_ART:
                raise web.HTTPNotFound()
            return await asyncio.to_thread(path.read_bytes), kind
        if parts.scheme not in ("http", "https"):
            raise web.HTTPNotFound()
        try:
            async with ClientSession(timeout=ClientTimeout(total=8)) as s, s.get(url) as r:
                if r.status != 200 or not r.content_type.startswith("image/"):
                    raise web.HTTPNotFound()
                body = bytearray()
                async for chunk in r.content.iter_chunked(65536):
                    body += chunk
                    if len(body) > MAX_ART:
                        raise web.HTTPNotFound()
                return bytes(body), r.content_type
        except (OSError, asyncio.TimeoutError):
            raise web.HTTPNotFound()

    def app(self):
        app = web.Application(middlewares=[self.guard])
        app.add_routes([
            web.post("/pair/start", self.pair_start), web.post("/pair/finish", self.pair_finish),
            web.get("/ws", self.ws), web.get("/wallpaper", self.wallpaper),
            web.get("/wallpapers", self.wallpapers), web.get("/thumb", self.thumb),
            web.get("/art", self.art)])

        async def start(_):
            for name, mod in self.modules.items():
                self.spawn(self.supervise(name, mod))

        async def stop(_):
            for c in list(self.clients):
                await c.ws.close()
            for t in list(self.tasks):
                t.cancel()
            await asyncio.gather(*self.tasks, return_exceptions=True)
        app.on_startup.append(start)
        app.on_shutdown.append(stop)
        return app


class Discovery(asyncio.DatagramProtocol):
    """Answers the tablet's "where is my PC?" broadcast."""

    def __init__(self, lan):
        self.lan = lan

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        if data == b"TABCOMPANION?" and self.lan.allows(addr[0]):
            self.transport.sendto(
                json.dumps({"host": socket.gethostname(), "port": PORT}).encode(), addr)


def tls():
    cert, key = CONF / "cert.pem", CONF / "key.pem"
    if not cert.exists() or not key.exists():
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
             "-nodes", "-days", "3650", "-subj", "/CN=tab-companion", "-keyout", str(key),
             "-out", str(cert)], check=True, capture_output=True)
        key.chmod(0o600)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    return ctx


async def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    CONF.mkdir(parents=True, exist_ok=True)
    CONF.chmod(0o700)
    hub = Hub()
    hub.load()
    runner = web.AppRunner(hub.app(), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT, ssl_context=tls()).start()
    transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
        lambda: Discovery(hub.lan), local_addr=("0.0.0.0", DISCOVERY_PORT), allow_broadcast=True)
    log.info("listening on port %s with %s", PORT, ", ".join(hub.modules))
    try:
        await asyncio.Event().wait()
    finally:
        transport.close()
        await runner.cleanup()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
