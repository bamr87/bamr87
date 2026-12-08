"""Board → terminal. The same boards Grafana shows, from the same queries: PromQL against the machine's Prometheus
(instant for stats without a graph and tables, query_range for charts and sparklines) and the exporter's live JSON
for Live panels. Stdlib only; runs on the machine (inside the tmux session) or on a workstation through a tunnel.

Keys: 1-9 / Tab / ← → boards · j k ↑ ↓ scroll · space b / PgDn PgUp page · g G top/bottom · [ ] time range ·
r refresh now · q quit
"""
from __future__ import annotations

import json
import math
import os
import re
import select
import signal
import sys
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import boards as boards_mod
from .spec import Bars, Board, Col, Live, Panel, Series, Stat, Table
from .util import ANSI_RE, clip, human, log_error, mem, visible

RANGES = ["5m", "15m", "30m", "1h", "3h", "6h", "12h", "24h", "2d", "7d", "30d"]
# Grafana's classic palette, as 256-colour codes
PALETTE = [107, 178, 80, 209, 167, 33, 133, 98, 65, 172, 74, 168, 142, 39, 205, 150]
NAMED = {"green": 77, "red": 203, "orange": 208, "blue": 75, "purple": 141, "yellow": 178, "#EAB839": 178,
         "text": 250, "dark-red": 160, "semi-dark-green": 71}
BRAILLE = [[0x01, 0x08], [0x02, 0x10], [0x04, 0x20], [0x40, 0x80]]
BLOCKS = "▁▂▃▄▅▆▇█"
COLOR = True


def c256(code: int, s: str, bold: bool = False) -> str:
    if not COLOR:
        return s
    return f"\033[{'1;' if bold else ''}38;5;{code}m{s}\033[0m"


def named(color: str, s: str, bold: bool = False) -> str:
    return c256(NAMED.get(color, 250), s, bold)


def dim(s: str) -> str:
    return f"\033[2m{s}\033[0m" if COLOR else s


def bold(s: str) -> str:
    return f"\033[1m{s}\033[0m" if COLOR else s


def pad(s: str, w: int) -> str:
    s = clip(s, w)
    return s + " " * (w - visible(s))


def seconds(span: str) -> float:
    m = re.fullmatch(r"(?:now-)?(\d+(?:\.\d+)?)([smhdwy])", span.strip())
    if not m:
        return 1800.0
    return float(m.group(1)) * {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800, "y": 31536000}[m.group(2)]


# ---- units, as Grafana names them -------------------------------------------------------------------------------
def fmt(unit: str, v, decimals: int | None = None) -> str:
    if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))):
        return "—"
    if isinstance(v, str):
        return v
    neg, a = v < 0, abs(v)
    sign = "-" if neg else ""

    def d(x: float, default: int) -> str:
        n = decimals if decimals is not None else default
        return f"{x:.{n}f}"

    if unit in ("percent",):
        return sign + d(a, 1 if a < 10 else 0) + "%"
    if unit == "percentunit":
        return sign + d(a * 100, 1 if a < 0.1 else 0) + "%"
    if unit == "bytes":
        return sign + mem(a)
    if unit == "Bps":
        return sign + mem(a) + "/s"
    if unit == "bps":
        for div, suf in ((1e9, "Gb/s"), (1e6, "Mb/s"), (1e3, "kb/s")):
            if a >= div:
                return sign + f"{a / div:.{1 if a / div < 10 else 0}f}{suf}"
        return sign + f"{a:.0f}b/s"
    if unit == "s":
        if a < 1:
            return sign + d(a * 1000, 1 if a < 0.01 else 0) + "ms"
        return sign + d(a, 1 if a < 10 else 0) + "s"
    if unit == "ms":
        return sign + d(a, 2 if a < 1 else 1 if a < 10 else 0) + "ms"
    if unit == "celsius":
        return sign + d(a, 0) + "°C"
    if unit == "watt":
        return sign + d(a, 0) + "W"
    if unit == "rotrpm":
        return sign + d(a, 0) + "rpm"
    if unit == "mhz":
        return sign + (f"{a / 1000:.2f}GHz" if a >= 1000 else d(a, 0) + "MHz")
    if unit in ("ops", "reqps", "pps"):
        return sign + human(a) + {"ops": "/s", "reqps": " req/s", "pps": " p/s"}[unit]
    if unit == "currencyUSD":
        return sign + "$" + (human(a) if a >= 1000 else d(a, 2))
    if unit == "dtdurations":
        dd, h, m = int(a // 86400), int(a % 86400 // 3600), int(a % 3600 // 60)
        return f"{dd}d {h}h" if dd else f"{h}h {m}m"
    if decimals is not None:
        return sign + human(a) if a >= 1000 else sign + f"{a:.{decimals}f}"
    return sign + human(a)


def threshold(p: Stat, v: float | None) -> str:
    color = p.base
    if v is not None:
        for at, c in sorted(p.steps):
            if v >= at:
                color = c
    return color


def legend_text(fmt_: str, labels: dict) -> str:
    if not fmt_:
        return "{" + ", ".join(f'{k}="{v}"' for k, v in labels.items() if k != "__name__") + "}" if labels else "value"
    return re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: str(labels.get(m.group(1), "")), fmt_)


