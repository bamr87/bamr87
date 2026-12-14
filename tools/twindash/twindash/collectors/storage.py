"""Storage: capacity, what holds it, and the drives' health — without root.

  filesystems   every block-backed filesystem from /proc/self/mountinfo, once (bind mounts of the same device
                fold into one row): size, used, free, inodes, and the verdict from [host].mounts thresholds (or
                [storage].default)
  disks         every physical disk (lsblk) with SMART from udisks2 over D-Bus (busctl): udisks reads SMART as root
                and serves it to the logged-in user — temperature, power-on hours, data written, wear (NVMe percent
                used, SATA SSD endurance), spare, bad/reallocated sectors, media errors, failing
  space         where the space goes: du of the [storage].scan roots to their depth, at idle I/O priority every
                scan_every seconds; the container runtime's images / containers / volumes and what is reclaimable
  games         Steam games by size on disk, from every library's appmanifests (no scanning)
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

from ..config import expand
from ..util import CRIT, OK, WARN, gib, level, log_error, read, run

REAL_FS = {"ext2", "ext3", "ext4", "xfs", "btrfs", "vfat", "exfat", "ntfs", "ntfs3", "fuseblk", "f2fs", "zfs", "bcachefs",
           "jfs", "reiserfs", "hfsplus", "apfs"}
SI = {"": 1, "B": 1, "kB": 1e3, "KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12, "PB": 1e15,
      "KiB": 2**10, "MiB": 2**20, "GiB": 2**30, "TiB": 2**40}
UDISKS = "org.freedesktop.UDisks2"
# ATA attributes: wear (pretty value = % of life left unless noted) and trouble counters (pretty = count/sectors)
ATA_LIFE_LEFT = ("endurance-remaining", "percent-lifetime-remain", "ssd-life-left", "media-wearout-indicator")
ATA_BAD = ("reallocated-sector-count", "current-pending-sector", "offline-uncorrectable", "reported-uncorrect")


def size(s: str) -> float | None:
    """'38.79GB' / '10.94GB (28%)' / '0B' → bytes (podman and docker print SI units)."""
    m = re.match(r"\s*([\d.]+)\s*([kKMGTP]?i?B?)", s or "")
    if not m:
        return None
    return float(m.group(1)) * SI.get(m.group(2), 1)


def busctl(*args: str) -> dict | None:
    out = run(["busctl", "--system", "--json=short", *args], timeout=10)
    try:
        return json.loads(out) if out.strip() else None
    except ValueError:
        return None


def unwrap(v):
    """busctl's {"type": …, "data": …} → plain values."""
    if isinstance(v, dict) and set(v) == {"type", "data"}:
        return unwrap(v["data"])
    if isinstance(v, dict):
        return {k: unwrap(x) for k, x in v.items()}
    if isinstance(v, list):
        return [unwrap(x) for x in v]
    return v


