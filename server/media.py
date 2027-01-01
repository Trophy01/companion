from base import Module, CommandError, sh
import asyncio
import math

class Media(Module):
    topic = "media"

    def __init__(self, publish):
        super().__init__(publish)
        self._players = []
        self._active = None
        self._selected = None
        self.commands = {
            "media.play_pause": self.play_pause,
            "media.next": self.next,
            "media.previous": self.previous,
            "media.stop": self.stop,
            "media.seek": self.seek,
            "media.player": self.set_player,
        }

    async def _get_players(self):
        try:
            raw = await sh("playerctl", "-a", "metadata", "--format", "{{playerInstance}}\x1f{{status}}\x1f{{title}}\x1f{{artist}}\x1f{{album}}\x1f{{mpris:artUrl}}\x1f{{mpris:length}}\x1f{{position}}")
        except CommandError:
            return []
        players = []
        for line in raw.strip().split('\n'):
            if not line:
                continue
            parts = line.split('\x1f')
            if len(parts) != 8:
                continue
            name, status, title, artist, album, art_url, length_us, pos_us = parts
            length = _to_float(length_us)
            position = _to_float(pos_us)
            if length is not None:
                length /= 1_000_000
            if position is not None:
                position /= 1_000_000
            can_seek = length is not None
            players.append({
                "name": name,
                "status": status,
                "title": title or None,
                "artist": artist or None,
                "album": album or None,
                "art_url": art_url or None,
                "length": length,
                "position": position,
                "can_seek": can_seek
            })
        return players

    def _get_active(self, players):
        for p in players:
            if p["status"] == "Playing":
                return p["name"]
        if players:
            return players[0]["name"]
        return None

    async def _refresh(self):
        players = await self._get_players()
        player_names = {player["name"] for player in players}
        if self._selected not in player_names:
            self._selected = None
        active = self._selected if self._selected is not None else self._get_active(players)
        self._players = players
        self._active = active
        snapshot = {"players": players, "active": active}
        await self.publish(snapshot)

    async def set_player(self, args):
        player = args.get("player")
        if not isinstance(player, str) or not any(p["name"] == player for p in self._players):
            raise CommandError(f"Player {player} not found")
        self._selected = player
        self._active = player
        await self.publish({"players": self._players, "active": self._active})

    async def _player(self, args):
        player = args.get("player")
        if player is None:
            if self._active:
                player = self._active
            else:
                raise CommandError("Nothing is playing")
        if not any(p["name"] == player for p in self._players):
            raise CommandError(f"Player {player} not found")
        return player

    async def play_pause(self, args):
        player = await self._player(args)
        await sh("playerctl", "-p", player, "play-pause")
        await self._refresh()

    async def next(self, args):
        player = await self._player(args)
        await sh("playerctl", "-p", player, "next")
        await self._refresh()

    async def previous(self, args):
        player = await self._player(args)
        await sh("playerctl", "-p", player, "previous")
        await self._refresh()

    async def stop(self, args):
        player = await self._player(args)
        await sh("playerctl", "-p", player, "stop")
        await self._refresh()

    async def seek(self, args):
        pos = args.get("position")
        if pos is None:
            raise CommandError("Missing position")
        if isinstance(pos, bool) or not isinstance(pos, (int, float)):
            raise CommandError("Invalid position")
        try:
            pos = float(pos)
        except (ValueError, TypeError, OverflowError):
            raise CommandError("Invalid position")
        if not math.isfinite(pos):
            raise CommandError("Position must be finite")
        if pos < 0:
            raise CommandError("Position must be >= 0")
        player = await self._player(args)
        player_info = next(p for p in self._players if p["name"] == player)
        if not player_info.get("can_seek", False):
            raise CommandError("Player cannot seek")
        length = player_info.get("length")
        if length is not None and pos > length:
            raise CommandError("Position exceeds player length")
        await sh("playerctl", "-p", player, "position", str(pos))
        await self._refresh()

    async def run(self):
        while True:
            await self._refresh()
            await asyncio.sleep(1)

def _to_float(val):
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None