# ---- data sources -------------------------------------------------------------------------------------------------
class Source:
    def __init__(self, prom: str, exporter: str, scrape: float) -> None:
        self.prom, self.exporter, self.scrape = prom.rstrip("/"), exporter.rstrip("/"), scrape

    def _get(self, url: str, data: dict | None = None, timeout: float = 8.0):
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        req = urllib.request.Request(url, data=body)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            try:
                return json.loads(e.read())
            except ValueError:
                raise RuntimeError(f"HTTP {e.code}") from None

    def macros(self, expr: str, step: float, rng: float) -> str:
        ri = max(step + self.scrape, 4 * self.scrape)
        return (expr.replace("$__rate_interval", f"{int(ri)}s").replace("$__interval", f"{int(step)}s")
                .replace("$__range", f"{int(rng)}s"))

    def instant(self, expr: str, rng: float) -> list[tuple[dict, float]]:
        r = self._get(f"{self.prom}/api/v1/query", {"query": self.macros(expr, self.scrape, rng)})
        if r.get("status") != "success":
            raise RuntimeError(r.get("error", "query failed")[:200])
        res = r["data"]["result"]
        if r["data"]["resultType"] == "scalar":
            return [({}, float(res[1]))]
        return [(s["metric"], float(s["value"][1])) for s in res]

    def range(self, expr: str, rng: float, step: float, end: float | None = None) -> list[tuple[dict, list[tuple[float, float]]]]:
        end = end or time.time()
        step = max(step, 1.0)
        end = math.floor(end / step) * step
        r = self._get(f"{self.prom}/api/v1/query_range", {"query": self.macros(expr, step, rng), "start": f"{end - rng:.0f}",
                                                         "end": f"{end:.0f}", "step": f"{step:.0f}"})
        if r.get("status") != "success":
            raise RuntimeError(r.get("error", "query failed")[:200])
        return [(s["metric"], [(float(t), float(v)) for t, v in s["values"]]) for s in r["data"]["result"]]

    def live(self, feed: str) -> dict:
        return self._get(f"{self.exporter}/api/live/{feed}", timeout=5.0)


# ---- widgets: each returns exactly `h` lines of exactly `w` visible columns -------------------------------------
def box(title: str, extra: str, body: list[str], w: int, h: int, err: str = "") -> list[str]:
    iw = w - 2
    t = f" {title} " if title else ""
    ex = f" {extra} " if extra else ""
    room = iw - len(ex)
    t = t if len(t) <= room else " " + t[1: max(1, room - 2)] + "… "
    fill = max(0, iw - len(t) - len(ex))
    top = dim("╭") + bold(t) + dim("─" * fill) + dim(ex) + dim("╮")
    lines = [top]
    if err:
        body = [named("red", e) for e in wrap_plain(err, iw)] + body
    for i in range(h - 2):
        lines.append(dim("│") + pad(body[i] if i < len(body) else "", iw) + dim("│"))
    lines.append(dim("╰" + "─" * iw + "╯"))
    return lines


def wrap_plain(s: str, w: int) -> list[str]:
    return [s[i:i + w] for i in range(0, len(s), max(1, w))][:3]


def stat_body(p: Stat, data, iw: int) -> list[str]:
    if data is None:
        return [dim("…")]
    series = data
    if not series:
        return [dim("no data")]
    vals = []
    for labels, pts in series:
        last = next((v for _, v in reversed(pts) if not math.isnan(v)), None) if isinstance(pts, list) else pts
        vals.append((labels, pts, last))
    out = []
    parts = []
    for labels, _, last in vals[:4]:
        text, color = fmt(p.unit, last, p.decimals), threshold(p, last)
        if last is not None and p.mappings:
            key = str(int(last)) if float(last).is_integer() else str(last)
            if key in p.mappings:
                text, color = p.mappings[key]
        name = legend_text(p.legend, labels) if (len(vals) > 1 and p.legend) else ""
        parts.append((name + " " if name else "") + named(color, text, bold=True))
    out.append(" " + " · ".join(parts))
    if p.graph and isinstance(vals[0][1], list):
        pts = [v for _, v in vals[0][1]]
        out.append(" " + sparkline(pts, iw - 2, threshold(p, vals[0][2])))
    return out


PARTS = " ▏▎▍▌▋▊▉█"


def bar(frac: float, w: int, color: str) -> str:
    """A horizontal bar `w` cells wide, in eighths, the unfilled part as a dim track."""
    frac = max(0.0, min(1.0, frac))
    eighths = round(frac * w * 8)
    full, part = divmod(eighths, 8)
    filled = "█" * full + (PARTS[part] if part and full < w else "")
    return named(color, filled) + dim("░" * (w - len(filled)))


def step_color(steps: list[tuple[float, str]], base: str, v: float | None) -> str:
    color = base
    if v is not None:
        for at, c in sorted(steps):
            if v >= at:
                color = c
    return color