class Storage(threading.Thread):
    def __init__(self, cfg: dict) -> None:
        super().__init__(daemon=True)
        self.cfg = cfg
        s = cfg["storage"]
        self.default = s["default"]
        self.mount_cfg = {m["path"]: m for m in cfg["host"]["mounts"]}
        self.runtime = cfg["containers"]["runtime"] if cfg["containers"].get("enabled") else ""
        self.lock = threading.Lock()
        self.tree: dict[str, str] = {}            # kname → its disk's kname
        self.blk: dict[str, dict] = {}            # disk kname → lsblk row
        self.fs: list[dict] = []
        self.disks: list[dict] = []
        self.paths: dict[str, dict] = {}          # root → {"at", "took", "sizes": {path: bytes}}
        self.ctr_df: list[dict] = []
        self.ctr_root = ""                        # the runtime's storage directory
        self.games: list[dict] = []
        self.smart_at = 0.0
        self.wr: dict[str, deque] = {}            # disk → (time, bytes written since boot), the last hour

    # -- filesystems: every slow tick -------------------------------------------------------------------------------
    def lsblk(self) -> None:
        try:
            data = json.loads(run(["lsblk", "-J", "-b", "-o", "NAME,KNAME,SIZE,TYPE,MODEL,SERIAL,TRAN,ROTA"]) or "{}")
        except ValueError:
            return
        tree, blk = {}, {}

        def walk(n: dict, disk: str) -> None:
            tree[n["kname"]] = disk
            for c in n.get("children") or []:
                walk(c, disk)

        for d in data.get("blockdevices", []):
            if d.get("type") != "disk" or d["kname"].startswith(("zram", "loop", "ram")):
                continue
            blk[d["kname"]] = d
            walk(d, d["kname"])
        self.tree, self.blk = tree, blk

    def sample_writes(self) -> None:
        now = time.time()
        for line in read("/proc/diskstats").splitlines():
            f = line.split()
            if len(f) > 9 and f[2] in self.blk:
                q = self.wr.setdefault(f[2], deque())
                q.append((now, int(f[9]) * 512))
                while q and now - q[0][0] > 3700:
                    q.popleft()

    def write_rate(self, disk: str, window: float) -> tuple[float | None, float]:
        """(bytes/s over the last `window` seconds, seconds actually covered)."""
        q = self.wr.get(disk)
        if not q or len(q) < 2:
            return None, 0.0
        t1, b1 = q[-1]
        t0, b0 = next(((t, b) for t, b in q if t1 - t <= window), q[0])
        if t1 - t0 < 30 or b1 < b0:   # too short, or the counter reset (reboot)
            return None, t1 - t0
        return (b1 - b0) / (t1 - t0), t1 - t0

    def budget(self, disk: str) -> float | None:
        """The drive's endurance budget in bytes/day: rated TBW over the warranty, from [storage].endurance."""
        e = (self.cfg["storage"].get("endurance") or {}).get(disk)
        if not e or not e.get("tbw"):
            return None
        return float(e["tbw"]) * 1e12 / (float(e.get("years", 5)) * 365)

    def write_verdict(self, disk: str) -> tuple[int, str, float | None, float | None]:
        """(level, text, bytes/day at the last hour's rate, budget bytes/day). Warn above `write_budget[0]`× the budget
        for an hour, crit above `write_budget[1]`× for 15 minutes — a crash loop writing core dumps trips it in minutes."""
        hour, covered = self.write_rate(disk, 3600)
        quarter, _ = self.write_rate(disk, 900)
        bud = self.budget(disk)
        if hour is None:
            return OK, "", None, bud
        per_day = hour * 86400
        lv = OK
        if bud:
            warn, crit = self.cfg["storage"]["write_budget"]
            if quarter is not None and quarter * 86400 > crit * bud:
                lv = CRIT
            elif covered >= 1800 and per_day > warn * bud:
                lv = WARN
            text = f"writing {gib(per_day)}/day ({per_day / bud:.1f}× its {gib(bud)}/day endurance budget)"
        else:
            text = f"writing {gib(per_day)}/day"
        return lv, text, per_day, bud

    def sample_fs(self) -> None:
        self.lsblk()
        self.sample_writes()
        by_dev: dict[str, dict] = {}
        for line in read("/proc/self/mountinfo").splitlines():
            left, _, right = line.partition(" - ")
            f, g = left.split(), right.split()
            if len(f) < 5 or len(g) < 2:
                continue
            fstype, source = g[0], g[1]
            if fstype not in REAL_FS or not source.startswith("/dev/"):
                continue
            mnt = f[4].replace("\\040", " ")
            dev = by_dev.setdefault(f[2], {"mounts": [], "source": source, "fstype": fstype, "roots": {}})
            dev["mounts"].append(mnt)
            dev["roots"][mnt] = f[3]
        rows = []
        for d in by_dev.values():
            mounts = d["mounts"]
            # the row's name: a mount the machine file names, else the device's own root, else the shortest path
            name = next((m for m in mounts if m in self.mount_cfg), None) or \
                next((m for m in mounts if d["roots"][m] == "/"), None) or min(mounts, key=len)
            try:
                st = os.statvfs(name)
            except OSError:
                continue
            total = st.f_blocks * st.f_frsize
            free = st.f_bavail * st.f_frsize
            used = (st.f_blocks - st.f_bfree) * st.f_frsize
            pct = 100 * used / (used + free) if used + free else 0.0
            ino = 100 * (st.f_files - st.f_ffree) / st.f_files if st.f_files else None
            kname = os.path.basename(os.path.realpath(d["source"]))
            mc = self.mount_cfg.get(name, {})
            warn, crit = mc.get("warn", self.default[0]), mc.get("crit", self.default[1])
            lv = max(level(pct, warn, crit), level(ino, 90, 97))
            others = len(mounts) - 1
            rows.append({"mount": name, "device": kname, "disk": self.tree.get(kname, kname), "fstype": d["fstype"],
                         "size": total, "used": used, "free": free, "pct": pct, "inodes_pct": ino,
                         "inodes": st.f_files, "inodes_used": st.f_files - st.f_ffree, "level": lv,
                         "note": mc.get("note", "") + (f"{' · ' if mc.get('note') else ''}+{others} bind mount"
                                                        f"{'s' if others > 1 else ''}" if others else ""),
                         "configured": name in self.mount_cfg})
        rows.sort(key=lambda r: (not r["configured"], -r["size"]))
        with self.lock:
            self.fs = rows

    def mount_of(self, path: str) -> dict | None:
        """The filesystem row holding `path` (the longest mount prefix)."""
        p = os.path.realpath(path)
        best = None
        for r in self.fs:
            m = r["mount"]
            if (p == m or p.startswith(m.rstrip("/") + "/")) and (best is None or len(m) > len(best["mount"])):
                best = r
        return best

    # -- the slow things, on this thread -------------------------------------------------------------------------------
    def run(self) -> None:
        s = self.cfg["storage"]
        scan_at = 0.0
        while True:
            now = time.monotonic()
            if now - self.smart_at >= float(s["smart_every"]):
                self.smart_at = now
                for name, fn in (("smart", self.smart), ("containers", self.containers), ("games", self.steam_games)):
                    try:
                        fn()
                    except Exception:  # noqa: BLE001
                        log_error(f"storage {name}")
            if s["scan"] and now - scan_at >= float(s["scan_every"]):
                scan_at = now
                try:
                    self.scan()
                except Exception:  # noqa: BLE001
                    log_error("storage scan")
            time.sleep(15)

    def smart(self) -> None:
        if not self.cfg["storage"].get("smart", True) or not shutil.which("busctl"):
            self.disks = [self.disk_row(k, d, {}) for k, d in self.blk.items()]
            return
        objs = busctl("call", UDISKS, "/org/freedesktop/UDisks2", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")
        objs = unwrap(objs["data"][0]) if objs and objs.get("data") else {}
        drive_of: dict[str, str] = {}
        for path, ifaces in objs.items():
            b = ifaces.get(f"{UDISKS}.Block")
            if b and f"{UDISKS}.Partition" not in ifaces and b.get("Drive") not in (None, "/"):
                dev = bytes(x for x in (b.get("Device") or []) if x).decode(errors="replace")
                drive_of[os.path.basename(dev)] = b["Drive"]
        rows = []
        for kname, d in self.blk.items():
            info: dict = {}
            drive = drive_of.get(kname)
            ifaces = objs.get(drive, {}) if drive else {}
            ata, nvme = ifaces.get(f"{UDISKS}.Drive.Ata"), ifaces.get(f"{UDISKS}.NVMe.Controller")
            if nvme is not None:
                info["temp"] = (nvme.get("SmartTemperature") or 0) - 273.15 if nvme.get("SmartTemperature") else None
                info["hours"] = nvme.get("SmartPowerOnHours")
                info["warnings"] = [w for w in (nvme.get("SmartCriticalWarning") or []) if w]
                a = busctl("call", UDISKS, drive, f"{UDISKS}.NVMe.Controller", "SmartGetAttributes", "a{sv}", "0")
                a = unwrap(a["data"][0]) if a and a.get("data") else {}
                info.update(wear=a.get("percent_used"), spare=a.get("avail_spare"), spare_min=a.get("spare_thresh"),
                            written=a.get("total_data_written"), read=a.get("total_data_read"),
                            media_errors=a.get("media_errors"), unsafe=a.get("unsafe_shutdowns"))
            elif ata is not None and ata.get("SmartSupported"):
                info["temp"] = ata["SmartTemperature"] - 273.15 if ata.get("SmartTemperature") else None
                info["hours"] = (ata.get("SmartPowerOnSeconds") or 0) / 3600 or None
                info["failing"] = bool(ata.get("SmartFailing"))
                info["attrs_failing"] = ata.get("SmartNumAttributesFailing") or 0
                info["attrs_failed"] = ata.get("SmartNumAttributesFailedInThePast") or 0
                info["bad"] = ata.get("SmartNumBadSectors") or 0
                a = busctl("call", UDISKS, drive, f"{UDISKS}.Drive.Ata", "SmartGetAttributes", "a{sv}", "0")
                attrs = unwrap(a["data"][0]) if a and a.get("data") else []
                # (id, name, flags, value, worst, threshold, pretty, pretty_unit, expansion)
                by_name = {x[1]: x for x in attrs if isinstance(x, list) and len(x) >= 8}
                for nm in ATA_LIFE_LEFT:
                    if nm in by_name:
                        x = by_name[nm]
                        left = x[3] if nm == "media-wearout-indicator" else x[6]
                        info["wear"] = max(0, 100 - left)
                        break
                info["bad"] = max(info["bad"], sum(by_name[nm][6] for nm in ATA_BAD if nm in by_name and nm != "reported-uncorrect"))
                info["uncorrect"] = by_name["reported-uncorrect"][6] if "reported-uncorrect" in by_name else None
            rows.append(self.disk_row(kname, d, info))
        with self.lock:
            self.disks = rows

    def disk_row(self, kname: str, d: dict, i: dict) -> dict:
        s = self.cfg["storage"]
        tran = (d.get("tran") or "").lower()
        rota = d.get("rota") in (True, "1", 1)
        kind = "NVMe SSD" if tran == "nvme" or kname.startswith("nvme") else "HDD" if rota else "SSD"
        if tran == "usb":
            kind += " (USB)"
        tw, tc = s["disk_temp"]["hdd" if rota else "ssd"]
        ww, wc = s["wear"]
        lv, notes = OK, []
        temp = i.get("temp")
        if temp is not None and temp < 1:   # a drive reporting nonsense (some SATA SSDs report 12°C or 0)
            temp = None
        lv = max(lv, level(temp, tw, tc), level(i.get("wear"), ww, wc))
        if i.get("failing") or i.get("attrs_failing") or i.get("warnings"):
            lv = CRIT
            notes.append("FAILING" if i.get("failing") else
                         f"critical: {', '.join(i['warnings'])}" if i.get("warnings") else f"{i['attrs_failing']} attributes failing")
        if i.get("spare") is not None and i.get("spare_min") is not None and i["spare"] <= i["spare_min"]:
            lv = CRIT
            notes.append(f"spare {i['spare']}% (threshold {i['spare_min']}%)")
        for key, what in (("bad", "bad/reallocated sectors"), ("media_errors", "media errors"), ("attrs_failed", "attributes failed before")):
            if i.get(key):
                lv = max(lv, WARN)
                notes.append(f"{i[key]} {what}")
        mounts = [r["mount"] for r in self.fs if r["disk"] == kname]
        bits = []
        if temp is not None:
            bits.append(f"{temp:.0f}°C")
        if i.get("hours") is not None:
            bits.append(f"{i['hours']:.0f} h on")
        if i.get("wear") is not None:
            bits.append(f"{i['wear']:.0f}% worn")
        if i.get("written"):
            bits.append(f"{gib(i['written'])} written")
        if i.get("unsafe"):
            bits.append(f"{i['unsafe']} unsafe shutdowns")
        if not i:
            bits.append("no SMART data (udisks2 not answering)")
        return {"disk": kname, "model": (d.get("model") or "").strip(), "kind": kind, "size": d.get("size"),
                "mounts": " ".join(mounts), "temp": temp, "hours": i.get("hours"), "wear": i.get("wear"),
                "spare": i.get("spare"), "written": i.get("written"), "read": i.get("read"), "bad": i.get("bad"),
                "media_errors": i.get("media_errors"), "unsafe": i.get("unsafe"), "level": lv,
                "health": "; ".join(notes) if notes else "ok", "summary": " · ".join(bits)}

    def scan(self) -> None:
        s = self.cfg["storage"]
        prefix = ["nice", "-n", "19"] + (["ionice", "-c", "3"] if shutil.which("ionice") else [])
        for root in s["scan"]:
            path = expand(root["path"])
            if not os.path.isdir(path):
                continue
            t = time.monotonic()
            try:
                out = subprocess.run([*prefix, "du", "-xb", "-d", str(int(root.get("depth", 1))), path],
                                     capture_output=True, text=True, timeout=1800).stdout
            except (OSError, subprocess.TimeoutExpired):
                continue
            sizes = {}
            for line in out.splitlines():
                n, _, p = line.partition("\t")
                if n.isdigit():
                    sizes[p] = int(n)
            with self.lock:
                self.paths[path] = {"at": time.time(), "took": time.monotonic() - t, "sizes": sizes,
                                    "depth": int(root.get("depth", 1))}

    def containers(self) -> None:
        if not self.runtime or not shutil.which(self.runtime):
            return
        out = run([self.runtime, "system", "df", "--format", "json"], timeout=60)
        try:
            data = json.loads(out)
            items = data if isinstance(data, list) else [data]
        except ValueError:   # docker: one JSON object per line
            items = [json.loads(ln) for ln in out.splitlines() if ln.strip().startswith("{")]
        rows = []
        for it in items:
            kind = str(it.get("Type", "")).lower().replace("local ", "").replace("build cache", "build-cache")
            count = it.get("Total", it.get("TotalCount"))
            rows.append({"kind": kind, "count": int(count) if str(count or "").isdigit() else None,
                         "active": int(it["Active"]) if str(it.get("Active", "")).isdigit() else None,
                         "size": size(str(it.get("Size", ""))), "reclaimable": size(str(it.get("Reclaimable", "")))})
        graph = run([self.runtime, "info", "--format",
                     "{{.Store.GraphRoot}}" if self.runtime == "podman" else "{{.DockerRootDir}}"]).strip()
        with self.lock:
            self.ctr_df, self.ctr_root = rows, graph

    def steam_games(self) -> None:
        st = self.cfg["steam"]
        if not st.get("enabled"):
            return
        libs = [Path(expand(p)) for p in st.get("libraries") or []]
        for lib in list(libs):   # every library Steam knows, from libraryfolders.vdf
            for m in re.finditer(r'"path"\s+"([^"]+)"', read(lib / "libraryfolders.vdf")):
                cand = Path(m.group(1)) / "steamapps"
                if cand not in libs:
                    libs.append(cand)
        rows, seen = [], set()
        for lib in libs:
            for f in sorted(lib.glob("appmanifest_*.acf")) if lib.is_dir() else []:
                txt = read(f)
                get = lambda k: (m.group(1) if (m := re.search(rf'"{k}"\s+"([^"]*)"', txt)) else "")  # noqa: E731
                appid = get("appid")
                if not appid or appid in seen:
                    continue
                seen.add(appid)
                last = int(get("LastPlayed") or 0)
                rows.append({"game": get("name") or appid, "appid": appid, "size": int(get("SizeOnDisk") or 0),
                             "library": str(lib.parent), "last_played": time.strftime("%Y-%m-%d", time.localtime(last)) if last else "",
                             "last_played_ts": last})
        rows.sort(key=lambda r: -r["size"])
        with self.lock:
            self.games = rows

    # -- what the feeds and the metrics read ----------------------------------------------------------------------
    def space_rows(self) -> tuple[list[dict], str]:
        s = self.cfg["storage"]
        top, small = int(s["top"]), float(s["min"])
        rows: list[dict] = []
        notes = []
        with self.lock:
            paths = dict(self.paths)
        for root, scan in paths.items():
            sizes, depth = scan["sizes"], scan["depth"]
            fs = self.mount_of(root)

            def add(path: str, d: int) -> None:
                n = sizes.get(path, 0)
                rows.append({"item": ("  " * d + ("└ " if d else "") + (os.path.basename(path) if d else path)),
                             "path": path, "depth": d, "size": n, "root": root,
                             "pct": 100 * n / fs["size"] if fs and fs["size"] else None,
                             "mount": fs["mount"] if fs else "", "note": ""})
                if d >= depth:
                    return
                kids = sorted((p for p in sizes if os.path.dirname(p) == path and p != path), key=lambda p: -sizes[p])
                shown = [p for p in kids if sizes[p] >= small][:top]
                for p in shown:
                    add(p, d + 1)
                rest = [p for p in kids if p not in shown]
                if rest:
                    rows.append({"item": "  " * (d + 1) + f"+ {len(rest)} smaller", "path": "", "depth": d + 1,
                                 "size": sum(sizes[p] for p in rest), "root": root, "pct": None,
                                 "mount": fs["mount"] if fs else "", "note": ""})

            add(root, 0)
            ago = (time.time() - scan["at"]) / 60
            notes.append(f"{root} {ago:.0f} min ago ({scan['took']:.0f} s)")
        with self.lock:
            ctr, croot = list(self.ctr_df), self.ctr_root
        if ctr:
            fs = self.mount_of(croot) if croot else None
            total = sum(r["size"] or 0 for r in ctr)
            rows.append({"item": f"{self.runtime} storage", "path": croot, "depth": 0, "size": total, "root": "containers",
                         "pct": 100 * total / fs["size"] if fs and fs["size"] else None, "mount": fs["mount"] if fs else "",
                         "note": f"{gib(sum(r['reclaimable'] or 0 for r in ctr))} reclaimable"})
            for r in ctr:
                rows.append({"item": f"  └ {r['kind']}", "path": "", "depth": 1, "size": r["size"], "root": "containers",
                             "pct": 100 * (r["size"] or 0) / fs["size"] if fs and fs["size"] else None, "mount": fs["mount"] if fs else "",
                             "note": (f"{r['count']} ({r['active']} in use)" if r["count"] is not None else "")
                                     + (f" · {gib(r['reclaimable'])} reclaimable" if r["reclaimable"] else "")})
        scanned = "du " + "; ".join(notes) if notes else ("scanning… (every %d min)" % (int(s["scan_every"]) // 60) if s["scan"] else "")
        return rows, scanned
