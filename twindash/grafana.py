"""Board → Grafana dashboard JSON, plus Grafana's provisioning (datasources, dashboard provider).

PromQL panels use the machine's Prometheus; Live panels read the exporter's /api/live/<feed> through the Infinity
datasource (yesoreyeram-infinity-datasource, installed by the stack's Grafana)."""
from __future__ import annotations

import json
import re

from .spec import Bars, Board, Col, Live, Series, Stat, Table


class Ids:
    def __init__(self, cfg: dict) -> None:
        p = cfg["machine"]["prefix"]
        self.prom = {"type": "prometheus", "uid": f"{p}-prom"}
        self.live = {"type": "yesoreyeram-infinity-datasource", "uid": f"{p}-live"}
        ex = cfg["exporter"]
        host = "127.0.0.1" if ex["listen"] in ("0.0.0.0", "::", "") else ex["listen"]
        self.exporter = f"http://{host}:{ex['port']}"
        self.prom_url = f"http://127.0.0.1:{cfg['prometheus']['port']}"
        self.scrape = cfg["prometheus"]["scrape"]
        self.tag = cfg["machine"]["name"]


def mapping(m: dict[str, tuple[str, str]]) -> list[dict]:
    return [{"type": "value", "options": {v: {"text": t, "color": c, "index": i} for i, (v, (t, c)) in enumerate(m.items())}}]


def stat(p: Stat, ids: Ids) -> dict:
    thresholds = [{"color": p.base, "value": None}] + [{"color": c, "value": v} for v, c in p.steps]
    defaults: dict = {"unit": p.unit, "thresholds": {"mode": "absolute", "steps": thresholds}, "color": {"mode": "thresholds"}}
    if p.mappings:
        defaults["mappings"] = mapping(p.mappings)
    if p.decimals is not None:
        defaults["decimals"] = p.decimals
    return {"type": "stat", "datasource": ids.prom,
            "targets": [{"refId": "A", "expr": p.expr, "legendFormat": p.legend, "datasource": ids.prom, "range": True}],
            "fieldConfig": {"defaults": defaults, "overrides": []},
            "options": {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                        "orientation": "auto", "textMode": "value", "colorMode": "value",
                        "graphMode": "area" if p.graph else "none", "justifyMode": "auto", "wideLayout": True}}


def series(p: Series, ids: Ids) -> dict:
    custom = {"drawStyle": "bars" if p.bars else "line", "lineWidth": 1, "fillOpacity": 70 if p.bars else p.fill,
              "gradientMode": "opacity", "showPoints": "never", "spanNulls": True, "axisSoftMin": 0,
              "stacking": {"mode": "normal" if p.stack else "none", "group": "A"}}
    defaults: dict = {"unit": p.unit, "custom": custom, "color": {"mode": "palette-classic"}}
    if p.min is not None:
        defaults["min"] = p.min
    if p.max is not None:
        defaults["max"] = p.max
    if p.decimals is not None:
        defaults["decimals"] = p.decimals
    overrides = []
    if p.right:
        props: list[dict] = [{"id": "custom.axisPlacement", "value": "right"}]
        if p.right_unit:
            props.append({"id": "unit", "value": p.right_unit})
        overrides.append({"matcher": {"id": "byRegexp", "options": p.right}, "properties": props})
    if p.mirror:
        overrides.append({"matcher": {"id": "byRegexp", "options": p.mirror},
                          "properties": [{"id": "custom.transform", "value": "negative-Y"}]})
    legend = p.legend
    out = {"type": "timeseries", "datasource": ids.prom,
           "targets": [{"refId": chr(65 + i), "expr": t.expr, "legendFormat": t.legend, "datasource": ids.prom, "range": True}
                       for i, t in enumerate(p.targets)],
           "fieldConfig": {"defaults": defaults, "overrides": overrides},
           "options": {"legend": {"displayMode": "list" if legend != "hidden" else "hidden",
                                  "placement": legend if legend != "hidden" else "bottom", "showLegend": legend != "hidden",
                                  "calcs": ["mean", "max", "lastNotNull"] if legend == "right" else []},
                       "tooltip": {"mode": "multi", "sort": "desc"}}}
    if p.interval:
        out["interval"] = p.interval
    if p.time_from:
        out["timeFrom"] = p.time_from
    return out


def thresholds(base: str, steps: list[tuple[float, str]]) -> dict:
    return {"mode": "absolute", "steps": [{"color": base, "value": None}] + [{"color": c, "value": v} for v, c in steps]}


