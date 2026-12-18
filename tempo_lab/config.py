"""Static configuration: datasets, services, colormaps, legends and texts.

Most values (service URLs, stretches, colormaps, legends and layer
descriptions) mirror the ones used by the original TEMPO Lab web application
(https://github.com/cosmicds/tempo-lab, MIT licensed).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"


def _load(name: str):
    with open(DATA_DIR / name, encoding="utf-8") as f:
        return json.load(f)


COLORMAPS: dict = _load("colormaps.json")
LAYER_TEXT: dict = _load("layer_info.json")

# --------------------------------------------------------------------------
# TEMPO image services (NASA Earthdata GIS).  V03 covers Aug 2023 - Sep 2025,
# V04 Sep 2025 - present (and has been back-filled for most products).
# --------------------------------------------------------------------------
EARTHDATA = "https://gis.earthdata.nasa.gov/portal/rest/services"

#: TEMPO field of regard bounding box (lon/lat), as advertised by the services
FOR_BBOX = (-168.0, 14.0, -13.0, 73.0)
#: native resolution of the L3 products (degrees)
NATIVE_RES = 0.02


@dataclass
class Molecule:
    key: str
    title: str  # card title (unicode)
    short: str  # NO₂ ...
    html: str  # NO<sub>2</sub>
    full_name: str
    variable: str
    urls: list[str]  # chronological order
    stretch: tuple[float, float]
    colormap: str
    reverse: bool
    rgb_colormap: str
    rgb_stretch: tuple[float, float]
    scale: float  # colorbar scale (1e14 for column densities)
    unit: str  # plain text unit
    unit_html: str  # html unit used on colorbars
    info_key: str
    beta: bool = False
    extras: dict = field(default_factory=dict)

    @property
    def axis_title(self) -> str:
        return f"{self.short} ({self.unit})"


MOLECULES: dict[str, Molecule] = {
    "no2": Molecule(
        key="no2",
        title="TEMPO NO₂",
        short="NO₂",
        html="NO<sub>2</sub>",
        full_name="Nitrogen Dioxide",
        variable="NO2_Troposphere",
        urls=[
            f"{EARTHDATA}/C2930763263-LARC_CLOUD/TEMPO_NO2_L3_V03_HOURLY_TROPOSPHERIC_VERTICAL_COLUMN/ImageServer",
            f"{EARTHDATA}/C3685896708-LARC_CLOUD/TEMPO_NO2_L3_V04_HOURLY_TROPOSPHERIC_VERTICAL_COLUMN/ImageServer",
        ],
        stretch=(0, 1.5e16),
        colormap="magma",
        reverse=True,
        rgb_colormap="redfromwhite",
        rgb_stretch=(0, 7.5e15),
        scale=1e14,
        unit="molecules/cm²",
        unit_html="10<sup>14</sup> molecules/cm<sup>2</sup>",
        info_key="tempo-no2",
    ),
    "hcho": Molecule(
        key="hcho",
        title="TEMPO HCHO",
        short="HCHO",
        html="HCHO",
        full_name="Formaldehyde",
        variable="HCHO",
        urls=[
            f"{EARTHDATA}/C2930761273-LARC_CLOUD/TEMPO_HCHO_L3_V03_HOURLY_VERTICAL_COLUMN/ImageServer",
            f"{EARTHDATA}/C3685897141-LARC_CLOUD/TEMPO_HCHO_L3_V04_HOURLY_VERTICAL_COLUMN/ImageServer",
        ],
        stretch=(1e15, 3e16),
        colormap="viridis",
        reverse=True,
        rgb_colormap="bluefromwhite",
        rgb_stretch=(1e15, 1.5e16),
        scale=1e14,
        unit="molecules/cm²",
        unit_html="10<sup>14</sup> molecules/cm<sup>2</sup>",
        info_key="tempo-hcho",
    ),
    "o3": Molecule(
        key="o3",
        title="TEMPO Ozone, Total Column",
        short="O₃",
        html="O<sub>3</sub>",
        full_name="Ozone",
        variable="Ozone_Column_Amount",
        urls=[
            f"{EARTHDATA}/C2930764281-LARC_CLOUD/TEMPO_O3TOT_L3_V03_HOURLY_OZONE_COLUMN_AMOUNT/ImageServer",
            f"{EARTHDATA}/C3685896625-LARC_CLOUD/TEMPO_O3TOT_L3_V04_HOURLY_OZONE_COLUMN_AMOUNT/ImageServer",
        ],
        stretch=(250, 430),
        colormap="cividis",
        reverse=False,
        rgb_colormap="greenfromwhite",
        rgb_stretch=(250, 430),
        scale=1,
        unit="Dobson Units",
        unit_html="Dobson Units",
        info_key="tempo-o3",
    ),
    "o3trop": Molecule(
        key="o3trop",
        title="TEMPO Ozone, 0–2 km (BETA)",
        short="O₃ (0–2 km)",
        html="O<sub>3</sub> (0–2 km)",
        full_name="Tropospheric Ozone",
        variable="0-2_km_Column_Ozone",
        urls=[
            f"{EARTHDATA}/C3685896402-LARC_CLOUD/TEMPO_O3PROF_L3_V04_HOURLY_0_2_KM_COLUMN_OZONE/ImageServer",
        ],
        stretch=(0, 15),
        colormap="cividis",
        reverse=False,
        rgb_colormap="greenfromwhite",
        rgb_stretch=(0, 15),
        scale=1,
        unit="Dobson Units",
        unit_html="Dobson Units",
        info_key="tempo-o3trop",
        beta=True,
    ),
}

# --------------------------------------------------------------------------
# Other layers
# --------------------------------------------------------------------------
ESRI_TILES = "https://server.arcgisonline.com/ArcGIS/rest/services"
BASEMAP_URL = f"{ESRI_TILES}/Canvas/World_Light_Gray_Base/MapServer/tile/{{z}}/{{y}}/{{x}}"
LABELS_URL = f"{ESRI_TILES}/Canvas/World_Light_Gray_Reference/MapServer/tile/{{z}}/{{y}}/{{x}}"
ROADS_URL = f"{ESRI_TILES}/Reference/World_Transportation/MapServer/tile/{{z}}/{{y}}/{{x}}"
ESRI_ATTRIBUTION = "Esri, HERE, Garmin, © OpenStreetMap contributors, and the GIS user community"

POPULATION_URL = (
    f"{EARTHDATA}/gpw-v4/gpw_v4_population_density_adjusted_to_2015_unwpp_country_totals_rev11/ImageServer"
)
POPULATION_TIME = 1593576000000  # 2020
LANDUSE_URL = "https://ic.imagery1.arcgis.com/arcgis/rest/services/Sentinel2_10m_LandCover/ImageServer"
LANDUSE_TIME = 1735689599000  # 2024 land cover
LANDUSE_RULE = {"rasterFunction": "Cartographic Renderer for Visualization and Analysis"}

AIRNOW_KML = (
    "https://s3-us-west-1.amazonaws.com/files.airnowtech.org/airnow/"
    "{year}/{year}{month}{day}/KMLPointMaps_PM2.5-24hr.kml"
)
HMS_TEXT = (
    "https://satepsanone.nesdis.noaa.gov/pub/FIRE/web/HMS/Fire_Points/Text/"
    "{year}/{month}/hms_fire{year}{month}{day}.txt"
)

AQI_CATEGORIES = [
    # (styleUrl key, label, color, range)
    ("good", "Good", "#00E400", "0–50"),
    ("moderate", "Moderate", "#FFFF00", "51–100"),
    ("unhealthysg", "Unhealthy for Sensitive Groups", "#FF7E00", "101–150"),
    ("unhealthy", "Unhealthy", "#FF0000", "151–200"),
    ("veryunhealthy", "Very Unhealthy", "#8F3F97", "201–300"),
    ("hazardous", "Hazardous", "#7E0023", "301+"),
]
AQI_UNDEFINED_COLOR = "#D9D9D9"

LANDUSE_LEGEND = [
    ("Built Area", "#ed242b"),
    ("Water", "#1b5bab"),
    ("Trees", "#358221"),
    ("Crops", "#fcdb5c"),
    ("Rangeland", "#efcfa8"),
    ("Flooded Vegetation", "#87d19e"),
    ("Bare Ground", "#ede9e4"),
    ("Snow/Ice", "#f2faff"),
    ("No Data", "#c8c8c8"),
]

POWER_PLANT_COLORS = {
    "batteries": "#00FF00",
    "biomass": "#654321",
    "coal": "#36454F",
    "geothermal": "#FF0000",
    "hydroelectric": "#00008B",
    "natural gas": "#C4A484",
    "nuclear": "#5D3FD3",
    "other": "#FAF9F6",
    "petroleum": "#D3D3D3",
    "pumped storage": "#00FFFF",
    "solar": "#FFFF00",
    "wind": "#ADD8E6",
}

POP_DENSITY_LABELS = ["<1", "1 – 5", "5 – 25", "25 – 250", "250 – 1k", "1k – 5k", "5k – 50k"]

TIMEZONES = [
    # (tz database name, standard label, daylight label)
    ("US/Eastern", "Eastern Standard", "Eastern Daylight"),
    ("US/Central", "Central Standard", "Central Daylight"),
    ("US/Mountain", "Mountain Standard", "Mountain Daylight"),
    ("US/Arizona", "Mountain Standard (AZ)", "Mountain Standard (AZ)"),
    ("US/Pacific", "Pacific Standard", "Pacific Daylight"),
    ("US/Alaska", "Alaska Standard", "Alaska Daylight"),
    ("UTC", "UTC", "UTC"),
]


# --------------------------------------------------------------------------
# Colormap helpers
# --------------------------------------------------------------------------
def colormap_stops(name: str, reverse: bool = False) -> list[list[int]]:
    stops = COLORMAPS[name]["stops"]
    return stops[::-1] if reverse else stops


def css_gradient(name: str, reverse: bool = False) -> str:
    stops = colormap_stops(name, reverse)
    n = len(stops) - 1
    parts = [f"rgb({r},{g},{b}) {100 * i / n:.1f}%" for i, (r, g, b) in enumerate(stops)]
    return "linear-gradient(to right, " + ", ".join(parts) + ")"


def sample_colormap(name: str, n: int, reverse: bool = False) -> list[list[int]]:
    stops = colormap_stops(name, reverse)
    k = len(stops) - 1
    return [stops[round(i * k / (n - 1))] for i in range(n)]


def _esri_colormap_rule(name: str) -> dict:
    cm = COLORMAPS.get(name, {})
    if "esri" in cm:  # custom ramps (cividis override, single-color ramps)
        args = {"colorramp": cm["esri"]}
    else:  # named ESRI ramps
        args = {"ColormapName": name.capitalize()}
    return {"rasterFunction": "Colormap", "variableName": "Raster", "rasterFunctionArguments": args}


def tempo_rendering_rule(stretch: tuple[float, float], colormap: str, reverse: bool) -> dict:
    """Server side stretch + colormap, as done by the original app."""
    lo, hi = min(stretch), max(stretch)
    stretch_rule = {
        "rasterFunction": "Stretch",
        "outputPixelType": "U8",
        "variableName": "Raster",
        "rasterFunctionArguments": {
            "StretchType": 5,
            "Statistics": [[lo, hi, 0, 0]],
            "DRA": False,
            "UseGamma": False,
            "Gamma": [1],
            "ComputeGamma": True,
            "Min": 255 if reverse else 0,
            "Max": 0 if reverse else 255,
        },
    }
    rule = _esri_colormap_rule(colormap)
    rule["rasterFunctionArguments"]["Raster"] = stretch_rule
    return rule


def population_rendering_rule() -> dict:
    colors = sample_colormap("haline", 7, reverse=True)
    return {
        "rasterFunction": "Colormap",
        "rasterFunctionArguments": {
            "Colormap": [[i + 1, *c] for i, c in enumerate(colors)],
            "Raster": {
                "rasterFunction": "Remap",
                "variableName": "Raster",
                "rasterFunctionArguments": {
                    "InputRanges": [
                        0.0001, 0.9901, 0.9901, 5.0001, 5.0001, 25.0001, 25.0001, 250.0001,
                        250.0001, 1000.0001, 1000.0001, 5000.0001, 5000.0001, 50000.0001,
                    ],
                    "OutputValues": [1, 2, 3, 4, 5, 6, 7],
                    "NoDataRanges": [0, 0],
                    "replacementValue": 0,
                    "AllowUnmatched": False,
                },
            },
        },
    }


def population_colors() -> list[str]:
    return ["#%02x%02x%02x" % tuple(c) for c in sample_colormap("haline", 7, reverse=True)]