def bars_body(p: Bars, data, iw: int) -> list[str]:
    if data is None:
        return [dim("…")]
    if not data:
        return [dim("no data")]
    items = [(legend_text(lg, labels), v) for labels, lg, v in data]
    nw = min(max(len(n) for n, _ in items), max(8, iw // 3))
    vals = [fmt(p.unit, v, p.decimals) for _, v in items]
    vw = max(len(v) for v in vals)
    bw = max(4, iw - nw - vw - 3)
    out = []
    for (name, v), vs in zip(items, vals):
        color = step_color(p.steps, p.base, v)
        frac = (v - p.min) / ((p.max - p.min) or 1) if v is not None else 0
        out.append(f" {short_s(name, nw):<{nw}} {bar(frac, bw, color)} {named(color, f'{vs:>{vw}}')}")
    return out


def sparkline(vals: list[float], w: int, color: str) -> str:
    vals = [None if (v is None or math.isnan(v)) else v for v in vals]
    if len(vals) > w:   # bucket to the width, keeping each bucket's max
        n = len(vals)
        vals = [max((v for v in vals[i * n // w:(i + 1) * n // w] if v is not None), default=None) for i in range(w)]
    known = [v for v in vals if v is not None]
    if not known:
        return ""
    lo, hi = min(0.0, min(known)), max(known)
    span = (hi - lo) or 1.0
    s = "".join(" " if v is None else BLOCKS[max(0, min(7, int((v - lo) / span * 7.999)))] for v in vals)
    return named(color, s.rjust(w))


class Canvas:
    """Braille canvas: 2×4 dots per cell, a colour per cell."""

    def __init__(self, cw: int, ch: int) -> None:
        self.cw, self.ch = max(1, cw), max(1, ch)
        self.W, self.H = self.cw * 2, self.ch * 4
        self.bits = [[0] * self.cw for _ in range(self.ch)]
        self.col = [[-1] * self.cw for _ in range(self.ch)]

    def dot(self, x: int, y: int, color: int) -> None:
        if 0 <= x < self.W and 0 <= y < self.H:
            cy, cx = y // 4, x // 2
            self.bits[cy][cx] |= BRAILLE[y % 4][x % 2]
            self.col[cy][cx] = color

    def vline(self, x: int, y0: int, y1: int, color: int) -> None:
        for y in range(min(y0, y1), max(y0, y1) + 1):
            self.dot(x, y, color)

    def lines(self) -> list[str]:
        out = []
        for cy in range(self.ch):
            row, cur, run = [], None, []
            for cx in range(self.cw):
                ch = chr(0x2800 + self.bits[cy][cx]) if self.bits[cy][cx] else " "
                c = self.col[cy][cx] if self.bits[cy][cx] else -1
                if c != cur and run:
                    row.append(c256(cur, "".join(run)) if cur is not None and cur >= 0 else "".join(run))
                    run = []
                cur = c
                run.append(ch)
            if run:
                row.append(c256(cur, "".join(run)) if cur is not None and cur >= 0 else "".join(run))
            out.append("".join(row))
        return out


def series_body(p: Series, data, iw: int, ih: int, rng: float, end: float) -> list[str]:
    if data is None:
        return [dim("…")]
    if not data:
        return [dim("no data")]
    mirror = re.compile(p.mirror) if p.mirror else None
    right = re.compile(p.right) if p.right else None
    ss = []   # (name, color, pts, mirrored, right)
    for i, (labels, target_legend, pts) in enumerate(data):
        name = legend_text(target_legend, labels)
        ss.append({"name": name, "color": PALETTE[i % len(PALETTE)], "pts": pts,
                   "mirror": bool(mirror and mirror.fullmatch(name)), "right": bool(right and right.fullmatch(name)),
                   "last": next((v for _, v in reversed(pts) if not math.isnan(v)), None)})
    # legend layout: right column when asked and wide enough, else lines below
    right_legend = p.legend == "right" and iw >= 70
    lw = min(38, iw // 3) if right_legend else 0
    cw = iw - lw - (1 if lw else 0)
    if p.legend == "hidden":
        leg_lines = 1
    elif right_legend:
        leg_lines = 0
    else:
        leg_lines = min(max(1, ih // 4), legend_rows(ss, p, cw))
    ch = max(2, ih - leg_lines)
    cv = Canvas(cw, ch)
    start = end - rng

    def xpos(t: float) -> int:
        return round((t - start) / rng * (cv.W - 1)) if rng else 0

    prim = [s for s in ss if not s["right"]]
    # stacking: cumulative values per timestamp, in series order
    if p.stack:
        acc: dict[float, float] = {}
        for s in prim:
            new = []
            for t, v in s["pts"]:
                base = acc.get(t, 0.0)
                top = base + (0.0 if math.isnan(v) else v)
                new.append((t, base, top))
                acc[t] = top
            s["stack"] = new
    vals_up = [v for s in prim if not s["mirror"] for v in ([x[2] for x in s["stack"]] if p.stack else [v for _, v in s["pts"]])
               if not math.isnan(v)]
    vals_dn = [v for s in prim if s["mirror"] for _, v in s["pts"] if not math.isnan(v)]
    hi = max(vals_up + [0.0]) if p.max is None else p.max
    if p.max is None and vals_up:
        hi = max(vals_up) * 1.05 or 1.0
    lo_data = min(vals_up + [0.0]) if not vals_dn else -max(vals_dn) * 1.05
    lo = lo_data if p.min is None else min(p.min, lo_data) if vals_dn else p.min
    if vals_dn:
        top = max(abs(hi), abs(lo)) or 1.0
        hi, lo = top, -top
    if hi <= lo:
        hi = lo + 1.0

    def ypos(v: float, a: float = lo, b: float = hi) -> int:
        return cv.H - 1 - round((v - a) / ((b - a) or 1.0) * (cv.H - 1))

    zero = ypos(0.0) if lo <= 0 <= hi else cv.H - 1
    single = len(prim) == 1 and p.fill > 0
    filled = p.stack or single or bool(vals_dn) or p.bars
    for s in prim:
        sign = -1.0 if s["mirror"] else 1.0
        prev = None
        if p.stack:
            for t, base, top in s["stack"]:
                x = xpos(t)
                cv.vline(x, ypos(sign * base), ypos(sign * top), s["color"])
            continue
        if p.bars:
            n = max(1, len(s["pts"]))
            bw = max(1, cv.W // n - 1)
            for t, v in s["pts"]:
                if math.isnan(v):
                    continue
                x = xpos(t)
                for dx in range(bw):
                    cv.vline(x + dx - bw // 2, zero, ypos(sign * v), s["color"])
            continue
        for t, v in s["pts"]:
            if math.isnan(v):
                prev = None
                continue
            x, y = xpos(t), ypos(sign * v)
            if filled:
                cv.vline(x, zero, y, s["color"])
            if prev is not None:
                px, py = prev
                for xx in range(px + 1, x + 1):   # connect: interpolate across skipped columns
                    yy = round(py + (y - py) * (xx - px) / max(1, x - px))
                    if filled:
                        cv.vline(xx, zero, yy, s["color"])
                    cv.vline(xx, round(py + (y - py) * (xx - 1 - px) / max(1, x - px)), yy, s["color"])
            cv.dot(x, y, s["color"])
            prev = (x, y)
    for s in ss:   # right-axis series: their own scale, a line
        if not s["right"]:
            continue
        rv = [v for _, v in s["pts"] if not math.isnan(v)]
        if not rv:
            continue
        rhi = max(rv) * 1.05 or 1.0
        prev = None
        for t, v in s["pts"]:
            if math.isnan(v):
                prev = None
                continue
            x, y = xpos(t), ypos(v, 0.0, rhi)
            if prev:
                cv.vline(x, prev[1], y, s["color"])
            cv.dot(x, y, s["color"])
            prev = (x, y)
    chart = cv.lines()
    # y labels on the chart's right edge
    top_l = fmt(p.unit, hi, p.decimals)
    bot_l = fmt(p.unit, abs(lo) if vals_dn else lo, p.decimals)
    if vals_dn:
        top_l, bot_l = "↑" + top_l, "↓" + bot_l
    chart[0] = overlay(chart[0], top_l, cw)
    if ch > 1:
        chart[-1] = overlay(chart[-1], bot_l, cw)
    body = chart
    if right_legend:
        leg = legend_column(ss, p, lw)
        body = [pad(chart[i] if i < len(chart) else "", cw) + " " + (leg[i] if i < len(leg) else "") for i in range(ch)]
    elif p.legend == "hidden":
        body = body + [legend_summary(ss, p, iw)]
    else:
        body = body + legend_lines(ss, p, iw, leg_lines)
    return body


def overlay(line: str, label: str, w: int) -> str:
    plain = ANSI_RE.sub("", line)
    if len(label) + 1 >= w:
        return line
    keep = w - len(label) - 1
    # rebuild: the coloured prefix up to `keep` columns, then the label
    return clip(line, keep) + " " * max(0, keep - min(keep, len(plain))) + " " + dim(label)


def entry(s: dict, p: Series) -> tuple[str, int]:
    unit = p.right_unit if s["right"] and p.right_unit else p.unit
    val = fmt(unit, s["last"], p.decimals)
    text = f"{s['name']} {val}"
    return c256(s["color"], "●") + " " + text, len(text) + 2


def legend_rows(ss: list[dict], p: Series, w: int) -> int:
    rows, cur = 1, 0
    for s in ss:
        _, n = entry(s, p)
        if cur and cur + 2 + n > w:
            rows, cur = rows + 1, 0
        cur += (2 if cur else 0) + n
    return rows


def legend_lines(ss: list[dict], p: Series, w: int, n_lines: int) -> list[str]:
    lines, cur, curw = [], [], 0
    order = sorted(ss, key=lambda s: -(s["last"] or 0)) if len(ss) > 6 else ss
    shown = 0
    for s in order:
        txt, n = entry(s, p)
        if curw and curw + 2 + n > w:
            lines.append("  ".join(cur))
            cur, curw = [], 0
            if len(lines) == n_lines:
                break
        cur.append(txt)
        curw += (2 if curw else 0) + n
        shown += 1
    if cur and len(lines) < n_lines:
        lines.append("  ".join(cur))
    if shown < len(ss) and lines:
        more = dim(f" +{len(ss) - shown}")
        lines[-1] = clip(lines[-1], w - visible(more)) + more
    return lines


def legend_column(ss: list[dict], p: Series, w: int) -> list[str]:
    out = []
    for s in sorted(ss, key=lambda s: -(s["last"] or 0)):
        unit = p.right_unit if s["right"] and p.right_unit else p.unit
        val = fmt(unit, s["last"], p.decimals)
        name = s["name"][: max(1, w - len(val) - 3)]
        out.append(c256(s["color"], "●") + " " + name + " " * max(1, w - len(name) - len(val) - 2) + val)
    return out


def legend_summary(ss: list[dict], p: Series, w: int) -> str:
    top = sorted((s for s in ss if s["last"] is not None), key=lambda s: -s["last"])[:4]
    txt = " · ".join(f"{s['name']} {fmt(p.unit, s['last'], p.decimals)}" for s in top)
    return dim(f"{len(ss)} series" + (f" · top: {txt}" if txt else ""))


def cell(c: Col, row: dict) -> tuple[str, str]:
    """(text, colour or '') for one table cell."""
    v = row.get(c.key)
    color = ""
    if c.map:
        key = str(int(v)) if isinstance(v, (int, float)) and not isinstance(v, bool) and float(v).is_integer() else str(v)
        if key in c.map:
            text, color = c.map[key]
            return text, color
    if c.unit and isinstance(v, (int, float)):
        text = fmt(c.unit, v)
    elif isinstance(v, float):
        text = human(v) if abs(v) >= 10 else f"{v:.1f}"
    elif v is None:
        text = "—" if c.unit else ""
    else:
        text = str(v)
    if c.level:
        lv = row.get(c.level)
        color = {0: "", 1: "yellow", 2: "red", -1: ""}.get(lv if isinstance(lv, int) else -9, "")
    return text, color


LEVEL_WORD = {0: ("[ OK ]", "green"), 1: ("[WARN]", "yellow"), 2: ("[CRIT]", "red")}


def live_body(p: Live, data, iw: int, ih: int) -> list[str]:
    if data is None:
        return [dim("…")]
    rows = data.get("rows") or []
    out: list[str] = []
    if p.style == "verdicts":
        if data.get("title"):
            out.append(bold(data["title"]))
        cw = max([len(str(r.get("check", ""))) for r in rows] + [5])
        for r in rows:
            word, color = LEVEL_WORD.get(r.get("level"), ("[ ?? ]", "text"))
            out.append(named(color, word) + f" {str(r.get('check', '')):<{cw}} {r.get('text', '')}")
        if rows:
            worst = max(r.get("level", 0) for r in rows)
            word, color = LEVEL_WORD.get(worst, ("[ ?? ]", "text"))
            if len(out) < ih:
                out.append("")
                out.append(f"overall {named(color, word)}")
        return out
    if p.style == "log":
        for r in rows[: ih]:
            prio = str(r.get("priority", ""))
            color = "red" if r.get("level") == 2 else "yellow"
            out.append(dim(str(r.get("time", ""))) + " " + named(color, f"{prio:<7}") + " "
                       + bold(short_s(str(r.get("unit", "")), 24)) + " " + str(r.get("message", "")).replace("\n", " "))
        return out or [dim("nothing at this priority")]
    cols = [c for c in p.cols if not c.wide or iw >= c.wide]
    cells = [[cell(c, r) for c in cols] for r in rows]
    widths = []
    for i, c in enumerate(cols):
        hdr = c.header if c.header else ""
        if c.bar:
            widths.append(max(len(hdr), 16))
            continue
        natural = max([len(hdr)] + [len(t) for t in (row[i][0] for row in cells)])
        widths.append(min(natural, 12) if (c.unit or c.map) else min(natural, 40))
    # a trailing text column (an app summary, a message) takes what's left; text columns shrink when it doesn't fit
    total = sum(widths) + len(widths) - 1
    text_cols = [i for i, c in enumerate(cols) if not (c.unit or c.map)]
    if text_cols:
        if total < iw and text_cols[-1] == len(cols) - 1:
            widths[-1] += iw - total
        while sum(widths) + len(widths) - 1 > iw:
            shrinkable = [i for i in text_cols if widths[i] > 8]
            if not shrinkable:
                break
            j = max(shrinkable, key=lambda i: widths[i])
            widths[j] -= 1
    head = " ".join(f"{c.header:>{widths[i]}}" if (c.unit and c.header) else f"{c.header:<{widths[i]}}"
                    for i, c in enumerate(cols))
    out.append(bold(head))
    for r, row in zip(rows, cells):
        parts = []
        for i, (text, color) in enumerate(row):
            c = cols[i]
            if c.bar:
                v = r.get(c.key)
                lv = r.get(c.level) if c.level else None
                bc = {1: "yellow", 2: "red"}.get(lv, "green") if c.level else step_color(c.steps, "green", v)
                parts.append(bar((v or 0) / 100, widths[i] - 5, bc) + named(bc, f"{fmt('percent', v):>5}") if v is not None
                             else " " * widths[i])
                continue
            t = short_s(text, widths[i])
            t = f"{t:>{widths[i]}}" if c.unit else f"{t:<{widths[i]}}"
            parts.append(named(color, t) if color else t)
        out.append(" ".join(parts))
    for extra in ("idle", "loopback_only", "note"):
        if data.get(extra):
            out.append(dim(str(data[extra])))
    return out


def short_s(s: str, n: int) -> str:
    return s if len(s) <= n else s[: max(0, n - 1)] + "…"


def table_body(p: Table, data, iw: int) -> list[str]:
    if data is None:
        return [dim("…")]
    rows = [dict(labels, Value=v) for labels, v in data]
    if p.sort:
        rows.sort(key=lambda r: (float(r.get(p.sort, 0)) if p.sort in p.numeric else str(r.get(p.sort, ""))))
    cols = [Col(key=k, header=h, map=p.colors.get(k, {})) for k, h in p.columns.items()]
    return live_body(Live(title=p.title, feed="", cols=cols), {"rows": rows}, iw, 999)


# ---- the screen -----------------------------------------------------------------------------------------------------
class Item:
    __slots__ = ("panel", "x", "y", "w", "h")

    def __init__(self, panel: Panel, x: int, y: int, w: int, h: int) -> None:
        self.panel, self.x, self.y, self.w, self.h = panel, x, y, w, h


def panel_lines(p: Panel, live_rows: int = 0) -> int:
    if isinstance(p, Stat):
        return 4 if p.graph else 3
    if isinstance(p, Series):
        return max(7, round(p.h * 1.15))
    if isinstance(p, Bars):
        return min(max(live_rows, 1), max(3, round(p.h * 1.6))) + 2
    cap = p.limit if isinstance(p, Live) and p.limit else max(3, round(p.h * 1.6))
    return min(max(live_rows, 1), cap) + 3


def layout(board: Board, width: int, live_rows: dict[int, int]) -> tuple[list[tuple[int, str]], list[Item], int]:
    """Rows of panels → positions in character cells. Narrow terminals use a 12-column grid (panels twice as wide)."""
    scale = 1 if width >= 110 else 2
    titles, items = [], []
    y = 0
    for row in board.rows:
        if row.title:
            titles.append((y, row.title))
            y += 1
        line: list[Panel] = []
        lines: list[list[Panel]] = []
        x = 0
        for p in row.panels:
            pw = min(24, p.w * scale)
            if x + pw > 24 and line:
                lines.append(line)
                line, x = [], 0
            line.append(p)
            x += pw
        if line:
            lines.append(line)
        for line in lines:
            total = sum(min(24, p.w * scale) for p in line)
            # widths in characters, proportional, the last one absorbing rounding; a short line stretches to full width
            cx, acc = 0, 0
            h = max(panel_lines(p, live_rows.get(id(p), 0)) for p in line)
            for i, p in enumerate(line):
                acc += min(24, p.w * scale)
                right_edge = width if i == len(line) - 1 else round(acc / total * width)
                items.append(Item(p, cx, y, right_edge - cx, h))
                cx = right_edge
            y += h
    return titles, items, y


class App:
    def __init__(self, cfg: dict, boards: list[Board], src: Source, start: str | None = None) -> None:
        self.cfg, self.boards, self.src = cfg, boards, src
        self.cur = next((i for i, b in enumerate(boards) if b.key == start), 0)
        rng = cfg["terminal"]["range"]
        self.rng_i = RANGES.index(rng) if rng in RANGES else 2
        self.refresh = float(cfg["terminal"]["refresh"])
        self.scroll = 0
        self.cache: dict[int, dict] = {}     # id(panel) → {at, data, err, key}
        self.inflight: set[int] = set()
        self.pool = ThreadPoolExecutor(max_workers=8)
        self.lock = threading.Lock()
        self.dirty = threading.Event()
        self.items: list[Item] = []
        self.view = (0, 0)
        self.live_rows: dict[int, int] = {}
        self.stop = False

    @property
    def board(self) -> Board:
        return self.boards[self.cur]

    @property
    def rng(self) -> float:
        return seconds(RANGES[self.rng_i])

    # -- fetching -------------------------------------------------------------------------------------------------
    def inner(self, it: Item) -> tuple[int, int]:
        return it.w - 2, it.h - 2

    def fetch(self, it: Item) -> None:
        p = it.panel
        iw, ih = self.inner(it)
        key = (self.board.key, self.rng_i, iw)
        try:
            if isinstance(p, Stat):
                if p.graph:
                    data = self.src.range(p.expr, self.rng, max(self.src.scrape, self.rng / max(10, iw - 2)))
                else:
                    data = [(lb, v) for lb, v in self.src.instant(p.expr, self.rng)]
                end = time.time()
            elif isinstance(p, Series):
                rng = seconds(p.time_from) if p.time_from else self.rng
                cw = iw - (min(38, iw // 3) + 1 if p.legend == "right" and iw >= 70 else 0)
                step = seconds(p.interval) if p.interval else max(self.src.scrape, rng / max(10, cw * 2))
                end = time.time()
                data = []
                for t in p.targets:
                    for labels, pts in self.src.range(t.expr, rng, step, end):
                        data.append((labels, t.legend, pts))
                end = math.floor(end / max(step, 1.0)) * max(step, 1.0)
            elif isinstance(p, Bars):
                data = [(lb, t.legend, v) for t in p.targets for lb, v in self.src.instant(t.expr, self.rng)]
                end = time.time()
                self.live_rows[id(p)] = len(data)
            elif isinstance(p, Table):
                data, end = self.src.instant(p.expr, self.rng), time.time()
            else:
                data, end = self.src.live(p.feed), time.time()
                self.live_rows[id(p)] = len(data.get("rows") or []) + (1 if data.get("title") else 0) + \
                    sum(1 for k in ("idle", "loopback_only") if data.get(k)) + (2 if p.style == "verdicts" else 0)
            entry_ = {"at": time.monotonic(), "data": data, "err": "", "key": key, "end": end}
        except Exception as e:  # noqa: BLE001
            old = self.cache.get(id(p), {})
            entry_ = {"at": time.monotonic(), "data": old.get("data"), "err": f"{type(e).__name__}: {e}"[:160], "key": key,
                      "end": old.get("end", time.time())}
            log_error(f"tui {self.board.key}/{p.title}")
        with self.lock:
            self.cache[id(p)] = entry_
            self.inflight.discard(id(p))
        self.dirty.set()

    def schedule(self, force: bool = False) -> None:
        now = time.monotonic()
        top, bottom = self.view
        for it in self.items:
            p = it.panel
            if id(p) in self.inflight:
                continue
            c = self.cache.get(id(p))
            visible_ = it.y < bottom and it.y + it.h > top
            ttl = self.refresh if visible_ else self.refresh * 4
            if isinstance(p, Stat) and not p.graph:
                ttl *= 2
            key = (self.board.key, self.rng_i, it.w - 2)
            if force or not c or c["key"] != key or now - c["at"] >= ttl:
                self.inflight.add(id(p))
                self.pool.submit(self.fetch, it)

    # -- drawing -------------------------------------------------------------------------------------------------
    def render_board(self, width: int) -> list[str]:
        titles, items, total = layout(self.board, width, self.live_rows)
        self.items = items
        canvas: list[list[tuple[int, list[str]]]] = [[] for _ in range(total)]
        for y, t in titles:
            canvas[y].append((0, [dim("── ") + bold(t) + dim(" " + "─" * max(0, width - len(t) - 4))]))
        for it in items:
            lines = self.panel_box(it)
            for i, ln in enumerate(lines):
                if it.y + i < total:
                    canvas[it.y + i].append((it.x, [ln]))
        out = []
        for parts in canvas:
            parts.sort(key=lambda x: x[0])
            out.append("".join(p[1][0] for p in parts))
        return out

    def panel_box(self, it: Item) -> list[str]:
        p = it.panel
        iw, ih = self.inner(it)
        c = self.cache.get(id(p)) or {}
        data, err = c.get("data"), c.get("err", "")
        extra = ""
        try:
            if isinstance(p, Stat):
                body = stat_body(p, data, iw)
            elif isinstance(p, Series):
                rng = seconds(p.time_from) if p.time_from else self.rng
                extra = p.time_from or RANGES[self.rng_i]
                body = series_body(p, data, iw, ih, rng, c.get("end", time.time())) if data is not None else [dim("…")]
            elif isinstance(p, Bars):
                body = bars_body(p, data, iw)
            elif isinstance(p, Table):
                body = table_body(p, data, iw)
            else:
                body = live_body(p, data, iw, ih)
                if data is not None:
                    n = len(data.get("rows") or [])
                    room = ih - (1 if p.style == "table" else 0)
                    if n > room and p.style != "log":
                        extra = f"{room}/{n} rows"
        except Exception as e:  # noqa: BLE001
            body, err = [], f"draw: {type(e).__name__}: {e}"
            log_error(f"tui draw {self.board.key}/{p.title}")
        return box(p.title, extra, body, it.w, it.h, err)

    def frame(self, cols: int, rows: int) -> str:
        board_lines = self.render_board(cols)
        body_h = rows - 2
        self.scroll = max(0, min(self.scroll, max(0, len(board_lines) - body_h)))
        self.view = (self.scroll, self.scroll + body_h)
        tabs = []
        for i, b in enumerate(self.boards):
            t = f" {i + 1} {b.key} "
            tabs.append((f"\033[1;7m{t}\033[0m" if COLOR and i == self.cur else
                                                         (f"[{t.strip()}]" if i == self.cur else dim(t))))
        name = self.cfg["machine"]["name"]
        right = f"range {RANGES[self.rng_i]} · every {self.refresh:g}s · {time.strftime('%H:%M:%S')} "
        head = bold(f" {name} ") + "".join(tabs)
        head = pad(head, max(0, cols - len(right))) + dim(right)
        errs = sum(1 for it in self.items if (self.cache.get(id(it.panel)) or {}).get("err"))
        pos = f"{self.scroll + 1}-{min(len(board_lines), self.scroll + body_h)}/{len(board_lines)}"
        foot = (" 1-9 board · j/k scroll · space/b page · [ ] range · r refresh · q quit"
                + (f" · {errs} panels erroring (~/.cache/twindash/errors.log)" if errs else ""))
        foot = pad(dim(foot), max(0, cols - len(pos) - 1)) + dim(pos + " ")
        if errs:
            foot = foot.replace("panels erroring", "\033[31mpanels erroring\033[2m") if COLOR else foot
        shown = board_lines[self.scroll: self.scroll + body_h]
        shown += [""] * (body_h - len(shown))
        return "\033[H" + "\n".join(clip(ln, cols) + "\033[K" for ln in [head] + shown + [foot]) + "\033[J"

    # -- input ----------------------------------------------------------------------------------------------------
    def key(self, k: str, rows: int) -> None:
        page = max(1, rows - 3)
        if k in ("q", "\x03"):
            self.stop = True
        elif k.isdigit() and k != "0" and int(k) <= len(self.boards):
            self.switch(int(k) - 1)
        elif k in ("\t", "\x1b[C", "l"):
            self.switch((self.cur + 1) % len(self.boards))
        elif k in ("\x1b[Z", "\x1b[D", "h"):
            self.switch((self.cur - 1) % len(self.boards))
        elif k in ("j", "\x1b[B"):
            self.scroll += 1
        elif k in ("k", "\x1b[A"):
            self.scroll -= 1
        elif k in (" ", "\x1b[6~", "d"):
            self.scroll += page if k != "d" else page // 2
        elif k in ("b", "\x1b[5~", "u"):
            self.scroll -= page if k != "u" else page // 2
        elif k in ("g", "\x1b[H"):
            self.scroll = 0
        elif k in ("G", "\x1b[F"):
            self.scroll = 10**6
        elif k == "[":
            self.rng_i = max(0, self.rng_i - 1)
            self.schedule(force=True)
        elif k == "]":
            self.rng_i = min(len(RANGES) - 1, self.rng_i + 1)
            self.schedule(force=True)
        elif k == "r":
            self.schedule(force=True)
        self.scroll = max(0, self.scroll)
        self.dirty.set()

    def switch(self, i: int) -> None:
        if i != self.cur:
            self.cur, self.scroll = i, 0
            self.items = []

    def run(self) -> int:
        import termios
        import tty
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        out = sys.stdout
        out.write("\033[?1049h\033[?25l")
        out.flush()
        signal.signal(signal.SIGWINCH, lambda *_: self.dirty.set())
        try:
            tty.setcbreak(fd)
            last_sched = 0.0
            while not self.stop:
                size = os.get_terminal_size(out.fileno())
                out.write(self.frame(size.columns, size.lines))
                out.flush()
                if time.monotonic() - last_sched >= 0.5:
                    self.schedule()
                    last_sched = time.monotonic()
                self.dirty.clear()
                r, _, _ = select.select([fd], [], [], 1.0)
                if r:
                    data = os.read(fd, 64).decode(errors="ignore")
                    for k in split_keys(data):
                        self.key(k, size.lines)
                    self.schedule()
                else:
                    self.dirty.wait(0.0)
        except KeyboardInterrupt:
            pass
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
            out.write("\033[?25h\033[?1049l")
            out.flush()
            self.pool.shutdown(wait=False, cancel_futures=True)
        return 0

    def once(self, cols: int) -> str:
        """Fetch every panel of the current board synchronously and return the whole board (for tests and snapshots)."""
        for _ in range(2):   # the second pass re-lays out with the live tables' real row counts
            self.render_board(cols)
            self.view = (0, 10**6)
            for it in self.items:
                self.fetch(it)
        return "\n".join(self.render_board(cols))


def split_keys(s: str) -> list[str]:
    out, i = [], 0
    while i < len(s):
        if s[i] == "\x1b" and i + 2 < len(s) and s[i + 1] == "[":
            j = i + 2
            while j < len(s) and not s[j].isalpha() and s[j] != "~":
                j += 1
            out.append(s[i: j + 1])
            i = j + 1
        else:
            out.append(s[i])
            i += 1
    return out


def endpoints(cfg: dict, local: bool) -> tuple[str, str]:
    """Prometheus and exporter URLs: the machine's loopback, or the workstation's end of the tunnel."""
    off = cfg["machine"]["tunnel_offset"] if local else 0
    host = "localhost" if local else "127.0.0.1"
    return (f"http://{host}:{cfg['prometheus']['port'] + off}", f"http://{host}:{cfg['exporter']['port'] + off}")


def main(cfg: dict, argv: list[str]) -> int:
    """board [NAME] [--local] [--once [--width N] [--plain]] [--range 30m]"""
    global COLOR
    args = [a for a in argv if not a.startswith("--")]
    local = "--local" in argv
    if "--range" in argv:
        cfg["terminal"]["range"] = argv[argv.index("--range") + 1]
        args = [a for a in args if a != cfg["terminal"]["range"]]
    prom, exporter = endpoints(cfg, local)
    scrape = seconds(cfg["prometheus"]["scrape"])
    boards = boards_mod.build(cfg)
    app = App(cfg, boards, Source(prom, exporter, scrape), args[0] if args else None)
    if "--once" in argv:
        COLOR = "--plain" not in argv
        width = int(argv[argv.index("--width") + 1]) if "--width" in argv else 160
        sys.stdout.write(app.once(width) + "\n")
        return 0
    if not sys.stdout.isatty():
        print("board: needs a terminal (or --once)", file=sys.stderr)
        return 2
    return app.run()
