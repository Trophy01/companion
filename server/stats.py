from base import Module, CommandError, sh
import asyncio
import os
import time
import glob

class Stats(Module):
    topic = "stats"

    def __init__(self, publish):
        super().__init__(publish)
        self._last_net = {}
        self._last_time = None
        self._last_iface = None
        self._last_cpu = None
        self._last_cores = {}

    async def run(self):
        while True:
            try:
                await self.publish(self._snapshot())
            except Exception:
                pass
            await asyncio.sleep(1)

    def _snapshot(self):
        now = time.monotonic()
        cpu = self._read_cpu(now)
        load = self._read_load()
        mem = self._read_mem()
        swap = self._read_swap()
        disks = self._read_disks()
        net = self._read_net(now)
        temp = self._read_temp()
        fan = self._read_fan()
        battery = self._read_battery()
        uptime = self._read_uptime()
        host = self._read_host()
        return {
            "cpu": cpu, "cores": self._read_cores(now),
            "load": load, "mem_used": mem["used"], "mem_total": mem["total"],
            "swap_used": swap["used"], "swap_total": swap["total"],
            "disks": disks, "net": net, "temp": temp, "fan": fan,
            "battery": battery, "uptime": uptime, "host": host
        }

    def _read_cpu(self, now):
        try:
            with open("/proc/stat") as f:
                line = f.readline()
            parts = line.split()[1:]
            counters = [int(x) for x in parts[:8]]
            user, nice, system, idle, iowait, irq, softirq, steal = counters
            total = sum(counters)
            idle_total = idle + iowait
            if self._last_cpu is None:
                self._last_cpu = (now, total, idle_total)
                return 0.0
            lt, tt, it = self._last_cpu
            self._last_cpu = (now, total, idle_total)
            dt = now - lt
            if dt <= 0:
                return 0.0
            dtotal = total - tt
            didle = idle_total - it
            if dtotal <= 0:
                return 0.0
            return round(100.0 * (1.0 - didle / dtotal), 1)
        except Exception:
            return 0.0

    def _read_cores(self, now):
        try:
            with open("/proc/stat") as f:
                lines = f.readlines()
            res = []
            for line in lines[1:]:
                if not line.startswith("cpu"): continue
                parts = line.split()
                if len(parts) < 6: continue
                try:
                    user, nice, system, idle, iowait = (int(x) for x in parts[1:6])
                    total = sum(int(x) for x in parts[1:8])
                    idle_t = idle + iowait
                    key = parts[0]
                    if key not in self._last_cores:
                        self._last_cores[key] = (now, total, idle_t)
                        res.append(0.0)
                        continue
                    lt, tt, it = self._last_cores[key]
                    self._last_cores[key] = (now, total, idle_t)
                    dt = now - lt
                    if dt <= 0:
                        res.append(0.0)
                        continue
                    dtotal = total - tt
                    didle = idle_t - it
                    if dtotal <= 0:
                        res.append(0.0)
                        continue
                    res.append(round(100.0 * (1.0 - didle / dtotal), 1))
                except (ValueError, IndexError):
                    res.append(0.0)
            return res
        except Exception:
            return []

    def _read_load(self):
        try:
            with open("/proc/loadavg") as f:
                return float(f.readline().split()[0])
        except Exception:
            return 0.0

    def _read_mem(self):
        try:
            with open("/proc/meminfo") as f:
                data = {}
                for line in f:
                    if ":" in line:
                        k, v = line.split(":")
                        data[k.strip()] = int(v.strip().split()[0]) * 1024
            total = data.get("MemTotal", 0)
            avail = data.get("MemAvailable", 0)
            return {"total": total, "used": total - avail}
        except Exception:
            return {"total": 0, "used": 0}

    def _read_swap(self):
        try:
            with open("/proc/meminfo") as f:
                data = {}
                for line in f:
                    if ":" in line:
                        k, v = line.split(":")
                        data[k.strip()] = int(v.strip().split()[0]) * 1024
            total = data.get("SwapTotal", 0)
            free = data.get("SwapFree", 0)
            return {"total": total, "used": total - free}
        except Exception:
            return {"total": 0, "used": 0}

    def _read_disks(self):
        mounts = ["/", "/mnt/data"]
        res = []
        for m in mounts:
            try:
                st = os.statvfs(m)
                total = st.f_blocks * st.f_frsize
                free = st.f_bavail * st.f_frsize
                used = total - free
                res.append({"mount": m, "total": total, "used": used})
            except Exception:
                pass
        return res or None

    def _read_net(self, now):
        try:
            with open("/proc/net/route") as f:
                lines = f.readlines()
            iface = None
            min_metric = float('inf')
            for line in lines[1:]:
                parts = line.split()
                if len(parts) < 7: continue
                dest = parts[1]
                if dest == "00000000":
                    try:
                        metric = int(parts[6])
                        if metric < min_metric:
                            min_metric = metric
                            iface = parts[0]
                    except ValueError:
                        pass
            if iface is None:
                return {"iface": None, "down": 0, "up": 0}

            with open("/proc/net/dev") as f:
                lines = f.readlines()
            curr = None
            for line in lines:
                parts = line.split()
                if not parts or parts[0].rstrip(":") != iface:
                    continue
                if len(parts) < 10:
                    return {"iface": iface, "down": 0, "up": 0}
                try:
                    curr = {"rx": int(parts[1]), "tx": int(parts[9])}
                except ValueError:
                    return {"iface": iface, "down": 0, "up": 0}
                break
            if curr is None:
                return {"iface": iface, "down": 0, "up": 0}

            if self._last_iface != iface:
                self._last_net = {}
                self._last_iface = iface

            if self._last_net is None or iface not in self._last_net:
                self._last_net[iface] = (now, curr)
                return {"iface": iface, "down": 0, "up": 0}

            lt, lc = self._last_net[iface]
            self._last_net[iface] = (now, curr)
            dt = now - lt
            if dt <= 0:
                return {"iface": iface, "down": 0, "up": 0}

            drx = max(0, curr["rx"] - lc["rx"])
            dtx = max(0, curr["tx"] - lc["tx"])
            return {"iface": iface, "down": drx / dt, "up": dtx / dt}
        except Exception:
            return {"iface": None, "down": 0, "up": 0}

    def _read_temp(self):
        try:
            hwmons = glob.glob("/sys/class/hwmon/hwmon*")
            for h in hwmons:
                name_file = os.path.join(h, "name")
                if os.path.exists(name_file):
                    with open(name_file) as f:
                        if f.read().strip() == "coretemp":
                            temp_file = os.path.join(h, "temp1_input")
                            if os.path.exists(temp_file):
                                with open(temp_file) as f:
                                    return int(f.read().strip()) / 1000.0
            return None
        except Exception:
            return None

    def _read_fan(self):
        try:
            hwmons = glob.glob("/sys/class/hwmon/hwmon*")
            for h in hwmons:
                fan_file = os.path.join(h, "fan1_input")
                if os.path.exists(fan_file):
                    with open(fan_file) as f:
                        val = f.read().strip()
                        if val:
                            return int(val)
            apple_fan = "/sys/devices/platform/applesmc.768/fan1_input"
            if os.path.exists(apple_fan):
                with open(apple_fan) as f:
                    val = f.read().strip()
                    if val:
                        return int(val)
            return None
        except Exception:
            return None

    def _read_battery(self):
        try:
            bats = glob.glob("/sys/class/power_supply/BAT*")
            if not bats:
                return None
            bat = bats[0]
            cap_file = os.path.join(bat, "capacity")
            stat_file = os.path.join(bat, "status")
            cap = 0
            if os.path.exists(cap_file):
                with open(cap_file) as f:
                    cap = int(f.read().strip())
            charging = False
            if os.path.exists(stat_file):
                with open(stat_file) as f:
                    status = f.read().strip()
                    if status in ("Charging", "Full"):
                        charging = True
            return {"percent": cap, "charging": charging}
        except Exception:
            return None

    def _read_uptime(self):
        try:
            with open("/proc/uptime") as f:
                return int(float(f.readline().split()[0]))
        except Exception:
            return 0

    def _read_host(self):
        try:
            with open("/etc/hostname") as f:
                return f.read().strip()
        except Exception:
            return "unknown"