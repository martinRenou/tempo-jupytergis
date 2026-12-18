"""The TEMPO Lab application: assembles the map, layer cards, time controls
and analysis panel into one ipywidgets layout."""

from __future__ import annotations

import datetime as dt
import json
import math

import ipywidgets as widgets

from . import config
from .analysis import AnalysisPanel
from .config import FOR_BBOX, MOLECULES, NATIVE_RES
from .mapview import MapView, outline_symbology, point_symbology, region_symbology
from .services import fetch_aqi, fetch_fires, geocode, image_service_url, tempo_service
from .timecontrol import TimeControl
from .ui import (
    LayerCard, aqi_legend, box, button, fire_legend, html, landuse_legend, molecule_colorbar,
    population_legend, power_plant_legend, style_widget,
)

#: default layer cards, from top to bottom (the first card is drawn on top)
DEFAULT_ORDER = [
    "labels", "roads", "tempo-no2", "tempo-hcho", "tempo-o3", "tempo-o3trop",
    "aqi", "pop-dens", "land-use", "power-plants", "hms-fire",
]
ALWAYS_SHOWN = 3  # number of cards shown before "Show me more!"

def mercator_height(bbox, width: int) -> int:
    """Pixel height of a Web Mercator image of ``bbox`` that is ``width`` pixels wide."""
    x0, y0, x1, y1 = bbox
    merc = lambda lat: math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))  # noqa: E731
    return max(1, int(round(width * (merc(y1) - merc(y0)) / math.radians(x1 - x0))))


# Images are requested in Web Mercator (imageSR=3857): the MapLibre viewer draws
# image layers with a linear Web Mercator mapping of their corners.
FULL_BASE_SIZE = (3100, mercator_height(FOR_BBOX, 3100))  # full field of regard image (0.05° per px in x)
MAX_IMAGE_PX = 4096

HOW_TO = """
<div class="tl-info" style="border:none;font-size:13px">
<h4>How to use TEMPO Lab</h4>
<ol style="margin:0;padding-left:18px">
<li><b>Choose datasets</b> in the left panel: tick a card to show it on the map, use the slider for its
opacity and ▲▼ to change the drawing order. Click <i>Show me more!</i> for more layers (other TEMPO molecules,
air quality index, population, land use, power plants, fires).</li>
<li><b>Pick a date and timezone</b> under the map, then move the time slider or press ▶ to animate the hourly
TEMPO observations of that day.</li>
<li><b>Explore the map</b>: drag to pan, scroll to zoom, or search for a city or zip code.</li>
<li><b>Investigate</b> in the right panel: create a <i>region</i> (a rectangle or a point), a <i>time range</i>
and then a <i>dataset</i> to download TEMPO measurements and see them in the graphs below the app.
Stack the data by hour of day or day of week to reveal daily and weekly cycles.</li>
</ol></div>
"""

ABOUT = """
<div class="tl-info" style="border:none;font-size:13px">
<h4>About</h4>
<p>This notebook is a re-implementation of
<a href="https://projects.cosmicds.cfa.harvard.edu/tempo-lab/" target="_blank">TEMPO Lab</a>,
created by the <a href="https://cosmicds.cfa.harvard.edu" target="_blank">Cosmic Data Stories</a> team
(Center for Astrophysics | Harvard &amp; Smithsonian) in partnership with the Smithsonian BEST AQI program.
It is built with Jupyter widgets, anywidget and <a href="https://github.com/geojupyter/jupytergis" target="_blank">JupyterGIS</a>
and runs entirely in your browser.</p>
<p><b>Data:</b> NASA TEMPO L3 hourly products from <a href="https://gis.earthdata.nasa.gov" target="_blank">NASA Earthdata GIS</a>;
EPA AirNow; NOAA Hazard Mapping System; CIESIN GPWv4; Esri / Impact Observatory Sentinel‑2 land cover;
U.S. EIA power plants; basemaps © Esri and OpenStreetMap contributors; place search by Photon (komoot).</p>
</div>
"""


