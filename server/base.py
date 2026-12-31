"""Shared contract for every companion module."""
import asyncio


class CommandError(Exception):
    """Raised by a command handler; the message is shown on the tablet."""


async def sh(*argv, timeout=5.0):
    """Run a program without a shell. Returns stdout; raises CommandError on failure."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    except FileNotFoundError:
        raise CommandError(f"{argv[0]} is not installed")
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except BaseException as exc:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        if isinstance(exc, asyncio.TimeoutError):
            raise CommandError(f"{argv[0]} timed out")
        raise
    if proc.returncode:
        raise CommandError(err.decode(errors="replace").strip() or f"{argv[0]} failed")
    return out.decode(errors="replace")


class Module:
    """One topic. `publish(dict)` sends a full snapshot to every tablet.

    Subclasses set `topic`, fill `self.commands` with {"name": async_handler(args)},
    and implement `run()`, which loops forever and calls `await self.publish(data)`.
    Unchanged snapshots are dropped. The hub restarts `run()` if it raises.
    """
    topic = ""

    def __init__(self, publish):
        self._hub_publish = publish
        self.commands = {}
        self.last = None

    async def publish(self, data):
        if data != self.last:
            self.last = data
            await self._hub_publish(self.topic, data)

    async def run(self):
        raise NotImplementedError
