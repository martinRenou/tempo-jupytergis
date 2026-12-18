"""The JupyterGIS map and the layers it shows.

The map is a :class:`jupytergis.GISDocument`.  Layers are created lazily (the
first time they are made visible) and are then updated in place by writing to
the shared document, which JupyterGIS renders with OpenLayers.

ArcGIS image services (TEMPO, population density, land use) do not offer map
tiles, so they are shown as image layers rendered for the current view by the
service's ``exportImage`` endpoint.  When the user pans or zooms, the map view
is synchronized back to Python and the images are re-requested for the new
extent, at a resolution that matches the zoom level.
"""

from __future__ import annotations

import asyncio
import math
import uuid
from typing import Callable

import ipywidgets as widgets
from jupytergis import GISDocument, constant, field, vega_expr

from .picker import MapPicker


WEB_MERCATOR_R = 6378137.0

# continental view used by the home button
#: MapLibre zoom levels (512 px tiles: one level below the OpenLayers ones)
HOME = {"latitude": 40.0, "longitude": -97.0, "zoom": 2.6}
MAP_ADAPTER = "maplibre"


def mercator_to_lonlat(x: float, y: float) -> tuple[float, float]:
    lon = math.degrees(x / WEB_MERCATOR_R)
    lat = math.degrees(2 * math.atan(math.exp(y / WEB_MERCATOR_R)) - math.pi / 2)
    return lon, lat


def lonlat_to_mercator(lon: float, lat: float) -> tuple[float, float]:
    lat = max(min(lat, 85.0), -85.0)
    x = math.radians(lon) * WEB_MERCATOR_R
    y = math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) * WEB_MERCATOR_R
    return x, y


def _defer(fn: Callable) -> None:
    """Run ``fn`` soon, outside of the current Y-document callback."""
    try:
        asyncio.get_event_loop().call_soon(fn)
    except Exception:
        fn()


