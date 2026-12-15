"""The board model both UIs render. A board is rows of panels; every panel is a query plus presentation hints, and
grafana.py and tui.py each turn the same Board into their own output — so the terminal and the web show the same
elements from the same queries by construction.

Panel kinds
  Stat      one number from PromQL, coloured by thresholds, with its recent history as a sparkline
  Series    a time series chart: PromQL targets with legends (Grafana: timeseries · terminal: braille chart)
  Bars      PromQL instant values as horizontal bars against a capacity (Grafana: bar gauge) — % used of
            memory, VRAM, each filesystem; or anything with a sensible maximum
  Table     PromQL instant query, one row per series, chosen labels as columns
  Live      a table from the exporter's live JSON (/api/live/<feed>): rows with text the TSDB can't hold —
            health verdicts, containers with their app summaries, listeners, connections, journal lines
            (Grafana: the Infinity datasource · terminal: plain HTTP)

PromQL may use Grafana's $__rate_interval, $__interval and $__range; the terminal substitutes them the same way.
Units are Grafana unit ids (percent, bytes, Bps, s, ms, celsius, watt, short, ops, reqps, pps, bps, …).
"""
from __future__ import annotations

from dataclasses import dataclass, field

YELLOW = "#EAB839"
PCT = [(70.0, YELLOW), (90.0, "red")]
TEMP = [(80.0, YELLOW), (95.0, "red")]
RI = "[$__rate_interval]"
LEVELS = {"0": ("ok", "green"), "1": ("warn", YELLOW), "2": ("crit", "red")}


@dataclass(kw_only=True)
class Panel:
    title: str
    w: int = 12            # Grafana grid columns (of 24); the terminal takes the same share of its width
    h: int = 8             # Grafana grid rows (~30 px); the terminal derives its own line count
    desc: str = ""


@dataclass(kw_only=True)
class Target:
    expr: str
    legend: str = ""


@dataclass(kw_only=True)
class Stat(Panel):
    expr: str
    unit: str = "short"
    steps: list[tuple[float, str]] = field(default_factory=list)   # (from value, colour) above `base`
    base: str = "green"
    decimals: int | None = None
    graph: bool = True
    legend: str = ""
    mappings: dict[str, tuple[str, str]] = field(default_factory=dict)   # value → (text, colour)
    w: int = 3
    h: int = 4


@dataclass(kw_only=True)
class Series(Panel):
    targets: list[Target]
    unit: str = "short"
    stack: bool = False
    min: float | None = 0
    max: float | None = None
    fill: int = 12
    legend: str = "bottom"     # bottom | right | hidden
    decimals: int | None = None
    right: str = ""            # regex: series on a right-hand axis …
    right_unit: str = ""       # … in this unit
    mirror: str = ""           # regex: series drawn below zero (in above, out below)
    bars: bool = False
    interval: str = ""         # a fixed step, e.g. "1d"
    time_from: str = ""        # a fixed range for this panel, e.g. "30d"


@dataclass(kw_only=True)
class Bars(Panel):
    targets: list[Target]
    unit: str = "percent"
    min: float = 0
    max: float = 100
    steps: list[tuple[float, str]] = field(default_factory=lambda: list(PCT))
    base: str = "green"
    decimals: int | None = None


@dataclass(kw_only=True)
class Table(Panel):
    expr: str
    columns: dict[str, str]                                  # label → header, display order
    colors: dict[str, dict[str, tuple[str, str]]] = field(default_factory=dict)   # label → {value: (text, colour)}
    numeric: tuple[str, ...] = ()
    sort: str = ""
    widths: dict[str, int] = field(default_factory=dict)     # label → px (Grafana)


@dataclass(kw_only=True)
class Col:
    key: str
    header: str | None = None  # None = the key; "" = no header (a status dot, a level)
    unit: str = ""             # "" = text as is; else numbers formatted in this unit
    level: str = ""            # a 0/1/2 field of the row that colours this cell (ok/warn/crit)
    map: dict[str, tuple[str, str]] = field(default_factory=dict)    # value → (text, colour)
    width: int = 0             # Grafana px
    wide: int = 0              # terminal: only shown when the panel is at least this many columns wide
    bar: bool = False          # a 0-100 value drawn as a bar (Grafana: gauge cell), coloured by `steps`
    steps: list[tuple[float, str]] = field(default_factory=lambda: list(PCT))
    link: str = ""             # a row field holding a URL: Grafana makes the cell a link to it, the terminal leaves it out

    def __post_init__(self) -> None:
        if self.header is None:
            self.header = self.key


@dataclass(kw_only=True)
class Live(Panel):
    feed: str
    cols: list[Col]
    style: str = "table"       # table | verdicts (level + check + text) | log
    limit: int = 0             # rows the terminal shows at most (0 = what fits)


@dataclass
class Row:
    title: str
    panels: list[Panel] = field(default_factory=list)
    collapsed: bool = False


class Board:
    def __init__(self, key: str, uid: str, title: str, time_from: str = "now-6h", refresh: str = "30s",
                 tags: tuple[str, ...] = ()) -> None:
        self.key, self.uid, self.title = key, uid, title
        self.time_from, self.refresh, self.tags = time_from, refresh, list(tags)
        self.rows: list[Row] = []

    def row(self, title: str, collapsed: bool = False) -> Row:
        self.rows.append(Row(title, collapsed=collapsed))
        return self.rows[-1]

    def add(self, panel: Panel) -> Panel:
        if not self.rows:
            self.row("")
        self.rows[-1].panels.append(panel)
        return panel

    # builder shorthands, so boards.py reads like the dashboards it describes
    def stat(self, title: str, expr: str, unit: str = "short", **kw) -> None:
        self.add(Stat(title=title, expr=expr, unit=unit, **kw))

    def ts(self, title: str, targets: list[tuple[str, str]], unit: str = "short", **kw) -> None:
        self.add(Series(title=title, targets=[Target(expr=e, legend=lg) for e, lg in targets], unit=unit, **kw))

    def table(self, title: str, expr: str, columns: dict[str, str], **kw) -> None:
        self.add(Table(title=title, expr=expr, columns=columns, **kw))

    def bars(self, title: str, targets: list[tuple[str, str]], unit: str = "percent", **kw) -> None:
        self.add(Bars(title=title, targets=[Target(expr=e, legend=lg) for e, lg in targets], unit=unit, **kw))

    def live(self, title: str, feed: str, cols: list[Col], **kw) -> None:
        self.add(Live(title=title, feed=feed, cols=cols, **kw))

    def panels(self) -> list[Panel]:
        return [p for r in self.rows for p in r.panels]
