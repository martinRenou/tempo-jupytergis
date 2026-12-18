"""Access to the remote data services used by TEMPO Lab.

* TEMPO hourly L3 products from NASA Earthdata GIS (ArcGIS ImageServer):
  timesteps (``/slices``), rendered images (``/exportImage``) and pixel values
  (``/getSamples``).
* EPA AirNow daily PM2.5 AQI (KML) and NOAA HMS fire detections (text).
* Place search through the Photon geocoder (OpenStreetMap data).
"""

from __future__ import annotations

import bisect
import csv
import datetime as dt
import io
import json
import math
import re
from dataclasses import dataclass

from . import config
from .config import MOLECULES, Molecule
from .net import WWT_PROXY, build_url, get_json, get_text


def _compact(obj) -> str:
    return json.dumps(obj, separators=(",", ":"))


# ---------------------------------------------------------------------------
# TEMPO
# ---------------------------------------------------------------------------
class TempoService:
    """Timesteps, images and samples for one TEMPO product (e.g. NO₂)."""

    def __init__(self, molecule: Molecule):
        self.molecule = molecule
        self._steps: dict[str, list[int]] = {}

    # ---- timesteps ------------------------------------------------------
    def _load_steps(self, url: str) -> list[int]:
        if url not in self._steps:
            data = get_json(
                f"{url}/slices",
                {
                    "multidimensionalDefinition": _compact(
                        {"variableName": self.molecule.variable, "dimensionName": "StdTime"}
                    ),
                    "f": "json",
                },
            )
            steps = []
            for s in data.get("slices", []):
                v = s["multidimensionalDefinition"][0]["values"][0]
                steps.append(int(v[0] if isinstance(v, list) else v))
            self._steps[url] = sorted(set(steps))
        return self._steps[url]

    @property
    def latest_url(self) -> str:
        return self.molecule.urls[-1]

    def timesteps(self) -> list[int]:
        """All timesteps (ms since epoch, UTC) of the most recent version."""
        return self._load_steps(self.latest_url)

    def _url_and_steps_for(self, t_ms: int) -> tuple[str, list[int]]:
        latest = self.timesteps()
        if latest and t_ms >= latest[0] - 86_400_000:
            return self.latest_url, latest
        for url in reversed(self.molecule.urls[:-1]):
            steps = self._load_steps(url)
            if steps and t_ms >= steps[0] - 86_400_000:
                return url, steps
        return self.latest_url, latest

    def url_for(self, t_ms: int) -> str:
        return self._url_and_steps_for(t_ms)[0]

    def timesteps_between(self, start_ms: int, end_ms: int) -> list[int]:
        out: set[int] = set()
        latest = self.timesteps()
        # older versions are only needed when the range starts before the latest one
        urls = [self.latest_url] if latest and start_ms >= latest[0] else self.molecule.urls
        for url in urls:
            steps = self._load_steps(url)
            i = bisect.bisect_left(steps, start_ms)
            j = bisect.bisect_right(steps, end_ms)
            out.update(steps[i:j])
        return sorted(out)

    def nearest(self, t_ms: int) -> int | None:
        steps = self.timesteps()
        if not steps:
            return None
        i = bisect.bisect_left(steps, t_ms)
        cands = [steps[k] for k in (i - 1, i) if 0 <= k < len(steps)]
        return min(cands, key=lambda s: abs(s - t_ms))

    def latest(self) -> int | None:
        steps = self.timesteps()
        return steps[-1] if steps else None

    # ---- images ---------------------------------------------------------
    def image_url(
        self,
        t_ms: int,
        bbox: tuple[float, float, float, float],
        size: tuple[int, int],
        rgb: bool = False,
        stretch: tuple[float, float] | None = None,
    ) -> str:
        m = self.molecule
        if rgb:
            rule = config.tempo_rendering_rule(stretch or m.rgb_stretch, m.rgb_colormap, False)
        else:
            rule = config.tempo_rendering_rule(stretch or m.stretch, m.colormap, m.reverse)
        return build_url(
            f"{self.url_for(t_ms)}/exportImage",
            {
                "bbox": ",".join(f"{v:.4f}" for v in bbox),
                "bboxSR": 4326,
                "imageSR": 4326,
                "size": f"{size[0]},{size[1]}",
                "format": "png",
                "transparent": "true",
                # exact slice time, open ended: the server picks that slice
                "time": f"{t_ms},{2 * t_ms}",
                "renderingRule": _compact(rule),
                "interpolation": "RSP_NearestNeighbor",
                "f": "image",
            },
        )

    # ---- samples --------------------------------------------------------
    def samples(
        self,
        geometry: dict,
        start_ms: int,
        end_ms: int,
        *,
        keep=None,
        sample_count: int = 30,
        progress=None,
        max_records: int = 1000,
    ) -> list[dict]:
        """Return raw samples ``[{time, value, x, y, location}]``.

        ``geometry`` is ``{"x":..,"y":..}`` (point) or ``{"xmin":..}`` (rectangle).
        ``keep`` optionally filters timesteps (callable on ms timestamps); the
        requests are packed so that they only cover the kept timesteps and never
        exceed the service record limit.
        """
        is_rect = "xmin" in geometry
        if is_rect:
            g = geometry
            esri_geom = {
                "rings": [[
                    [g["xmin"], g["ymin"]], [g["xmin"], g["ymax"]], [g["xmax"], g["ymax"]],
                    [g["xmax"], g["ymin"]], [g["xmin"], g["ymin"]],
                ]],
                "spatialReference": {"wkid": 4326},
            }
            geom_type = "esriGeometryPolygon"
            per_step = max(1, sample_count)
        else:
            esri_geom = {"x": geometry["x"], "y": geometry["y"], "spatialReference": {"wkid": 4326}}
            geom_type = "esriGeometryPoint"
            per_step = 1

        steps = self.timesteps_between(start_ms, end_ms)
        if not steps:
            return []
        wanted = [k for k, s in enumerate(steps) if keep is None or keep(s)]
        budget = max(1, max_records // per_step)

        # pack wanted steps into chunks [first, last] with at most `budget`
        # steps (wanted or not) in between
        chunks = []
        i = 0
        while i < len(wanted):
            first = wanted[i]
            j = i
            while j + 1 < len(wanted) and wanted[j + 1] - first + 1 <= budget:
                j += 1
            chunks.append((steps[first], steps[wanted[j]]))
            i = j + 1

        out: list[dict] = []
        for n, (t0, t1) in enumerate(chunks):
            if progress:
                progress(n, len(chunks))
            params = {
                "geometry": _compact(esri_geom),
                "geometryType": geom_type,
                "time": f"{t0},{t1}",
                "returnFirstValueOnly": "false",
                "interpolation": "RSP_NearestNeighbor",
                "f": "json",
            }
            if is_rect:
                params["sampleCount"] = sample_count
            data = get_json(f"{self.url_for(t0)}/getSamples", params)
            for s in data.get("samples", []):
                attrs = s.get("attributes") or {}
                t = attrs.get("StdTime")
                if t is None:
                    continue
                t = int(t)
                if keep is not None and not keep(t):
                    continue
                try:
                    value = float(s.get("value"))
                except (TypeError, ValueError):
                    value = math.nan
                loc = s.get("location", {})
                out.append({
                    "time": t,
                    "value": value,
                    "x": loc.get("x"),
                    "y": loc.get("y"),
                    "location": s.get("locationId", 0),
                })
        if progress:
            progress(len(chunks), len(chunks))
        return out


_SERVICES: dict[str, TempoService] = {}


def tempo_service(key: str) -> TempoService:
    if key not in _SERVICES:
        _SERVICES[key] = TempoService(MOLECULES[key])
    return _SERVICES[key]


# ---------------------------------------------------------------------------
# Other image services
# ---------------------------------------------------------------------------
def image_service_url(url, bbox, size, rendering_rule, time_ms=None) -> str:
    return build_url(
        f"{url}/exportImage",
        {
            "bbox": ",".join(f"{v:.4f}" for v in bbox),
            "bboxSR": 4326,
            "imageSR": 4326,
            "size": f"{size[0]},{size[1]}",
            "format": "png",
            "transparent": "true",
            "time": time_ms,
            "renderingRule": _compact(rendering_rule),
            "f": "image",
        },
    )


# ---------------------------------------------------------------------------
# EPA AirNow AQI
# ---------------------------------------------------------------------------
_PLACEMARK = re.compile(r"<Placemark>(.*?)</Placemark>", re.S)
_AQI_STYLES = {k: (label, color) for k, label, color, _ in config.AQI_CATEGORIES}


def _aqi_category(style: str) -> tuple[str, str]:
    key = style.strip().lstrip("#").lower()
    for prefix in ("normalstate", "highlightstate"):
        if key.startswith(prefix):
            key = key[len(prefix):]
    return _AQI_STYLES.get(key, ("Undefined", config.AQI_UNDEFINED_COLOR))


def fetch_aqi(day: dt.date) -> dict:
    """Daily PM2.5 AQI observations as a GeoJSON FeatureCollection."""
    url = config.AIRNOW_KML.format(year=day.year, month=f"{day.month:02d}", day=f"{day.day:02d}")
    kml = get_text(url, retries=1)
    features = []
    for block in _PLACEMARK.findall(kml):
        coords = re.search(r"<coordinates>\s*([-\d.]+)\s*,\s*([-\d.]+)", block)
        if not coords:
            continue
        aqi = re.search(r"<aqi>\s*([-\d.]+)\s*</aqi>", block)
        style = re.search(r"<styleUrl>(.*?)</styleUrl>", block)
        site = re.search(r"Site:\s*([^<]+?)\s*</b>", block)
        label, color = _aqi_category(style.group(1) if style else "")
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [float(coords.group(1)), float(coords.group(2))]},
            "properties": {
                "site": site.group(1) if site else "",
                "aqi": float(aqi.group(1)) if aqi else None,
                "category": label,
                "color": color,
            },
        })
    return {"type": "FeatureCollection", "features": features}


