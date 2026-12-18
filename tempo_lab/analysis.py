"""Regions, time ranges and datasets (the right hand panel of TEMPO Lab)."""

from __future__ import annotations

import base64
import datetime as dt
import time as _time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable
from zoneinfo import ZoneInfo

import ipywidgets as widgets
import numpy as np
import pandas as pd

from . import config
from .config import MOLECULES
from .plot import PlotlyChart
from .services import tempo_service
from .ui import box, button, html, list_item, mini_button

if TYPE_CHECKING:  # pragma: no cover
    from .app import TempoLab

REGION_COLORS = ["#ff5c8a", "#3fa9f5", "#5ad15a", "#ffb000", "#b26cff", "#ff7f2a", "#1fc7b6", "#e64980"]
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _hex_to_rgba(color: str, alpha: float) -> str:
    c = color.lstrip("#")
    r, g, b = (int(c[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{alpha})"


# ---------------------------------------------------------------------------
# model objects
# ---------------------------------------------------------------------------
@dataclass
class Region:
    name: str
    kind: str  # "rectangle" | "point"
    geometry: dict  # {"xmin","ymin","xmax","ymax"} or {"x","y"}
    color: str

    def describe(self) -> str:
        g = self.geometry
        if self.kind == "point":
            return f"Point {g['y']:.3f}°, {g['x']:.3f}°"
        return f"Rectangle {g['ymin']:.2f}°…{g['ymax']:.2f}°N, {g['xmin']:.2f}°…{g['xmax']:.2f}°E"

    @property
    def center(self) -> tuple[float, float]:
        g = self.geometry
        if self.kind == "point":
            return g["x"], g["y"]
        return (g["xmin"] + g["xmax"]) / 2, (g["ymin"] + g["ymax"]) / 2

    def feature(self) -> dict:
        g = self.geometry
        if self.kind == "point":
            geom = {"type": "Point", "coordinates": [g["x"], g["y"]]}
        else:
            geom = {"type": "Polygon", "coordinates": [[
                [g["xmin"], g["ymin"]], [g["xmax"], g["ymin"]], [g["xmax"], g["ymax"]],
                [g["xmin"], g["ymax"]], [g["xmin"], g["ymin"]],
            ]]}
        return {"type": "Feature", "geometry": geom,
                "properties": {"name": self.name, "color": self.color, "fill": _hex_to_rgba(self.color, 0.12)}}


@dataclass
class TimeRange:
    name: str
    start: dt.date
    end: dt.date  # inclusive
    tz: str
    weekdays: tuple[int, ...] | None = None  # 0 = Monday
    times: tuple[dt.time, ...] | None = None  # specific local times
    tolerance_min: int = 30

    def __post_init__(self):
        self._zone = ZoneInfo(self.tz)

    def bounds_ms(self) -> tuple[int, int]:
        z = self._zone
        t0 = dt.datetime.combine(self.start, dt.time(0, 0), tzinfo=z)
        t1 = dt.datetime.combine(self.end, dt.time(23, 59, 59, 999000), tzinfo=z)
        return int(t0.timestamp() * 1000), int(t1.timestamp() * 1000)

    @property
    def is_filtered(self) -> bool:
        return bool(self.weekdays) or bool(self.times)

    def keep(self, t_ms: int) -> bool:
        local = dt.datetime.fromtimestamp(t_ms / 1000, self._zone)
        if not (self.start <= local.date() <= self.end):
            return False
        if self.weekdays and local.weekday() not in self.weekdays:
            return False
        if self.times:
            minutes = local.hour * 60 + local.minute
            if not any(abs(minutes - (t.hour * 60 + t.minute)) <= self.tolerance_min for t in self.times):
                return False
        return True

    def describe(self) -> str:
        if self.start == self.end:
            text = self.start.strftime("%a %b %-d, %Y")
        else:
            text = f"{self.start.strftime('%b %-d, %Y')} – {self.end.strftime('%b %-d, %Y')}"
        if self.weekdays and len(self.weekdays) < 7:
            text += " · " + ", ".join(WEEKDAYS[d] for d in sorted(self.weekdays))
        if self.times:
            text += " · " + ", ".join(t.strftime("%H:%M") for t in self.times) + f" (±{self.tolerance_min} min)"
        else:
            text += " · all day"
        return text


@dataclass
class Dataset:
    name: str
    region: Region
    timerange: TimeRange
    molecule: str
    sample_count: int = 30
    raw: pd.DataFrame | None = None
    df: pd.DataFrame | None = None
    error: str | None = None
    elapsed: float = 0.0
    show: bool = True

    @property
    def mol(self) -> config.Molecule:
        return MOLECULES[self.molecule]

    def fetch(self, progress: Callable[[int, int], None] | None = None) -> pd.DataFrame:
        t0, t1 = self.timerange.bounds_ms()
        started = _time.time()
        samples = tempo_service(self.molecule).samples(
            self.region.geometry, t0, t1,
            keep=self.timerange.keep, sample_count=self.sample_count, progress=progress,
        )
        self.elapsed = _time.time() - started
        raw = pd.DataFrame(samples, columns=["time", "value", "x", "y", "location"])
        self.raw = raw
        self.df = summarize(raw, self.timerange.tz)
        return self.df

    def to_csv(self) -> str:
        if self.df is None:
            return ""
        out = self.df.copy()
        out["time_utc"] = out["time_utc"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        out["time_local"] = out["time_local"].astype(str)
        meta = (f"# TEMPO {self.mol.short} ({self.mol.unit}) — region: {self.region.name} "
                f"[{self.region.describe()}] — time range: {self.timerange.describe()} ({self.timerange.tz})\n")
        return meta + out.to_csv(index=False)


def summarize(raw: pd.DataFrame, tz: str) -> pd.DataFrame:
    """One row per timestep: mean, std and count of the valid samples."""
    cols = ["time_utc", "time_local", "value", "std", "n_valid", "n_samples"]
    if raw is None or raw.empty:
        return pd.DataFrame(columns=cols)
    g = raw.groupby("time")["value"]
    df = pd.DataFrame({
        "value": g.mean(),
        "std": g.std(ddof=0),
        "n_valid": g.count(),
        "n_samples": g.size(),
    }).reset_index()
    df["time_utc"] = pd.to_datetime(df["time"], unit="ms", utc=True)
    df["time_local"] = df["time_utc"].dt.tz_convert(tz)
    df = df[df["n_valid"] > 0]
    return df[cols].reset_index(drop=True)


# ---------------------------------------------------------------------------
# stacking & averaging
# ---------------------------------------------------------------------------
BIN_OPTIONS = [("None", ""), ("Hour", "h"), ("Day", "D"), ("Week", "W-MON"), ("Month", "MS")]
FOLD_OPTIONS = [("None (time series)", ""), ("Hour of day", "hour"), ("Day of week", "weekday"),
                ("Month of year", "month")]
METHOD_OPTIONS = [("Mean", "mean"), ("Median", "median"), ("Min", "min"), ("Max", "max")]
ERROR_OPTIONS = [("Standard deviation", "std"), ("Standard error of the mean", "sem"), ("None", "")]


def aggregate(df: pd.DataFrame, tz: str, bin=None, fold=None, method="mean", error="std") -> pd.DataFrame:
    """Bin in time and/or stack ("fold") the values of a dataset.

    Returns columns ``x`` (datetime, hour, weekday or month), ``value``,
    ``err`` and ``n``.
    """
    bin, fold, error = bin or None, fold or None, error or None
    if df is None or df.empty:
        return pd.DataFrame(columns=["x", "value", "err", "n"])
    s = pd.Series(df["value"].to_numpy(), index=pd.DatetimeIndex(df["time_utc"]).tz_convert(tz)).dropna()
    if bin:
        s = s.resample(bin).mean().dropna()
    if fold is None:
        if not bin:
            return pd.DataFrame({"x": s.index, "value": s.to_numpy(), "err": np.nan, "n": 1})
        key = s.index
        grouped = s.groupby(key)
    else:
        key = {"hour": s.index.hour, "weekday": s.index.dayofweek, "month": s.index.month}[fold]
        grouped = s.groupby(key)
    agg = grouped.agg(method)
    out = pd.DataFrame({"x": agg.index, "value": agg.to_numpy(), "n": grouped.count().to_numpy()})
    if error == "std":
        out["err"] = grouped.std(ddof=0).to_numpy()
    elif error == "sem":
        out["err"] = (grouped.std(ddof=1) / np.sqrt(grouped.count())).to_numpy()
    else:
        out["err"] = np.nan
    return out


# ---------------------------------------------------------------------------
# panel
# ---------------------------------------------------------------------------
class AnalysisPanel:
    """My Regions / My Time Ranges / My Datasets + graphs."""

    def __init__(self, app: "TempoLab"):
        self.app = app
        self.regions: list[Region] = []
        self.timeranges: list[TimeRange] = []
        self.datasets: list[Dataset] = []
        self._mode: str | None = None  # region creation mode
        self._corners: list[tuple[float, float]] = []
        self._region_counter = 0

        # ---------------- regions
        self.region_list = box([])
        self.new_region_btn = button("+ New region")
        self.new_region_btn.on_click(self._toggle_region_creator)
        self.region_kind = widgets.ToggleButtons(options=[("Rectangle", "rectangle"), ("Point", "point")],
                                                 value="rectangle", style={"button_width": "90px"})
        self.region_help = html("", "tl-help")
        self.region_view_btn = button("Use current map view", "tl-plain")
        self.region_view_btn.on_click(self._region_from_view)
        self.region_kind.observe(lambda _: self._update_region_help(), "value")
        self.region_creator = box([self.region_kind, self.region_help, self.region_view_btn], "tl-creator")
        self.region_creator.layout.display = "none"
        self.show_regions = widgets.Checkbox(value=True, description="Show regions", indent=False)
        self.show_regions.add_class("tl-option")
        self.show_regions.observe(lambda ch: self.app.map.set_visible("regions", ch["new"]), "value")
        regions_block = box([
            html("<h3>My Regions</h3>"), self.region_list,
            box([self.new_region_btn], vertical=False), self.region_creator, self.show_regions,
        ], "tl-panel-block")

        # ---------------- time ranges
        self.timerange_list = box([])
        self.new_tr_btn = button("+ New time range")
        self.new_tr_btn.on_click(self._toggle_tr_creator)
        self.tr_mode = widgets.RadioButtons(options=[("Date shown on map", "tracked"), ("1 Day", "single"),
                                                     ("More than 1 Day", "multi")], value="tracked")
        self.tr_single = widgets.DatePicker(description="Day")
        self.tr_start = widgets.DatePicker(description="From")
        self.tr_end = widgets.DatePicker(description="To")
        self.tr_weekday_boxes = [widgets.ToggleButton(value=True, description=d, layout=widgets.Layout(width="38px"))
                                 for d in WEEKDAYS]
        self.tr_times_mode = widgets.RadioButtons(options=[("Entire day", "all"), ("Specific times", "times")],
                                                  value="all")
        self.tr_times = widgets.Text(value="10:00, 14:00", placeholder="e.g. 9:00, 13:30",
                                     description="Times")
        self.tr_tol = widgets.IntSlider(value=30, min=0, max=120, step=5, description="± min")
        self.tr_confirm = button("Confirm selection")
        self.tr_confirm.on_click(self._create_timerange)
        self.tr_msg = html("", "tl-help")
        self._tr_single_box = box([self.tr_single])
        self._tr_multi_box = box([self.tr_start, self.tr_end, html("Days of the week", "tl-help"),
                                  box(self.tr_weekday_boxes, vertical=False, flex_flow="row wrap")])
        self._tr_times_box = box([self.tr_times, self.tr_tol])
        self.tr_mode.observe(lambda _: self._update_tr_creator(), "value")
        self.tr_times_mode.observe(lambda _: self._update_tr_creator(), "value")
        self.tr_creator = box([html("<b>Select date(s)</b>"), self.tr_mode, self._tr_single_box, self._tr_multi_box,
                               html("<b>Times</b>"), self.tr_times_mode, self._tr_times_box,
                               self.tr_msg, self.tr_confirm], "tl-creator")
        self.tr_creator.layout.display = "none"
        tr_block = box([html("<h3>My Time Ranges</h3>"), self.timerange_list,
                        box([self.new_tr_btn], vertical=False), self.tr_creator], "tl-panel-block")

        # ---------------- datasets
        self.dataset_list = box([])
        self.new_ds_btn = button("+ New dataset")
        self.new_ds_btn.on_click(self._toggle_ds_creator)
        self.ds_region = widgets.Dropdown(description="Region")
        self.ds_tr = widgets.Dropdown(description="Time range")
        self.ds_mol = widgets.Dropdown(description="Molecule",
                                       options=[(m.title.replace("TEMPO ", ""), k) for k, m in MOLECULES.items()],
                                       value="no2")
        self.ds_samples = widgets.IntSlider(value=30, min=5, max=100, step=5, description="Samples",
                                            tooltip="Number of sample points used for rectangles")
        self.ds_go = button("Get data")
        self.ds_go.on_click(self._create_dataset)
        self.ds_progress = widgets.IntProgress(value=0, min=0, max=1, layout=widgets.Layout(width="100%"))
        self.ds_progress.layout.visibility = "hidden"
        self.ds_msg = html("", "tl-help")
        self.ds_creator = box([self.ds_region, self.ds_tr, self.ds_mol, self.ds_samples, self.ds_go,
                               self.ds_progress, self.ds_msg], "tl-creator")
        self.ds_creator.layout.display = "none"
        ds_block = box([html("<h3>My Datasets</h3>"), self.dataset_list,
                        box([self.new_ds_btn], vertical=False), self.ds_creator], "tl-panel-block")

        self.widget = box([
            html('<div class="tl-intro">Select a <b>Region</b>, <b>Time Range</b>, and <b>Molecule</b> '
                 "to create a dataset of your choice!</div>"),
            regions_block, tr_block, ds_block,
        ])

        # ---------------- graphs
        self.chart = PlotlyChart(height=400)
        self.fold_chart = PlotlyChart(height=380)
        self.g_bin = widgets.Dropdown(options=BIN_OPTIONS, value="", description="Bin")
        self.g_fold = widgets.Dropdown(options=FOLD_OPTIONS, value="hour", description="Stack by")
        self.g_method = widgets.Dropdown(options=METHOD_OPTIONS, value="mean", description="Method")
        self.g_error = widgets.Dropdown(options=ERROR_OPTIONS, value="std", description="Errors")
        self.g_errbars = widgets.Checkbox(value=False, description="Show spread within regions", indent=False)
        self.g_errbars.add_class("tl-option")
        for w in (self.g_bin, self.g_fold, self.g_method, self.g_error):
            w.layout.width = "250px"
            w.observe(lambda _: self.update_plots(), "value")
        self.g_errbars.observe(lambda _: self.update_plots(), "value")
        self.graph_msg = html('<div class="tl-help">Create a dataset to see its time series here.</div>')
        self.graph_body = box([
            self.g_errbars, self.chart,
            html("<h3 style='margin-top:12px'>Σ Stacking and averaging</h3>"
                 "<div class='tl-help'>Combine the data of each dataset by time of day, day of week or month "
                 "to reveal daily, weekly or seasonal patterns.</div>"),
            box([self.g_bin, self.g_fold, self.g_method, self.g_error], vertical=False, flex_flow="row wrap"),
            self.fold_chart,
        ])
        self.graph_body.layout.display = "none"
        self.graphs = box([html("<h3>📈 Time series of my datasets</h3>"), self.graph_msg, self.graph_body],
                          "tl-graphs")

        self._update_region_help()
        self._update_tr_creator()
        self.app.map.on_marker(self._on_marker)
        self.app.map.on_pick(self._on_pick)

    # ------------------------------------------------------------------
    # regions
    # ------------------------------------------------------------------
    def _toggle_region_creator(self, _=None):
        opening = self.region_creator.layout.display == "none"
        self.region_creator.layout.display = "" if opening else "none"
        self.new_region_btn.description = "Cancel" if opening else "+ New region"
        self._mode = self.region_kind.value if opening else None
        self._corners = []
        self._update_region_help()
        self._draw_regions()

    def _on_pick(self, kind: str, coords: list):
        if self.region_creator.layout.display == "none":
            return
        if kind == "point":
            self.add_region("point", {"x": coords[0], "y": coords[1]})
        else:
            x0, y0, x1, y1 = coords
            self.add_region("rectangle", {"xmin": x0, "ymin": y0, "xmax": x1, "ymax": y1})

    def _update_region_help(self):
        creating = self.region_creator.layout.display != "none"
        if creating:
            self._mode = self.region_kind.value
        self.app.map.picker.mode = ("rect" if self.region_kind.value == "rectangle" else "point") if creating else ""
        if self.region_kind.value == "rectangle":
            self.region_help.value = (
                "<b>Drag on the map</b> to draw a rectangle (scroll to zoom first), "
                "or click <b>Use current map view</b>."
            )
            self.region_view_btn.description = "Use current map view"
        else:
            self.region_help.value = (
                "<b>Click on the map</b> to place a point, "
                "or search for a place above the map and click <b>Use map center</b>."
            )
            self.region_view_btn.description = "Use map center"
        self._corners = []

    def _region_from_view(self, _=None):
        view = self.app.map.view()
        if self.region_kind.value == "point":
            lon, lat = view["center"]
            self.add_region("point", {"x": lon, "y": lat})
        else:
            x0, y0, x1, y1 = view["bbox"]
            # keep a margin so the rectangle is visible on the map
            dx, dy = (x1 - x0) * 0.1, (y1 - y0) * 0.1
            self.add_region("rectangle", {"xmin": x0 + dx, "ymin": y0 + dy, "xmax": x1 - dx, "ymax": y1 - dy})

    def _on_marker(self, lon: float, lat: float):
        mode = self._mode or "point"
        if mode == "point":
            self.add_region("point", {"x": lon, "y": lat})
            return
        self._corners.append((lon, lat))
        if len(self._corners) == 2:
            (ax, ay), (bx, by) = self._corners
            self._corners = []
            if abs(ax - bx) < 1e-6 or abs(ay - by) < 1e-6:
                self.region_help.value = "The two corners must differ. Try again."
                return
            self.add_region("rectangle", {"xmin": min(ax, bx), "ymin": min(ay, by),
                                          "xmax": max(ax, bx), "ymax": max(ay, by)})
        else:
            self.region_help.value = "First corner set — now click the opposite corner."
            self._draw_regions()

    def add_region(self, kind: str, geometry: dict, name: str | None = None) -> Region:
        self._region_counter += 1
        color = REGION_COLORS[(self._region_counter - 1) % len(REGION_COLORS)]
        region = Region(name or f"Region {self._region_counter}", kind, geometry, color)
        self.regions.append(region)
        if self.region_creator.layout.display != "none":
            self._toggle_region_creator()
        self._refresh_regions()
        return region

    def remove_region(self, region: Region):
        self.regions.remove(region)
        self._refresh_regions()

    def _refresh_regions(self):
        items = []
        for r in self.regions:
            zoom = mini_button("⌖", "Zoom to region")
            delete = mini_button("🗑", "Delete region")
            zoom.on_click(lambda _, r=r: self._zoom_region(r))
            delete.on_click(lambda _, r=r: self.remove_region(r))
            items.append(list_item(f"<b>{r.name}</b><br>{r.describe()}", r.color, [zoom, delete]))
        self.region_list.children = items
        self.ds_region.options = [(r.name, i) for i, r in enumerate(self.regions)]
        self.ds_region.value = len(self.regions) - 1 if self.regions else None
        self._draw_regions()

    def _zoom_region(self, r: Region):
        if r.kind == "point":
            self.app.map.fly_to(r.geometry["x"], r.geometry["y"], 7)
        else:
            g = r.geometry
            self.app.map.fit_bounds((g["xmin"], g["ymin"], g["xmax"], g["ymax"]))

    def _draw_regions(self):
        feats = [r.feature() for r in self.regions]
        for lon, lat in self._corners:
            feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
                          "properties": {"name": "corner", "color": "#ffd84d", "fill": "rgba(255,216,77,0.6)"}})
        self.app.set_regions_layer({"type": "FeatureCollection", "features": feats})

    # ------------------------------------------------------------------
    # time ranges
    # ------------------------------------------------------------------
    def _toggle_tr_creator(self, _=None):
        opening = self.tr_creator.layout.display == "none"
        self.tr_creator.layout.display = "" if opening else "none"
        self.new_tr_btn.description = "Cancel" if opening else "+ New time range"
        if opening:
            day = self.app.time.current_date()
            self.tr_mode.options = [(f"Date shown on map: {day:%m/%d/%y}", "tracked"), ("1 Day", "single"),
                                    ("More than 1 Day", "multi")]
            self.tr_single.value = day
            self.tr_start.value = day - dt.timedelta(days=6)
            self.tr_end.value = day
            self.tr_msg.value = ""
        self._update_tr_creator()

    def _update_tr_creator(self):
        mode = self.tr_mode.value
        self._tr_single_box.layout.display = "" if mode == "single" else "none"
        self._tr_multi_box.layout.display = "" if mode == "multi" else "none"
        self._tr_times_box.layout.display = "" if self.tr_times_mode.value == "times" else "none"

    def _parse_times(self) -> tuple[dt.time, ...]:
        out = []
        for part in self.tr_times.value.replace(";", ",").split(","):
            part = part.strip().lower()
            if not part:
                continue
            pm = part.endswith("pm")
            am = part.endswith("am")
            part = part.removesuffix("pm").removesuffix("am").strip()
            hh, _, mm = part.partition(":")
            h, m = int(hh), int(mm or 0)
            if pm and h < 12:
                h += 12
            if am and h == 12:
                h = 0
            out.append(dt.time(h % 24, m % 60))
        return tuple(out)

    def _create_timerange(self, _=None):
        tz = self.app.time.tz
        mode = self.tr_mode.value
        weekdays = None
        try:
            if mode == "tracked":
                start = end = self.app.time.current_date()
            elif mode == "single":
                start = end = self.tr_single.value
            else:
                start, end = self.tr_start.value, self.tr_end.value
                sel = tuple(i for i, b in enumerate(self.tr_weekday_boxes) if b.value)
                if not sel:
                    raise ValueError("select at least one day of the week")
                weekdays = sel if len(sel) < 7 else None
            if start is None or end is None:
                raise ValueError("pick the date(s)")
            if end < start:
                raise ValueError("the end date is before the start date")
            times = self._parse_times() if self.tr_times_mode.value == "times" else None
            if self.tr_times_mode.value == "times" and not times:
                raise ValueError("enter at least one time")
        except ValueError as e:
            self.tr_msg.value = f"<span style='color:#ff8a80'>Cannot create the time range: {e}</span>"
            return
        tr = TimeRange(f"Time range {len(self.timeranges) + 1}", start, end, tz, weekdays, times,
                       self.tr_tol.value)
        self.add_timerange(tr)
        self._toggle_tr_creator()

    def add_timerange(self, tr: TimeRange) -> TimeRange:
        self.timeranges.append(tr)
        self._refresh_timeranges()
        return tr

    def _refresh_timeranges(self):
        items = []
        for tr in self.timeranges:
            delete = mini_button("🗑", "Delete time range")
            delete.on_click(lambda _, tr=tr: (self.timeranges.remove(tr), self._refresh_timeranges()))
            items.append(list_item(f"<b>{tr.name}</b><br>{tr.describe()}", "#9e9e9e", [delete]))
        self.timerange_list.children = items
        self.ds_tr.options = [(f"{tr.name}: {tr.describe()}", i) for i, tr in enumerate(self.timeranges)]
        self.ds_tr.value = len(self.timeranges) - 1 if self.timeranges else None

    # ------------------------------------------------------------------
    # datasets
    # ------------------------------------------------------------------
    def _toggle_ds_creator(self, _=None):
        opening = self.ds_creator.layout.display == "none"
        self.ds_creator.layout.display = "" if opening else "none"
        self.new_ds_btn.description = "Cancel" if opening else "+ New dataset"
        if opening:
            # default to the molecule shown on the map
            shown = [k for k in MOLECULES if self.app.layer_visible(f"tempo-{k}")]
            if shown:
                self.ds_mol.value = shown[0]
            missing = []
            if not self.regions:
                missing.append("a region")
            if not self.timeranges:
                missing.append("a time range")
            self.ds_msg.value = ("<span style='color:#ffd84d'>First create " + " and ".join(missing) + ".</span>"
                                 if missing else "")

    def _create_dataset(self, _=None):
        if self.ds_region.value is None or self.ds_tr.value is None:
            self.ds_msg.value = "<span style='color:#ff8a80'>Select a region and a time range.</span>"
            return
        region = self.regions[self.ds_region.value]
        tr = self.timeranges[self.ds_tr.value]
        mol = MOLECULES[self.ds_mol.value]
        ds = Dataset(f"{mol.short} · {region.name} · {tr.name}", region, tr, mol.key, self.ds_samples.value)
        self.ds_go.disabled = True
        self.ds_progress.layout.visibility = "visible"
        self.ds_progress.value = 0
        self.ds_msg.value = "Fetching TEMPO data from NASA Earthdata… (this can take a while for long time ranges)"

        def progress(done, total):
            self.ds_progress.max = max(total, 1)
            self.ds_progress.value = done
            self.ds_msg.value = f"Fetching TEMPO data from NASA Earthdata… request {min(done + 1, total)} of {total}"

        try:
            ds.fetch(progress)
        except Exception as e:  # network or service error
            ds.error = str(e)
        finally:
            self.ds_go.disabled = False
            self.ds_progress.layout.visibility = "hidden"
        if ds.error:
            self.ds_msg.value = f"<span style='color:#ff8a80'>Could not get the data: {ds.error}</span>"
            return
        self.ds_msg.value = ""
        self.add_dataset(ds)
        self._toggle_ds_creator()

    def add_dataset(self, ds: Dataset) -> Dataset:
        self.datasets.append(ds)
        self._refresh_datasets()
        self.update_plots()
        return ds

    def _csv_link(self, ds: Dataset) -> str:
        b64 = base64.b64encode(ds.to_csv().encode()).decode()
        fname = ds.name.replace(" · ", "_").replace(" ", "_").replace("₂", "2").replace("₃", "3") + ".csv"
        return (f'<a download="{fname}" href="data:text/csv;base64,{b64}" title="Download CSV" '
                'style="text-decoration:none;font-size:14px">⬇</a>')

    def _refresh_datasets(self):
        items = []
        for ds in self.datasets:
            n = 0 if ds.df is None else len(ds.df)
            eye = mini_button("👁" if ds.show else "◌", "Show / hide in the graphs")
            delete = mini_button("🗑", "Delete dataset")

            def toggle(_, ds=ds):
                ds.show = not ds.show
                self._refresh_datasets()
                self.update_plots()

            def remove(_, ds=ds):
                self.datasets.remove(ds)
                self._refresh_datasets()
                self.update_plots()

            eye.on_click(toggle)
            delete.on_click(remove)
            text = (f"<b>{ds.name}</b><br>{ds.timerange.describe()}<br>"
                    f"{n} timesteps with data · {ds.elapsed:.0f} s")
            items.append(list_item(text, ds.region.color, [eye, html(self._csv_link(ds)), delete]))
        self.dataset_list.children = items

    # ------------------------------------------------------------------
    # plots
    # ------------------------------------------------------------------
    def _axes(self, shown: list[Dataset]):
        mols = list(dict.fromkeys(ds.molecule for ds in shown))
        layout = {
            "paper_bgcolor": "#ffffff", "plot_bgcolor": "#ffffff",
            "legend": {"orientation": "h", "y": -0.22},
            "hovermode": "closest",
        }
        axis_of = {}
        for i, key in enumerate(mols):
            m = MOLECULES[key]
            scale = "" if m.scale == 1 else "10¹⁴ "
            title = f"{m.short} ({scale}{m.unit})"
            name = "yaxis" if i == 0 else f"yaxis{i + 1}"
            spec = {"title": {"text": title}, "gridcolor": "#e6e6e6", "zeroline": False}
            if i > 0:
                spec.update({"overlaying": "y", "side": "right" if i % 2 else "left",
                             "autoshift": True, "anchor": "free", "showgrid": False})
            layout[name] = spec
            axis_of[key] = "y" if i == 0 else f"y{i + 1}"
        return layout, axis_of

    def update_plots(self):
        shown = [ds for ds in self.datasets if ds.show and ds.df is not None]
        self.graph_msg.layout.display = "none" if shown else ""
        self.graph_body.layout.display = "" if shown else "none"
        layout, axis_of = self._axes(shown)
        tz = self.app.time.tz
        traces = []
        for ds in shown:
            df = ds.df
            m = ds.mol
            trace = {
                "type": "scatter", "mode": "lines+markers", "name": ds.name,
                "x": [t.isoformat() for t in df["time_utc"].dt.tz_convert(tz).dt.tz_localize(None)],
                "y": (df["value"] / m.scale).round(4).tolist(),
                "yaxis": axis_of[ds.molecule],
                "line": {"color": ds.region.color, "width": 1.5},
                "marker": {"color": ds.region.color, "size": 6},
                "connectgaps": False,
            }
            if self.g_errbars.value and ds.region.kind == "rectangle":
                trace["error_y"] = {"type": "data", "array": (df["std"].fillna(0) / m.scale).round(4).tolist(),
                                    "visible": True, "thickness": 1}
            traces.append(trace)
            # break the line where there is no data for more than ~3 hours
            if len(df) > 1:
                gaps = df["time_utc"].diff().dt.total_seconds().fillna(0).to_numpy() > 3 * 3600
                if gaps.any():
                    xs, ys, errs = [], [], []
                    for x, y, gap, e in zip(trace["x"], trace["y"], gaps,
                                            trace.get("error_y", {}).get("array", [None] * len(gaps))):
                        if gap:
                            xs.append(None)
                            ys.append(None)
                            errs.append(None)
                        xs.append(x)
                        ys.append(y)
                        errs.append(e)
                    trace["x"], trace["y"] = xs, ys
                    if "error_y" in trace:
                        trace["error_y"]["array"] = errs
        layout["xaxis"] = {"title": {"text": f"Time ({self.app.time.tz_label()})"}, "gridcolor": "#e6e6e6"}
        layout["title"] = {"text": "TEMPO time series", "font": {"size": 15}}
        self.chart.layout = layout
        self.chart.data = traces
        self._update_fold_plot(shown, tz)

    def _update_fold_plot(self, shown, tz):
        layout, axis_of = self._axes(shown)
        fold, bin_ = self.g_fold.value or None, self.g_bin.value or None
        traces = []
        for ds in shown:
            m = ds.mol
            agg = aggregate(ds.df, tz, bin=bin_, fold=fold, method=self.g_method.value, error=self.g_error.value)
            if agg.empty:
                continue
            if fold == "weekday":
                x = [WEEKDAYS[int(v)] for v in agg["x"]]
            elif fold == "month":
                x = [MONTHS[int(v) - 1] for v in agg["x"]]
            elif fold == "hour":
                x = [int(v) for v in agg["x"]]
            else:
                x = [pd.Timestamp(v).tz_localize(None).isoformat() for v in agg["x"]]
            trace = {
                "type": "scatter", "mode": "lines+markers", "name": ds.name, "x": x,
                "y": (agg["value"] / m.scale).round(4).tolist(), "yaxis": axis_of[ds.molecule],
                "line": {"color": ds.region.color}, "marker": {"color": ds.region.color, "size": 7},
                "customdata": agg["n"].tolist(),
                "hovertemplate": "%{x}: %{y}<br>n = %{customdata}<extra>" + ds.name + "</extra>",
            }
            if self.g_error.value and not agg["err"].isna().all():
                trace["error_y"] = {"type": "data", "array": (agg["err"].fillna(0) / m.scale).round(4).tolist(),
                                    "visible": True}
            traces.append(trace)
        titles = {"hour": f"Hour of day ({self.app.time.tz_label()})", "weekday": "Day of week",
                  "month": "Month", None: f"Time ({self.app.time.tz_label()})"}
        layout["xaxis"] = {"title": {"text": titles[fold]}, "gridcolor": "#e6e6e6"}
        if fold == "hour":
            layout["xaxis"].update({"dtick": 1})
        elif fold == "weekday":
            layout["xaxis"].update({"categoryorder": "array", "categoryarray": WEEKDAYS})
        elif fold == "month":
            layout["xaxis"].update({"categoryorder": "array", "categoryarray": MONTHS})
        method = dict((v, k) for k, v in METHOD_OPTIONS)[self.g_method.value]
        layout["title"] = {"text": f"{method} by {titles[fold].split(' (')[0].lower()}" if fold else
                           f"{method} per {dict((v, k) for k, v in BIN_OPTIONS)[bin_].lower()}"
                           if bin_ else "Time series", "font": {"size": 15}}
        self.fold_chart.layout = layout
        self.fold_chart.data = traces
