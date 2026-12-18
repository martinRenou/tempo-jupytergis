"""Date / time selection: date picker, timezone, hourly slider and playback."""

from __future__ import annotations

import bisect
import datetime as dt
from typing import Callable
from zoneinfo import ZoneInfo

import ipywidgets as widgets

from . import config
from .services import TempoService
from .ui import box, button, html


class TimeControl:
    def __init__(self, service_getter: Callable[[], TempoService], on_time: Callable[[int], None],
                 on_date: Callable[[dt.date], None]):
        self._service = service_getter
        self._on_time = on_time
        self._on_date = on_date
        self.tz = "US/Eastern"
        self.steps: list[int] = []  # timesteps (ms, UTC) of the selected local day
        self._muted = False

        self.badge = html("", "tl-time-badge-host")
        self.slider = widgets.IntSlider(value=0, min=0, max=0, readout=False, continuous_update=False,
                                        layout=widgets.Layout(flex="1 1 auto", width="auto"))
        self.slider.add_class("tl-time-slider")
        self.play = widgets.Play(value=0, min=0, max=0, interval=1500, show_repeat=False,
                                 layout=widgets.Layout(width="auto"))
        widgets.jslink((self.play, "value"), (self.slider, "value"))
        self.speed = widgets.Dropdown(options=["0.25x", "0.50x", "0.75x", "1.00x", "1.50x"], value="1.00x",
                                      layout=widgets.Layout(width="80px"), tooltip="Playback rate")
        self.speed.observe(lambda ch: setattr(self.play, "interval", int(1500 / float(ch["new"][:-1]))), "value")
        self.first_label = html("", "tl-help")
        self.last_label = html("", "tl-help")

        self.date = widgets.DatePicker(description="", layout=widgets.Layout(width="190px"))
        self.tz_dropdown = widgets.Dropdown(description="Timezone", layout=widgets.Layout(width="290px"))
        self.prev_day = button("«", "tl-outline", "Previous day with data", width="34px")
        self.next_day = button("»", "tl-outline", "Next day with data", width="34px")
        self.latest_btn = button("Latest available data", "tl-outline")
        self.status = html("", "tl-status")

        self.slider.observe(self._slider_changed, "value")
        self.date.observe(self._date_changed, "value")
        self.tz_dropdown.observe(self._tz_changed, "value")
        self.prev_day.on_click(lambda _: self._shift_day(-1))
        self.next_day.on_click(lambda _: self._shift_day(+1))
        self.latest_btn.on_click(lambda _: self.go_latest())

        self.time_row = box([self.badge, self.play, self.first_label, self.slider, self.last_label, self.speed],
                            "tl-time-row", vertical=False)
        self.explore = box([
            html('<div class="tl-section-title">Explore Map View</div>'
                 '<div class="tl-section-sub">Select a date and timezone to display</div>'),
            box([self.date, self.tz_dropdown], vertical=False, gap="12px", align_items="center",
                padding="0 8px", flex_flow="row wrap"),
            box([self.prev_day, self.latest_btn, self.next_day], vertical=False, padding="6px 8px", gap="4px"),
        ])
        self._update_tz_options()

    # ------------------------------------------------------------------
    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.tz)

    def tz_label(self, day: dt.date | None = None) -> str:
        day = day or self.current_date()
        for name, std, dst in config.TIMEZONES:
            if name == self.tz:
                noon = dt.datetime.combine(day, dt.time(12), tzinfo=ZoneInfo(name))
                return dst if noon.dst() else std
        return self.tz

    def _update_tz_options(self):
        day = self.date.value or dt.date.today()
        self._muted = True
        opts = []
        for name, std, dst in config.TIMEZONES:
            noon = dt.datetime.combine(day, dt.time(12), tzinfo=ZoneInfo(name))
            opts.append((dst if noon.dst() else std, name))
        self.tz_dropdown.options = opts
        self.tz_dropdown.value = self.tz
        self._muted = False

    def current_date(self) -> dt.date:
        return self.date.value or dt.date.today()

    @property
    def time_ms(self) -> int | None:
        if not self.steps:
            return None
        return self.steps[min(self.slider.value, len(self.steps) - 1)]

    def format_time(self, t_ms: int) -> str:
        local = dt.datetime.fromtimestamp(t_ms / 1000, self.zone)
        return local.strftime("%m/%d/%Y %-I:%M %p")

    # ------------------------------------------------------------------
    def load_day(self, day: dt.date, keep_time: int | None = None, prefer: str = "first") -> None:
        """Select ``day`` and load its timesteps."""
        svc = self._service()
        z = self.zone
        t0 = int(dt.datetime.combine(day, dt.time(0), tzinfo=z).timestamp() * 1000)
        t1 = int(dt.datetime.combine(day + dt.timedelta(days=1), dt.time(0), tzinfo=z).timestamp() * 1000) - 1
        try:
            steps = svc.timesteps_between(t0, t1)
            self.status.value = ""
        except Exception as e:
            steps = []
            self.status.value = f"<span style='color:#ff8a80'>Could not load TEMPO timesteps: {e}</span>"
        self.steps = steps
        self._muted = True
        self.date.value = day
        self._update_tz_options()
        n = max(len(steps) - 1, 0)
        self.slider.max = n
        self.play.max = n
        if steps:
            if keep_time is not None:
                idx = min(range(len(steps)), key=lambda i: abs(steps[i] - keep_time))
            elif prefer == "last":
                idx = n
            else:
                idx = 0
            self.slider.value = idx
            self.play.value = idx
            local = [dt.datetime.fromtimestamp(s / 1000, z) for s in (steps[0], steps[-1])]
            self.first_label.value = local[0].strftime("%-I:%M %p")
            self.last_label.value = local[1].strftime("%-I:%M %p")
        else:
            self.slider.value = 0
            self.first_label.value = self.last_label.value = ""
            if not self.status.value:
                self.status.value = (f"No TEMPO data on {day:%b %-d, %Y}. TEMPO observes during daytime; "
                                     "data are released with a ~1 day delay.")
        self._muted = False
        self._on_date(day)
        self._emit()

    def go_latest(self) -> None:
        latest = self._service().latest()
        if latest is None:
            self.status.value = "<span style='color:#ff8a80'>No TEMPO data available.</span>"
            return
        day = dt.datetime.fromtimestamp(latest / 1000, self.zone).date()
        self.load_day(day, prefer="first")

    def _shift_day(self, direction: int) -> None:
        svc = self._service()
        all_steps = svc.timesteps()
        z = self.zone
        day = self.current_date()
        if direction > 0:
            edge = int(dt.datetime.combine(day + dt.timedelta(days=1), dt.time(0), tzinfo=z).timestamp() * 1000)
            i = bisect.bisect_left(all_steps, edge)
            if i >= len(all_steps):
                self.status.value = "This is the latest available day."
                return
            target = all_steps[i]
        else:
            edge = int(dt.datetime.combine(day, dt.time(0), tzinfo=z).timestamp() * 1000)
            i = bisect.bisect_left(all_steps, edge) - 1
            if i < 0:
                self.status.value = "This is the first available day."
                return
            target = all_steps[i]
        self.load_day(dt.datetime.fromtimestamp(target / 1000, z).date())

    # ------------------------------------------------------------------
    def _emit(self):
        t = self.time_ms
        if t is None:
            self.badge.value = f'<span class="tl-time-badge">{self.current_date():%m/%d/%Y} — no data</span>'
            return
        self.badge.value = f'<span class="tl-time-badge">{self.format_time(t)}</span>'
        self._on_time(t)

    def _slider_changed(self, _change):
        if not self._muted:
            self._emit()

    def _date_changed(self, change):
        if self._muted or change["new"] is None:
            return
        self.load_day(change["new"])

    def _tz_changed(self, change):
        if self._muted or change["new"] is None:
            return
        keep = self.time_ms
        self.tz = change["new"]
        day = dt.datetime.fromtimestamp(keep / 1000, self.zone).date() if keep else self.current_date()
        self.load_day(day, keep_time=keep)
