# TEMPO Lab — notebook edition

**[▶ Open in Notebook.link](https://notebook.link/github/martinRenou/tempo-jupytergis/?path=tempo_lab.ipynb)**

An interactive notebook to explore hourly air-quality observations from NASA's
**TEMPO** satellite instrument, built with [ipywidgets](https://ipywidgets.readthedocs.io),
[anywidget](https://anywidget.dev) and [JupyterGIS](https://github.com/geojupyter/jupytergis).
It is a re-implementation of the [TEMPO Lab](https://projects.cosmicds.cfa.harvard.edu/tempo-lab/)
web application by the Cosmic Data Stories team, designed to run entirely in the browser
with [Notebook.link](https://notebook.link) (JupyterLite + xeus-python) and to be shown as an
app with [Specta](https://github.com/notebook-link/specta).

## Features

* Map of TEMPO NO₂, HCHO, total ozone and 0–2 km ozone (BETA), with hourly timesteps,
  a time slider, playback with adjustable speed, date picker, timezone selector and
  previous / next / latest-day navigation.
* Extra layers: AirNow air quality index, population density, land use, power plants,
  fire detections, TEMPO field of regard; place labels and roads; per-layer opacity,
  drawing order, colorbars / legends and information; single-color TEMPO palettes.
* Place search (city or zip code).
* Regions (rectangles drawn on the map, or points), time ranges (date shown on the map,
  one day, several days, days of the week, specific times of day) and datasets
  (TEMPO samples within a region over a time range), downloadable as CSV.
* Time series plots, and stacking / averaging by hour of day, day of week or month
  with optional time binning, mean / median / min / max and error bars.

## Usage

Open in Notebook.link:

```
https://notebook.link/github/martinRenou/tempo-jupytergis/?path=tempo_lab.ipynb
```

To show it as an app, choose the *presentation* interface style when creating the
link. Specta then renders `tempo_lab.ipynb` in its article layout. The environment
used by Notebook.link is defined in [`.nblink/environment.yml`](.nblink/environment.yml).

Locally, the `tempo_lab` package also works in a regular JupyterLab with
`jupytergis`, `ipywidgets`, `anywidget`, `numpy` and `pandas` installed:

```python
from tempo_lab import TempoLab
app = TempoLab()
app
```

### Going further in Python

Open `tempo_lab.ipynb` in JupyterLab (instead of the presentation mode) to work with
the app object directly:

```python
# all the datasets created in the app, as pandas DataFrames
for name, ds in app.datasets.items():
    display(ds.df.describe())

# regions, time ranges and datasets can also be created programmatically
import datetime as dt
from tempo_lab.analysis import Dataset, TimeRange

boston = app.analysis.add_region("point", {"x": -71.06, "y": 42.36}, name="Boston")
week = app.analysis.add_timerange(
    TimeRange("Last week", dt.date(2026, 12, 9), dt.date(2026, 12, 15), "US/Eastern")
)
ds = Dataset("NO₂ in Boston", boston, week, "no2")
ds.fetch()
app.analysis.add_dataset(ds)   # also shown in the graphs of the app

app.map.doc  # the JupyterGIS document
```

## Data sources

All data is fetched live from public, CORS-enabled services:

* NASA TEMPO L3 hourly products — NASA Earthdata GIS image services (~1 day latency)
* AirNow PM2.5 AQI — U.S. EPA AirNow
* Fire detections — NOAA Hazard Mapping System (via the WorldWide Telescope web proxy)
* Population density — CIESIN GPWv4 (NASA SEDAC)
* Land use — Esri / Impact Observatory Sentinel-2 10 m land cover
* Power plants — U.S. EIA (data file from the original TEMPO Lab)
* Basemaps — Esri; place search — Photon (komoot, OpenStreetMap data)

## Credits

Original application: [TEMPO Lab](https://github.com/cosmicds/tempo-lab) by
[Cosmic Data Stories](https://cosmicds.cfa.harvard.edu) (Center for Astrophysics |
Harvard & Smithsonian), MIT license. Layer descriptions, colormaps, the TEMPO field of
regard and the power-plant data are derived from it.
