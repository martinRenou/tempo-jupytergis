"""A minimal Plotly.js chart as an anywidget.

Plotly.js is loaded from a CDN in the browser; the Python side only sends the
traces and the layout, so no plotting library needs to be installed in the
WebAssembly kernel.
"""

from __future__ import annotations

import anywidget
import traitlets

_ESM = r"""
const PLOTLY_URL = "https://esm.sh/plotly.js-dist-min@3.0.1";
let plotlyPromise = null;
function loadPlotly() {
  if (!plotlyPromise) plotlyPromise = import(PLOTLY_URL).then(m => m.default ?? m);
  return plotlyPromise;
}

function render({ model, el }) {
  const div = document.createElement("div");
  div.style.width = "100%";
  div.style.minHeight = (model.get("height") || 380) + "px";
  el.appendChild(div);
  let Plotly = null;
  let disposed = false;

  const draw = () => {
    if (!Plotly || disposed) return;
    const layout = Object.assign(
      { autosize: true, height: model.get("height") || 380, margin: { l: 70, r: 20, t: 40, b: 50 } },
      model.get("layout") || {}
    );
    const data = model.get("data") || [];
    Plotly.react(div, data, layout, { responsive: true, displaylogo: false, ...(model.get("config") || {}) });
  };

  loadPlotly().then(P => { Plotly = P; draw(); }).catch(err => {
    div.innerHTML = `<div style="padding:1em;color:#b00">Could not load Plotly.js: ${err}</div>`;
  });

  model.on("change:data", draw);
  model.on("change:layout", draw);
  model.on("change:height", draw);

  const ro = new ResizeObserver(() => { if (Plotly && div.data) Plotly.Plots.resize(div); });
  ro.observe(el);
  return () => { disposed = true; ro.disconnect(); if (Plotly) Plotly.purge(div); };
}
export default { render };
"""


class PlotlyChart(anywidget.AnyWidget):
    _esm = _ESM
    data = traitlets.List([]).tag(sync=True)
    layout = traitlets.Dict({}).tag(sync=True)
    config = traitlets.Dict({}).tag(sync=True)
    height = traitlets.Int(380).tag(sync=True)