def bars(p: Bars, ids: Ids) -> dict:
    defaults: dict = {"unit": p.unit, "min": p.min, "max": p.max, "thresholds": thresholds(p.base, p.steps),
                      "color": {"mode": "thresholds"}}
    if p.decimals is not None:
        defaults["decimals"] = p.decimals
    return {"type": "bargauge", "datasource": ids.prom,
            "targets": [{"refId": chr(65 + i), "expr": t.expr, "legendFormat": t.legend, "datasource": ids.prom,
                         "instant": True, "range": False} for i, t in enumerate(p.targets)],
            "fieldConfig": {"defaults": defaults, "overrides": []},
            "options": {"orientation": "horizontal", "displayMode": "basic", "valueMode": "color", "namePlacement": "left",
                        "showUnfilled": True, "sizing": "auto", "minVizHeight": 14, "maxVizHeight": 22, "minVizWidth": 8,
                        "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}}}


def table(p: Table, ids: Ids) -> dict:
    hide = {k: True for k in ("Time", "Value", "__name__", "job", "instance", "host")}
    overrides = [{"matcher": {"id": "byName", "options": p.columns[label]},
                  "properties": [{"id": "mappings", "value": mapping(m)}, {"id": "custom.cellOptions", "value": {"type": "color-text"}}]}
                 for label, m in p.colors.items()]
    overrides += [{"matcher": {"id": "byName", "options": p.columns[label]}, "properties": [{"id": "custom.width", "value": px}]}
                  for label, px in p.widths.items()]
    return {"type": "table", "datasource": ids.prom,
            "targets": [{"refId": "A", "expr": p.expr, "format": "table", "instant": True, "range": False, "datasource": ids.prom}],
            "transformations": [
                {"id": "convertFieldType", "options": {"fields": {}, "conversions": [
                    {"targetField": n, "destinationType": "number"} for n in p.numeric]}},
                {"id": "organize", "options": {"excludeByName": hide, "indexByName": {k: i for i, k in enumerate(p.columns)},
                                               "renameByName": p.columns}}],
            "fieldConfig": {"defaults": {"custom": {"align": "auto", "cellOptions": {"type": "auto"}}}, "overrides": overrides},
            "options": {"showHeader": True, "cellHeight": "sm",
                        "sortBy": [{"displayName": p.columns.get(p.sort, p.sort), "desc": False}] if p.sort else []}}


def live_names(cols: list[Col]) -> list[str]:
    """Field names for the Infinity columns: the header, and for header-less columns (a status dot) a distinct run of
    spaces — fields sharing a display name get drawn from the same field."""
    out, blank = [], 0
    for c in cols:
        if c.header:
            out.append(c.header)
        else:
            blank += 1
            out.append(" " * blank)
    return out


def live(p: Live, ids: Ids) -> dict:
    names = live_names(p.cols)
    cols = [{"selector": c.key, "text": n, "type": "number" if c.unit or c.bar or c.key in ("level", "app_level") else "string"}
            for c, n in zip(p.cols, names)]
    # link targets: fetched as hidden fields (an excluded field would be gone before the data link reads it)
    links = list(dict.fromkeys(c.link for c in p.cols if c.link))
    cols += [{"selector": k, "text": f"_{k}", "type": "string"} for k in links]
    overrides = [{"matcher": {"id": "byName", "options": f"_{k}"}, "properties": [{"id": "custom.hidden", "value": True}]}
                 for k in links]
    for c, n in zip(p.cols, names):
        props: list[dict] = []
        if c.unit:
            props.append({"id": "unit", "value": c.unit})
        if c.map:
            props += [{"id": "mappings", "value": mapping(c.map)}, {"id": "custom.cellOptions", "value": {"type": "color-text"}}]
        if c.bar:
            props += [{"id": "unit", "value": "percent"}, {"id": "decimals", "value": 0},
                      {"id": "min", "value": 0}, {"id": "max", "value": 100}, {"id": "thresholds", "value": thresholds("green", c.steps)},
                      {"id": "color", "value": {"mode": "thresholds"}},
                      {"id": "custom.cellOptions", "value": {"type": "gauge", "mode": "basic", "valueDisplayMode": "text"}}]
        if c.width:
            props.append({"id": "custom.width", "value": c.width})
        if c.link:
            props.append({"id": "links", "value": [{"title": "open", "url": f'${{__data.fields["_{c.link}"]}}', "targetBlank": True}]})
        if props:
            overrides.append({"matcher": {"id": "byName", "options": n}, "properties": props})
    target = {"refId": "A", "datasource": ids.live, "type": "json", "source": "url", "format": "table",
              "parser": "backend", "url": f"{ids.exporter}/api/live/{p.feed}", "url_options": {"method": "GET", "data": ""},
              "root_selector": "rows", "columns": cols, "filters": []}
    # the backend parser returns fields in key order: put them back in the board's order
    return {"type": "table", "datasource": ids.live, "targets": [target],
            "transformations": [{"id": "organize", "options": {"indexByName": {n: i for i, n in enumerate(names + [f"_{k}" for k in links])}}}],
            "fieldConfig": {"defaults": {"custom": {"align": "auto", "cellOptions": {"type": "auto"}, "inspect": True},
                                         "decimals": 1}, "overrides": overrides},
            "options": {"showHeader": True, "cellHeight": "sm", "footer": {"show": False}}}


RENDER = {Stat: stat, Series: series, Bars: bars, Table: table, Live: live}


def dashboard(b: Board, ids: Ids) -> dict:
    panels: list[dict] = []
    y = 0
    pid = 0
    for row in b.rows:
        if row.title:
            pid += 1
            panels.append({"type": "row", "title": row.title, "collapsed": row.collapsed, "panels": [], "id": pid,
                           "gridPos": {"x": 0, "y": y, "w": 24, "h": 1}})
            y += 1
        x = row_h = 0
        for p in row.panels:
            if x + p.w > 24:
                x, y, row_h = 0, y + row_h, 0
            pid += 1
            out = RENDER[type(p)](p, ids)
            out.update(id=pid, title=p.title, description=p.desc, gridPos={"x": x, "y": y, "w": p.w, "h": p.h})
            panels.append(out)
            x += p.w
            row_h = max(row_h, p.h)
        y += row_h
    return {"uid": b.uid, "title": b.title, "tags": b.tags, "timezone": "browser", "editable": True,
            "graphTooltip": 1, "schemaVersion": 41, "version": 1, "refresh": b.refresh,
            "time": {"from": b.time_from, "to": "now"}, "templating": {"list": []}, "annotations": {"list": []},
            "panels": panels,
            "links": [{"type": "dashboards", "tags": [ids.tag], "asDropdown": False, "includeVars": True,
                       "keepTime": True, "title": ids.tag, "icon": "external link"}]}


def files(cfg: dict, boards: list[Board]) -> dict[str, str]:
    """Everything Grafana reads, by path under the stack's grafana/ directory."""
    ids = Ids(cfg)
    name = cfg["machine"]["name"]
    out = {
        "provisioning/datasources/twindash.yml": f"""apiVersion: 1
datasources:
  - name: {name}
    uid: {ids.prom['uid']}
    type: prometheus
    access: proxy
    url: {ids.prom_url}
    isDefault: true
    editable: false
    jsonData:
      timeInterval: {ids.scrape}
      httpMethod: POST
  - name: {name} live
    uid: {ids.live['uid']}
    type: yesoreyeram-infinity-datasource
    editable: false
    jsonData:
      allowedHosts: ["{ids.exporter}"]
""",
        "provisioning/dashboards/twindash.yml": f"""apiVersion: 1
providers:
  - name: {name}
    folder: ""
    type: file
    allowUiUpdates: true          # UI edits stick until the generated file changes
    updateIntervalSeconds: 30
    options:
      path: /etc/dashboards
      foldersFromFilesStructure: false
""",
    }
    for b in boards:
        out[f"dashboards/{b.key}.json"] = json.dumps(dashboard(b, ids), indent=1) + "\n"
    return out


def check(boards: list[Board]) -> list[str]:
    """Static checks a typo would otherwise only show as an empty panel: unbalanced braces/parens, bad regexes."""
    problems = []
    for b in boards:
        for p in b.panels():
            exprs = [p.expr] if isinstance(p, (Stat, Table)) else [t.expr for t in p.targets] if isinstance(p, (Series, Bars)) else []
            for e in exprs:
                for o, c in ("()", "{}", "[]"):
                    if e.count(o) != e.count(c):
                        problems.append(f"{b.key} / {p.title}: unbalanced {o}{c} in {e}")
            if isinstance(p, Series):
                for rx in (p.right, p.mirror):
                    try:
                        re.compile(rx)
                    except re.error as err:
                        problems.append(f"{b.key} / {p.title}: bad regex {rx!r}: {err}")
    return problems


def panel_count(boards: list[Board]) -> dict[str, int]:
    return {b.key: len(b.panels()) for b in boards}

