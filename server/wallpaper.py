from base import Module, CommandError, sh
import json, os, hashlib, pathlib, time

class Wallpaper(Module):
    topic = "wallpaper"

    def __init__(self, publish):
        super().__init__(publish)
        self.cache_dir = pathlib.Path.home() / ".cache" / "ambxst"
        self.wall_json = self.cache_dir / "wallpapers.json"
        self.color_json = self.cache_dir / "colors.json"
        self.thumb_dir = self.cache_dir / "thumbnails"
        self.path = None
        self._last_wall = None
        self._last_colors = None
        self._last_wall_metadata = None
        self._last_snap = None

    def _sha1(self, path, mtime_ns, size):
        data = f"{path}{mtime_ns}{size}".encode()
        return hashlib.sha1(data).hexdigest()[:12]

    def _valid_hex(self, val):
        if not isinstance(val, str): return False
        if len(val) not in (4, 7, 9): return False
        if val[0] != '#': return False
        try: int(val[1:], 16); return True
        except ValueError: return False

    def list_images(self):
        if not self._last_wall or not self._last_wall.get("wallPath"):
            return []
        wp = pathlib.Path(self._last_wall["wallPath"])
        if not wp.exists(): return []
        exts = {'.jpg', '.jpeg', '.png', '.webp'}
        try:
            return sorted([
                f.name for f in wp.iterdir()
                if f.is_file() and f.suffix.lower() in exts
            ])
        except Exception:
            return []

    def thumb(self, name):
        if name not in self.list_images():
            raise CommandError(f"Image {name} not found")
        thumb_path = self.thumb_dir / f"{name}.jpg"
        if thumb_path.exists():
            return thumb_path
        img_path = pathlib.Path(self._last_wall["wallPath"]) / name
        return img_path

    async def run(self):
        while True:
            try:
                await self._update()
            except Exception:
                pass
            await asyncio.sleep(1)

    async def _update(self):
        import asyncio
        try:
            with open(self.wall_json, 'r') as f:
                wall_data = json.load(f)
            if not isinstance(wall_data, dict):
                wall_data = {}
        except Exception:
            wall_data = self._last_wall or {}

        try:
            with open(self.color_json, 'r') as f:
                color_data = json.load(f)
            if not isinstance(color_data, dict):
                color_data = {}
            colors = {k: v for k, v in color_data.items() if self._valid_hex(v)}
        except Exception:
            colors = self._last_colors or {}

        current_wall = wall_data.get("currentWall")
        wall_path = wall_data.get("wallPath")

        changed = False
        if wall_data != self._last_wall:
            self._last_wall = wall_data
            changed = True
        if colors != self._last_colors:
            self._last_colors = colors
            changed = True

        img_path = None
        wall_metadata = None
        if current_wall:
            candidate = pathlib.Path(current_wall)
            try:
                stat = candidate.stat()
            except OSError:
                pass
            else:
                img_path = candidate
                wall_metadata = (stat.st_mtime_ns, stat.st_size)

        if img_path != self.path:
            self.path = img_path
            changed = True
        if wall_metadata != self._last_wall_metadata:
            self._last_wall_metadata = wall_metadata
            changed = True

        if not changed:
            return

        if wall_metadata is not None:
            version = self._sha1(str(img_path), *wall_metadata)
            name = img_path.name
        else:
            version = None
            name = None

        snap = {
            "version": version,
            "name": name,
            "colors": colors
        }

        if snap != self._last_snap:
            self._last_snap = snap
            await self.publish(snap)