class TempoLab:
    """TEMPO Lab in a notebook. Display the instance to show the app."""

    def __init__(self, map_height: str = "max(440px, calc(100vh - 250px))"):
        self.map = MapView(height=map_height)
        self.order = list(DEFAULT_ORDER)
        self.rgb = False
        self._image_keys: dict[str, tuple] = {}
        self._last_request: dict[float, tuple] = {}

        self.time = TimeControl(self._primary_service, self._on_time, self._on_date)
        self.cards: dict[str, LayerCard] = {}
        self._build_cards()

        # base map (always at the bottom)
        self.map.add_raster("basemap", config.BASEMAP_URL, "Basemap", attribution=config.ESRI_ATTRIBUTION)

        self.analysis = AnalysisPanel(self)
        self._build_layout()
        self.map.on_view_change(lambda view: self._refresh_images())

        # initial state: latest TEMPO data, default layers on
        for key in self.order:
            if self.cards[key].visible:
                self._ensure_layer(key)
        self._apply_order()
        self.time.go_latest()

    # ------------------------------------------------------------------
    # display
    # ------------------------------------------------------------------
    def _ipython_display_(self):
        from IPython.display import display

        display(self.widget)

    @property
    def regions(self):
        return self.analysis.regions

    @property
    def timeranges(self):
        return self.analysis.timeranges

    @property
    def datasets(self):
        return {ds.name: ds for ds in self.analysis.datasets}

    # ------------------------------------------------------------------
    # layer cards
    # ------------------------------------------------------------------
    def _build_cards(self):
        common = dict(on_visible=self._on_visible, on_opacity=self._on_opacity, on_move=self._on_move)
        names = config.LAYER_TEXT["names"]
        self.cards["labels"] = LayerCard("labels", "Place Labels", visible=True, **common)
        self.cards["roads"] = LayerCard("roads", "Roads & Boundaries", visible=True, opacity=0.8, **common)
        for key, mol in MOLECULES.items():
            self.cards[f"tempo-{key}"] = LayerCard(
                f"tempo-{key}", mol.title, visible=(key == "no2"), opacity=0.9,
                legend=molecule_colorbar(mol), info_key=mol.info_key, **common,
            )
        self.cards["aqi"] = LayerCard("aqi", names["aqi-layer-aqi"], legend=aqi_legend(),
                                      info_key="aqi-layer-aqi", **common)
        self.cards["pop-dens"] = LayerCard("pop-dens", names["pop-dens"], opacity=0.8, legend=population_legend(),
                                           info_key="pop-dens", **common)
        self.cards["land-use"] = LayerCard("land-use", names["land-use"], opacity=0.8, legend=landuse_legend(),
                                           info_key="land-use", **common)
        self.cards["power-plants"] = LayerCard("power-plants", "Power Plants", legend=power_plant_legend(),
                                               info_key="power-plants-layer", **common)
        self.cards["hms-fire"] = LayerCard("hms-fire", names["hms-fire"], legend=fire_legend(),
                                           info_key="hms-fire", **common)

    def layer_visible(self, key: str) -> bool:
        card = self.cards.get(key)
        return bool(card and card.visible)

    def _on_visible(self, key: str, visible: bool):
        if visible:
            self._ensure_layer(key)
            self._apply_order()
            self._refresh_layer(key)
        self.map.set_visible(key, visible)
        if key.startswith("tempo-"):
            # the time slider follows the top-most visible TEMPO layer
            self._update_preload()

    def _on_opacity(self, key: str, opacity: float):
        self.map.set_opacity(key, opacity)

    def _on_move(self, key: str, direction: int):
        i = self.order.index(key)
        j = i + direction
        if not 0 <= j < len(self.order):
            return
        self.order[i], self.order[j] = self.order[j], self.order[i]
        self._layout_cards()
        self._apply_order()

    def _apply_order(self):
        self.map.set_order(["regions", "for"] + self.order)

    # ------------------------------------------------------------------
    # layers
    # ------------------------------------------------------------------
    def _ensure_layer(self, key: str):
        if self.map.has(key):
            return
        card = self.cards.get(key)
        opacity = card.opacity.value if card else 1.0
        name = card.checkbox.description if card else key
        try:
            if key == "labels":
                self.map.add_raster(key, config.LABELS_URL, name, opacity, config.ESRI_ATTRIBUTION)
            elif key == "roads":
                self.map.add_raster(key, config.ROADS_URL, name, opacity, config.ESRI_ATTRIBUTION)
            elif key.startswith("tempo-") or key in ("pop-dens", "land-use"):
                url, bbox = self._image_for(key) or (None, None)
                if url is None:  # no data yet: use a transparent placeholder until we have one
                    url, bbox = self._blank_image(), FOR_BBOX
                self.map.add_image(key, url, bbox, name, opacity)
                self._image_keys[key] = (url, bbox)
            elif key == "power-plants":
                with open(config.DATA_DIR / "power_plants.geojson", encoding="utf-8") as f:
                    data = json.load(f)
                self.map.add_geojson(key, data, name, point_symbology(None, "property"), opacity)
            elif key == "aqi":
                self.map.add_geojson(key, self._fetch_points(key), name, point_symbology(6), opacity)
            elif key == "hms-fire":
                data = self._fetch_points(key)
                for feat in data["features"]:
                    feat["properties"]["color"] = "#ff4500"
                self.map.add_geojson(key, data, name, point_symbology(3.5, "#7a1f00"), opacity)
            elif key == "for":
                with open(config.DATA_DIR / "tempo_for.geojson", encoding="utf-8") as f:
                    data = json.load(f)
                self.map.add_geojson(key, data, "TEMPO Field of Regard", outline_symbology("#c000ff", 2))
            elif key == "regions":
                self.map.add_geojson(key, {"type": "FeatureCollection", "features": []}, "My regions",
                                     region_symbology())
        except Exception as e:
            if card:
                card.set_status(f"Could not load this layer: {e}", error=True)

    def _blank_image(self) -> str:
        # 1x1 transparent PNG
        return ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA"
                "60e6kgAAAABJRU5ErkJggg==")

    def set_regions_layer(self, data: dict):
        if not self.map.has("regions"):
            self._ensure_layer("regions")
            self._apply_order()
        self.map.set_geojson("regions", data)

    # ---- images ---------------------------------------------------------
    def _image_request(self, native_res: float):
        """Bounding box and pixel size of the image for the current view."""
        view = self.map.view()
        x0, y0, x1, y1 = view["bbox"]
        fx0, fy0, fx1, fy1 = FOR_BBOX
        w, h = x1 - x0, y1 - y0
        # pad the view so small pans do not need a new image
        px0, py0, px1, py1 = x0 - 0.25 * w, y0 - 0.25 * h, x1 + 0.25 * w, y1 + 0.25 * h
        bx0, by0, bx1, by1 = max(px0, fx0), max(py0, fy0), min(px1, fx1), min(py1, fy1)
        if bx1 <= bx0 or by1 <= by0:
            return None
        deg_per_px = view["deg_per_px"]
        res = max(native_res, deg_per_px)
        # keep the previous image while it covers the view at a suitable resolution,
        # so that small pans and zooms do not swap the images
        last = self._last_request.get(native_res)
        if last is not None:
            (lx0, ly0, lx1, ly1), (lw, lh) = last
            last_res = (lx1 - lx0) / lw  # degrees of longitude per pixel
            vx0, vy0, vx1, vy1 = max(x0, fx0), max(y0, fy0), min(x1, fx1), min(y1, fy1)
            covers = lx0 <= vx0 + 1e-9 and ly0 <= vy0 + 1e-9 and lx1 >= vx1 - 1e-9 and ly1 >= vy1 - 1e-9
            if covers and res / 1.6 <= last_res <= res * 1.6:
                return last
        req = self._compute_request(deg_per_px, res, native_res, (bx0, by0, bx1, by1))
        self._last_request[native_res] = req
        return req

    def _compute_request(self, deg_per_px, res, native_res, padded):
        fx0, fy0, fx1, fy1 = FOR_BBOX
        bx0, by0, bx1, by1 = padded
        if (bx1 - bx0) >= 0.6 * (fx1 - fx0) or deg_per_px > 0.07:
            if native_res >= NATIVE_RES:  # TEMPO: a fixed, cacheable full image
                return FOR_BBOX, FULL_BASE_SIZE
        # snap to a grid so that the URLs can be reused from the browser cache
        step = res * 64
        bx0, by0 = math.floor(bx0 / step) * step, math.floor(by0 / step) * step
        bx1, by1 = math.ceil(bx1 / step) * step, math.ceil(by1 / step) * step
        W = (bx1 - bx0) / res
        H = mercator_height((bx0, by0, bx1, by1), max(1, int(round(W))))
        scale = max(W / MAX_IMAGE_PX, H / MAX_IMAGE_PX, 1)
        size = (max(1, int(round(W / scale))), max(1, int(round(H / scale))))
        return (bx0, by0, bx1, by1), size

    def _image_for(self, key: str):
        if key.startswith("tempo-"):
            t = self._tempo_time(key)
            card = self.cards[key]
            if t is None:
                card.set_status("No data within an hour of the selected time.")
                return None
            card.set_status("")
            req = self._image_request(NATIVE_RES)
            if req is None:
                return None
            bbox, size = req
            return tempo_service(key[6:]).image_url(t, bbox, size, rgb=self.rgb), bbox
        if key == "pop-dens":
            req = self._image_request(0.008)
            if req is None:
                return None
            bbox, size = req
            return image_service_url(config.POPULATION_URL, bbox, size, config.population_rendering_rule(),
                                     config.POPULATION_TIME), bbox
        if key == "land-use":
            req = self._image_request(0.0002)
            if req is None:
                return None
            bbox, size = req
            return image_service_url(config.LANDUSE_URL, bbox, size, config.LANDUSE_RULE,
                                     config.LANDUSE_TIME), bbox
        return None

    def _tempo_time(self, key: str) -> int | None:
        t = self.time.time_ms
        if t is None:
            return None
        svc = tempo_service(key[6:])
        try:
            nearest = svc.nearest(t)
        except Exception:
            return None
        if nearest is None or abs(nearest - t) > 3_600_000:
            return None
        return nearest

    def _refresh_layer(self, key: str):
        if not self.map.has(key):
            return
        if key.startswith("tempo-") or key in ("pop-dens", "land-use"):
            res = self._image_for(key)
            if res is None:
                url, bbox = self._blank_image(), FOR_BBOX
            else:
                url, bbox = res
            if self._image_keys.get(key) != (url, bbox):
                self._image_keys[key] = (url, bbox)
                self.map.set_image(key, url, bbox)
        elif key in ("aqi", "hms-fire"):
            data = self._fetch_points(key)
            if key == "hms-fire":
                for feat in data["features"]:
                    feat["properties"]["color"] = "#ff4500"
            self.map.set_geojson(key, data)

    def _refresh_images(self):
        for key in self.order:
            if (key.startswith("tempo-") or key in ("pop-dens", "land-use")) and self.layer_visible(key):
                self._refresh_layer(key)

    def _fetch_points(self, key: str) -> dict:
        day = self.time.current_date()
        card = self.cards[key]
        card.set_status(f"Loading data for {day:%b %-d, %Y}…")
        try:
            data = fetch_aqi(day) if key == "aqi" else fetch_fires(day)
            n = len(data["features"])
            what = "monitoring sites" if key == "aqi" else "fire detections"
            card.set_status(f"{n} {what} on {day:%b %-d, %Y}")
            return data
        except Exception as e:
            card.set_status(f"No data for {day:%b %-d, %Y} ({e})", error=True)
            return {"type": "FeatureCollection", "features": []}

    # ---- time -----------------------------------------------------------
    def _primary_service(self):
        for key in self.order:
            if key.startswith("tempo-") and self.layer_visible(key):
                return tempo_service(key[6:])
        return tempo_service("no2")

    def _on_time(self, t_ms: int):
        for key in self.order:
            if key.startswith("tempo-") and self.layer_visible(key):
                self._refresh_layer(key)

    def _on_date(self, day: dt.date):
        for key in ("aqi", "hms-fire"):
            if self.layer_visible(key) and self.map.has(key):
                self._refresh_layer(key)
        self._update_preload()

    def _update_preload(self):
        """Warm the browser cache with the full-extent images of the day for smooth playback."""
        if not hasattr(self, "preload"):
            return
        urls = []
        for key in self.order:
            if key.startswith("tempo-") and self.layer_visible(key):
                svc = tempo_service(key[6:])
                for t in self.time.steps:
                    nearest = svc.nearest(t)
                    if nearest is not None and abs(nearest - t) <= 3_600_000:
                        urls.append(svc.image_url(nearest, FOR_BBOX, FULL_BASE_SIZE, rgb=self.rgb))
        imgs = "".join(f'<img src="{u}" loading="eager" alt="" width="1" height="1">' for u in dict.fromkeys(urls))
        self.preload.value = f'<div style="position:absolute;width:1px;height:1px;overflow:hidden;opacity:0">{imgs}</div>'

    # ------------------------------------------------------------------
    # layout
    # ------------------------------------------------------------------
    def _layout_cards(self):
        shown = self.order if self.show_more.value else [
            k for k in self.order if k in DEFAULT_ORDER[:ALWAYS_SHOWN] or self.cards[k].visible
        ]
        self.cards_box.children = [self.cards[k].widget for k in shown]
        self.more_btn.description = "Show me less" if self.show_more.value else "Show me more!"
        self.options_box.layout.display = "" if self.show_more.value else "none"

    def _build_layout(self):
        # ---- left panel
        self.cards_box = box([])
        self.show_more = widgets.Checkbox(value=False)
        self.more_btn = button("Show me more!")
        self.more_btn.on_click(lambda _: (setattr(self.show_more, "value", not self.show_more.value),
                                          self._layout_cards()))
        self.rgb_box = widgets.Checkbox(value=False, description="Use single-color TEMPO layers", indent=False)
        self.for_box = widgets.Checkbox(value=False, description="Show TEMPO field of regard", indent=False)
        for c in (self.rgb_box, self.for_box):
            c.add_class("tl-option")
        self.rgb_box.observe(self._toggle_rgb, "value")
        self.for_box.observe(self._toggle_for, "value")
        self.options_box = box([self.rgb_box, self.for_box], padding="6px 0 0 0")
        self._layout_cards()
        left = box([
            html('<div class="tl-intro">Choose datasets to view with the TEMPO Data.<ul>'
                 "<li>Use ▲▼ to re-order data layers.</li><li>Use slider to adjust layer opacity.</li></ul></div>"),
            self.cards_box,
            box([self.more_btn], vertical=False, justify_content="center"),
            self.options_box,
        ], "tl-left", width="290px", min_width="250px")

        # ---- center
        self.search = widgets.Text(placeholder="Enter city or zip", continuous_update=False,
                                   layout=widgets.Layout(width="260px"))
        self.search_btn = button("🔍", "tl-plain", "Search", width="40px")
        self.search_results = widgets.Dropdown(options=[], layout=widgets.Layout(width="320px", display="none"))
        self.home_btn = button("⌂ Home view", "tl-plain", "Zoom out to the whole TEMPO field of view")
        self.search.observe(lambda ch: self._do_search(), "value")
        self.search_btn.on_click(lambda _: self._do_search())
        self.search_results.observe(self._go_result, "value")
        self.home_btn.on_click(lambda _: self.map.home())
        self.preload = widgets.HTML("", layout=widgets.Layout(height="0px", overflow="hidden"))
        map_header = box([html("TEMPO Data Viewer", flex="1 1 auto")], "tl-map-header", vertical=False)
        center = box([
            map_header,
            box([self.search, self.search_btn, self.search_results, self.home_btn], "tl-search", vertical=False),
            self.map.output,
            self.map.picker,
            self.time.time_row,
            self.time.status,
            self.time.explore,
            self.preload,
        ], "tl-center")

        # ---- right panel
        right = box([self.analysis.widget], "tl-right", width="340px", min_width="280px")

        # ---- header
        self.help_box = html(HOW_TO)
        self.help_box.layout.display = "none"
        self.about_box = html(ABOUT)
        self.about_box.layout.display = "none"
        help_btn = button("? Guide", "tl-outline", "How to use TEMPO Lab")
        about_btn = button("≡ About", "tl-outline", "About this app and its data")
        help_btn.on_click(lambda _: self._toggle(self.help_box))
        about_btn.on_click(lambda _: self._toggle(self.about_box))
        header = box([
            html('<span class="tl-logo">🛰️</span>'),
            html('<div class="tl-title">TEMPO Lab: Investigate Air Quality</div>', flex="1 1 auto"),
            help_btn, about_btn,
        ], "tl-header", vertical=False)

        self.widget = box([
            style_widget(),
            header,
            box([self.help_box, self.about_box], padding="0 16px"),
            box([left, center, right], "tl-columns", vertical=False),
            self.analysis.graphs,
            html('<div class="tl-footer">Notebook edition of TEMPO Lab (Cosmic Data Stories, CfA). '
                 "TEMPO data: NASA Earthdata GIS (~24 h latency). Built with JupyterGIS, ipywidgets and anywidget.</div>"),
        ], "tempo-lab")

    @staticmethod
    def _toggle(w):
        w.layout.display = "" if w.layout.display == "none" else "none"

    def _toggle_rgb(self, change):
        self.rgb = change["new"]
        for key, mol in MOLECULES.items():
            self.cards[f"tempo-{key}"].set_legend(molecule_colorbar(mol, self.rgb))
        self._refresh_images()
        self._update_preload()

    def _toggle_for(self, change):
        if change["new"]:
            self._ensure_layer("for")
            self._apply_order()
        self.map.set_visible("for", change["new"])

    def _do_search(self):
        query = self.search.value.strip()
        if not query:
            return
        try:
            places = geocode(query)
        except Exception as e:
            self.time.status.value = f"<span style='color:#ff8a80'>Search failed: {e}</span>"
            return
        if not places:
            self.time.status.value = f"No place found for “{query}”."
            return
        self._places = places
        self.search_results.unobserve(self._go_result, "value")
        self.search_results.options = [(p.name, i) for i, p in enumerate(places)]
        self.search_results.value = 0
        self.search_results.observe(self._go_result, "value")
        self.search_results.layout.display = "" if len(places) > 1 else "none"
        self._go_to(places[0])

    def _go_result(self, change):
        if change["new"] is not None:
            self._go_to(self._places[change["new"]])

    def _go_to(self, place):
        self.time.status.value = f"📍 {place.name}"
        self.map.fly_to(place.lon, place.lat, 8)