class MapView:
    """Wraps a GISDocument and keeps track of the app layers."""

    def __init__(self, height: str = "560px"):
        self.doc = GISDocument(
            latitude=HOME["latitude"], longitude=HOME["longitude"], zoom=HOME["zoom"],
            map_adapter=MAP_ADAPTER,
        )
        self._layers: dict[str, str] = {}  # app key -> layer id
        self._sources: dict[str, str] = {}  # app key -> source id
        self._view_callbacks: list[Callable] = []
        self._layer_callbacks: list[Callable] = []
        self._last_view = None

        self.output = widgets.Output(layout=widgets.Layout(height=height, width="100%"))
        self.output.add_class("tl-map-output")
        cls = f"tl-map-{uuid.uuid4().hex[:8]}"
        self.output.add_class(cls)
        #: invisible helper turning clicks / drags on the map into coordinates
        self.picker = MapPicker(selector=f".{cls} .maplibregl-map")
        self.picker.extent = self._mercator_extent()
        with self.output:
            from IPython.display import display

            display(self.doc)

        self.doc._options.observe(self._on_options)
        self.doc._layers.observe(self._on_layers)

    # ------------------------------------------------------------------
    # view
    # ------------------------------------------------------------------
    def _mercator_extent(self) -> list[float]:
        x0, y0, x1, y1 = self.view()["bbox"]
        return [*lonlat_to_mercator(x0, y0), *lonlat_to_mercator(x1, y1)]

    def on_pick(self, callback: Callable[[str, list], None]) -> None:
        """Call ``callback(kind, coords)`` when a point is clicked or a rectangle drawn with the picker."""
        def handler(change):
            pick = change["new"]
            if pick:
                callback(pick["kind"], pick["coords"])
        self.picker.observe(handler, "pick")

    def view(self) -> dict:
        """Current view: ``zoom``, ``center``, ``bbox`` (lon/lat) and ``deg_per_px``."""
        opts = dict(self.doc._options)
        zoom = float(opts.get("zoom", HOME["zoom"]))
        center = (float(opts.get("longitude", HOME["longitude"])), float(opts.get("latitude", HOME["latitude"])))
        extent = opts.get("extent")
        bbox = None
        if extent and len(extent) == 4:
            x0, y0 = mercator_to_lonlat(extent[0], extent[1])
            x1, y1 = mercator_to_lonlat(extent[2], extent[3])
            bbox = (x0, y0, x1, y1)
        if bbox is None:
            # approximate from the zoom level (MapLibre: 512 px tiles)
            w, h = self.picker.size or (1000, 560)
            deg_per_px = 360 / (512 * 2**zoom)
            hw, hh = w / 2 * deg_per_px, h / 2 * deg_per_px
            bbox = (center[0] - hw, center[1] - hh, center[0] + hw, center[1] + hh)
        width = self.picker.size[0] if self.picker.size else 0
        deg_per_px = (bbox[2] - bbox[0]) / width if width else 360 / (512 * 2**zoom)
        return {"zoom": zoom, "center": center, "bbox": bbox, "deg_per_px": deg_per_px}

    def fly_to(self, lon: float, lat: float, zoom: float | None = None) -> None:
        """Center the map on ``lon, lat`` (keeping the current zoom if ``zoom`` is None)."""
        view = self.view()
        x0, y0, x1, y1 = view["bbox"]
        scale = 2 ** (view["zoom"] - zoom) if zoom is not None else 1.0
        hw, hh = (x1 - x0) * scale / 2, (y1 - y0) * scale / 2
        self.fit_bounds((lon - hw, lat - hh, lon + hw, lat + hh))

    def fit_bounds(self, bbox: tuple[float, float, float, float]) -> None:
        """Zoom the map to a lon/lat bounding box.

        JupyterGIS only applies the view options of the document once, when the
        map is created; afterwards the frontend owns the view.  Moving the map
        from Python is done with ``zoom_to_layer`` on an invisible layer that
        covers the target box (a fresh layer each time, so that the frontend
        waits for it to be rendered before zooming).
        """
        x0, y0, x1, y1 = bbox
        y0, y1 = max(y0, -85), min(y1, 85)
        data = {"type": "FeatureCollection", "features": [{
            "type": "Feature", "properties": {},
            "geometry": {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]},
        }]}
        self.remove("_zoom_target")
        self.add_geojson("_zoom_target", data, "Zoom target", [constant([0, 0, 0, 0]).encoding("stroke", "fill")], 0.0)
        self.doc.zoom_to_layer(self._layers["_zoom_target"])

    def home(self) -> None:
        self.fly_to(HOME["longitude"], HOME["latitude"], HOME["zoom"])

    def on_view_change(self, callback: Callable[[dict], None]) -> None:
        self._view_callbacks.append(callback)

    def _on_options(self, _event) -> None:
        def notify():
            view = self.view()
            key = (round(view["zoom"], 2), tuple(round(v, 3) for v in view["bbox"]))
            if key == self._last_view:
                return
            self._last_view = key
            self.picker.extent = self._mercator_extent()
            for cb in self._view_callbacks:
                try:
                    cb(view)
                except Exception as e:  # never break the map sync
                    print(f"view callback error: {e}")

        _defer(notify)

    # ------------------------------------------------------------------
    # layers added from the map toolbar (markers)
    # ------------------------------------------------------------------
    def on_marker(self, callback: Callable[[float, float], None]) -> None:
        """Call ``callback(lon, lat)`` when a marker is dropped with the map's 📍 tool."""
        self._layer_callbacks.append(callback)

    def _on_layers(self, _event) -> None:
        if not self._layer_callbacks:
            return

        def check():
            known = set(self._layers.values())
            for lid, layer in list(self.doc._layers.items()):
                if lid in known:
                    continue
                src_id = (layer.get("parameters") or {}).get("source")
                src = self.doc._sources.get(src_id) if src_id else None
                if not src or src.get("type") != "MarkerSource":
                    continue
                coords = ((src.get("parameters") or {}).get("feature") or {}).get("coords")
                # the marker was only a pointer: remove it, the app draws its own
                try:
                    self.doc.remove_layer(lid)
                except Exception:
                    pass
                if coords:
                    for cb in self._layer_callbacks:
                        cb(float(coords[0]), float(coords[1]))

        _defer(check)

    # ------------------------------------------------------------------
    # generic layer helpers
    # ------------------------------------------------------------------
    def has(self, key: str) -> bool:
        return key in self._layers

    def _register(self, key: str, layer) -> None:
        self._layers[key] = layer._id
        self._sources[key] = layer._get_parameter("source")

    def add_raster(self, key, url, name, opacity=1.0, attribution=""):
        layer = self.doc.add_raster_layer(url, name=name, opacity=opacity, attribution=attribution)
        self._register(key, layer)

    def add_image(self, key, url, bbox, name, opacity=1.0):
        x0, y0, x1, y1 = bbox
        layer = self.doc.add_image_layer(
            url, coordinates=[[x0, y1], [x1, y1], [x1, y0], [x0, y0]], name=name, opacity=opacity
        )
        self._register(key, layer)
        self.update_source(key, interpolate=False)

    def set_image(self, key, url, bbox) -> None:
        x0, y0, x1, y1 = bbox
        self.update_source(key, path=url, coordinates=[[x0, y1], [x1, y1], [x1, y0], [x0, y0]])

    def add_geojson(self, key, data, name, symbology, opacity=1.0):
        layer = self.doc.add_geojson_layer(data=data, name=name, opacity=opacity, symbology=symbology)
        self._register(key, layer)

    def set_geojson(self, key, data) -> None:
        self.update_source(key, data=data)

    def update_source(self, key: str, **params) -> None:
        """Change several source parameters in one document update."""
        sid = self._sources.get(key)
        if sid is None or sid not in self.doc._sources:
            return
        src = dict(self.doc._sources[sid])
        current = dict(src.get("parameters") or {})
        if all(current.get(k) == v for k, v in params.items()):
            return
        current.update(params)
        src["parameters"] = current
        self.doc._sources[sid] = src

    def source_param(self, key: str, name: str):
        sid = self._sources.get(key)
        if sid is None or sid not in self.doc._sources:
            return None
        return (self.doc._sources[sid].get("parameters") or {}).get(name)

    def _update_layer(self, key: str, **fields) -> None:
        lid = self._layers.get(key)
        if lid is None or lid not in self.doc._layers:
            return
        layer = dict(self.doc._layers[lid])
        params = dict(layer.get("parameters") or {})
        changed = False
        for k, v in fields.items():
            if k == "visible":
                if layer.get("visible") != v:
                    layer["visible"] = v
                    changed = True
            elif params.get(k) != v:
                params[k] = v
                changed = True
        if changed:
            layer["parameters"] = params
            self.doc._layers[lid] = layer

    def set_visible(self, key: str, visible: bool) -> None:
        self._update_layer(key, visible=visible)

    def set_opacity(self, key: str, opacity: float) -> None:
        self._update_layer(key, opacity=float(opacity))

    def remove(self, key: str) -> None:
        lid = self._layers.pop(key, None)
        self._sources.pop(key, None)
        if lid and lid in self.doc._layers:
            self.doc.remove_layer(lid)

    def set_order(self, keys_top_to_bottom: list[str]) -> None:
        """Reorder the app layers: the first key is drawn on top."""
        tree = list(self.doc._layerTree)
        app_ids = [self._layers[k] for k in reversed(keys_top_to_bottom) if k in self._layers]
        app_set = set(app_ids)
        others = [x for x in tree if not (isinstance(x, str) and x in app_set)]
        # the base map stays at the bottom, other (non app) layers on top
        base = [x for x in others if x == self._layers.get("basemap")]
        rest = [x for x in others if x != self._layers.get("basemap")]
        new = base + app_ids + rest
        if new != tree:
            with self.doc.ydoc.transaction():
                self.doc._layerTree.clear()
                self.doc._layerTree.extend(new)


# ----------------------------------------------------------------------
# symbologies
# ----------------------------------------------------------------------
def point_symbology(radius: float | None = None, stroke: str | None = "#000000"):
    sym = [vega_expr("datum.color").encoding("fill")]
    if radius is None:
        sym.append(field("radius").identity().encoding("radius"))
    else:
        sym.append(constant(radius).encoding("radius"))
    if stroke == "property":
        sym.append(vega_expr("datum.stroke").encoding("stroke"))
    elif stroke:
        sym.append(constant(stroke).encoding("stroke"))
    return sym


def outline_symbology(color: str = "#000000", width: float = 2):
    return [
        constant([0, 0, 0, 0]).encoding("fill"),
        constant(color).encoding("stroke"),
        constant(width).encoding("stroke-width"),
    ]


def region_symbology():
    return [
        vega_expr("datum.fill").encoding("fill"),
        vega_expr("datum.color").encoding("stroke"),
        constant(3).encoding("stroke-width"),
        constant(7).encoding("radius"),
    ]