# ---------------------------------------------------------------------------
# NOAA HMS fire detections
# ---------------------------------------------------------------------------
def fetch_fires(day: dt.date, bbox=config.FOR_BBOX) -> dict:
    """Daily HMS fire detections (inside ``bbox``) as GeoJSON."""
    url = config.HMS_TEXT.format(year=day.year, month=f"{day.month:02d}", day=f"{day.day:02d}")
    text = get_text(WWT_PROXY + url, retries=1)
    reader = csv.reader(io.StringIO(text))
    header = [h.strip() for h in next(reader, [])]
    idx = {h: i for i, h in enumerate(header)}
    features = []
    seen = set()
    for row in reader:
        try:
            lon = float(row[idx["Lon"]])
            lat = float(row[idx["Lat"]])
        except (ValueError, KeyError, IndexError):
            continue
        if not (bbox[0] <= lon <= bbox[2] and bbox[1] <= lat <= bbox[3]):
            continue
        key = (round(lon, 2), round(lat, 2))  # thin out duplicate detections
        if key in seen:
            continue
        seen.add(key)
        frp = row[idx["FRP"]].strip() if "FRP" in idx else ""
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [round(lon, 4), round(lat, 4)]},
            "properties": {
                "time": row[idx["Time"]].strip() if "Time" in idx else "",
                "satellite": row[idx["Satellite"]].strip() if "Satellite" in idx else "",
                "frp": float(frp) if frp not in ("", "-999.000") else None,
            },
        })
    return {"type": "FeatureCollection", "features": features}


# ---------------------------------------------------------------------------
# Geocoding
# ---------------------------------------------------------------------------
@dataclass
class Place:
    name: str
    lon: float
    lat: float
    extent: tuple[float, float, float, float] | None = None


def geocode(query: str, limit: int = 5) -> list[Place]:
    data = get_json(
        "https://photon.komoot.io/api/",
        {"q": query, "limit": limit, "bbox": "-170,10,-10,75", "lang": "en"},
    )
    places = []
    for f in data.get("features", []):
        p = f.get("properties", {})
        lon, lat = f["geometry"]["coordinates"]
        parts = [p.get("name"), p.get("city"), p.get("state"), p.get("country")]
        name = ", ".join(dict.fromkeys([x for x in parts if x]))
        ext = p.get("extent")
        extent = (ext[0], ext[3], ext[2], ext[1]) if ext and len(ext) == 4 else None
        places.append(Place(name or query, float(lon), float(lat), extent))
    return places
