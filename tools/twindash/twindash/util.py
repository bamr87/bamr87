"""Small shared helpers: sysfs/proc reads, formatting, ANSI, HTTP, rates. Stdlib only — this runs on the
monitored machine with its system python3 and nothing installed."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

OK, WARN, CRIT = 0, 1, 2
COLOR = {OK: "32", WARN: "33", CRIT: "31"}
WORD = {OK: "[ OK ]", WARN: "[WARN]", CRIT: "[CRIT]"}
BARS = "▁▂▃▄▅▆▇█"
ANSI_RE = re.compile(r"(\x1b\[[0-9;]*m)")
TTY = sys.stdout.isatty()
CACHE = Path.home() / ".cache" / "twindash"


def paint(code: str, s: str) -> str:
    return f"\033[{code}m{s}\033[0m" if TTY and code else s


def read(p: Path | str, default: str = "") -> str:
    try:
        return Path(p).read_text().strip()
    except OSError:
        return default


def num(p: Path | str, scale: float = 1.0) -> float | None:
    try:
        return float(read(p)) / scale
    except ValueError:
        return None


def level(v: float | None, warn: float, crit: float) -> int:
    if v is None:
        return OK
    return CRIT if v >= crit else WARN if v >= warn else OK


def hwmon(name: str) -> Path | None:
    return next((h for h in sorted(Path("/sys/class/hwmon").glob("hwmon*")) if read(h / "name") == name), None)


def temps(h: Path | None) -> dict[str, float]:
    out = {}
    for f in sorted(h.glob("temp*_input")) if h else []:
        v = num(f, 1000)
        if v is not None:
            out[read(f.with_name(f.name.replace("_input", "_label")), f.name)] = v
    return out


# ---- formatting ------------------------------------------------------------------------------------------
def gib(n: float | None) -> str:
    if n is None:
        return "?"
    return f"{n / 2**40:.2f}T" if n >= 2**40 else f"{n / 2**30:.1f}G"


def human(n: float | None) -> str:
    """Counts and rates: 0.3, 12, 1.1K, 443K, 1.1M."""
    if n is None:
        return "—"
    if n < 10:
        return f"{n:.1f}".rstrip("0").rstrip(".") if n != int(n) else f"{n:.0f}"
    for suf in ("", "K", "M", "G", "T"):
        if n < 1000 or suf == "T":
            return f"{n:.0f}{suf}" if suf == "" or n >= 100 else f"{n:.1f}{suf}"
        n /= 1000
    return "?"


def mem(n: float | None) -> str:
    if n is None:
        return "—"
    for suf in ("B", "K", "M", "G", "T"):
        if n < 1024 or suf == "T":
            return f"{n:.0f}{suf}" if suf in "BKM" else f"{n:.1f}{suf}"
        n /= 1024
    return "?"


def rate(n: float | None) -> str:
    return "—" if n is None else mem(n) + "/s"


def ms(v: float | None) -> str:
    if v is None:
        return "—"
    return f"{v:.2f}ms" if v < 1 else f"{v:.1f}ms" if v < 10 else f"{v:.0f}ms"


def short(s: str, n: int) -> str:
    return s if len(s) <= n else s[: max(0, n - 1)] + "…"


def spark(vals, width: int, floor: float) -> str:
    vals = list(vals)[-width:]
    known = [v for v in vals if v is not None]
    if not known:
        return " " * width
    top = max(max(known), floor) or 1
    s = "".join(" " if v is None else BARS[max(0, min(7, int(v / top * 7.999)))] for v in vals)
    return s.rjust(width)


def visible(s: str) -> int:
    return len(ANSI_RE.sub("", s))


def clip(line: str, width: int) -> str:
    """Cut a line to `width` visible columns, keeping its colour codes: a line the terminal wraps pushes the
    rest of the pane down and the bottom off."""
    if visible(line) <= width:
        return line
    out, n = [], 0
    for part in ANSI_RE.split(line):
        if ANSI_RE.fullmatch(part):
            out.append(part)
            continue
        out.append(part[: width - n])
        n += len(out[-1])
        if n >= width:
            break
    return "".join(out) + ("\x1b[0m" if "\x1b[" in line else "")


def wrap(text: str, width: int) -> list[str]:
    """Wrap on ' · ' separators first, then cut."""
    out, line = [], ""
    for part in text.split(" · "):
        cand = f"{line} · {part}" if line else part
        if len(cand) <= width or not line:
            line = cand
        else:
            out.append(line)
            line = part
    out.append(line)
    return [short(x, width) for x in out]


def term_size(default: tuple[int, int] = (120, 40)) -> os.terminal_size:
    try:
        return os.get_terminal_size(sys.stdout.fileno())   # the tty itself, not $COLUMNS (tmux panes inherit it)
    except OSError:
        return os.terminal_size(default)


class Guard:
    """Keeps a pane alive through one bad sample: the last good frame stays up, the error shows in red on top for
    a minute and its traceback goes to ~/.cache/twindash/errors.log. (A dead pane only says so after the fact.)"""

    LOG = CACHE / "errors.log"

    def __init__(self, name: str) -> None:
        self.name, self.frame, self.at, self.msg = name, [], 0.0, ""

    def draw(self, fn, height: int) -> list[str]:
        try:
            self.frame = fn()
        except Exception as e:  # noqa: BLE001
            self.at, self.msg = time.time(), f"{type(e).__name__}: {e}"
            log_error(self.name)
        if time.time() - self.at < 60:
            when = time.strftime("%H:%M:%S", time.localtime(self.at))
            return [paint("1;31", f"{when} {self.name} skipped a sample: {self.msg} — {self.LOG}")] + self.frame[: height - 1]
        return self.frame[:height]


def log_error(where: str) -> None:
    try:
        Guard.LOG.parent.mkdir(parents=True, exist_ok=True)
        with Guard.LOG.open("a") as f:
            f.write(f"{time.strftime('%F %T')} {where}\n{traceback.format_exc()}\n")
    except OSError:
        pass


# ---- processes and HTTP ----------------------------------------------------------------------------------
def run(cmd: list[str], timeout: float = 8) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def http(url: str, timeout: float = 2.0, body: dict | None = None) -> tuple[int, bytes, float]:
    """(status, body, seconds). Status 0 = connection refused / timeout."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"content-type": "application/json"} if data else {})
    t = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), time.monotonic() - t
    except urllib.error.HTTPError as e:
        return e.code, e.read(), time.monotonic() - t
    except (OSError, ValueError):
        return 0, b"", time.monotonic() - t


def jget(url: str, timeout: float = 2.0, body: dict | None = None):
    st, raw, _ = http(url, timeout, body)
    if not st:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def prom_sum(text: str, name: str, skip: str | None = None) -> float | None:
    """Sum of a Prometheus text-format metric's series (skipping series whose label set contains `skip`)."""
    total, seen = 0.0, False
    for line in text.splitlines():
        if line.startswith(name) and len(line) > len(name) and line[len(name)] in "{ ":
            if skip and skip in line:
                continue
            try:
                total += float(line.rsplit(" ", 1)[1])
                seen = True
            except (IndexError, ValueError):
                pass
    return total if seen else None


class Counter:
    """Rates from monotonically increasing counters, per key. A counter that went down (a restart) gives no rate."""

    def __init__(self) -> None:
        self.prev: dict[str, tuple[float, float]] = {}

    def rate(self, key: str, value: float | None) -> float | None:
        if value is None:
            return None
        now = time.monotonic()
        prev, self.prev[key] = self.prev.get(key), (now, value)
        if not prev or now - prev[0] <= 0 or value < prev[1]:
            return None
        return (value - prev[1]) / (now - prev[0])
