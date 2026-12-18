"""Pick points or draw rectangles on the JupyterGIS map.

JupyterGIS synchronizes the map view (center, zoom and extent) to Python, but
not mouse clicks.  This invisible anywidget listens to pointer events on the
map element and converts pixel positions to longitude / latitude using the
current map extent, which Python keeps up to date in the ``extent`` trait.
"""

from __future__ import annotations

import anywidget
import traitlets

_ESM = r"""
const R = 6378137;
const toLonLat = (mx, my) => [
  (mx / R) * 180 / Math.PI,
  (2 * Math.atan(Math.exp(my / R)) - Math.PI / 2) * 180 / Math.PI,
];

function render({ model, el }) {
  el.style.display = "none";
  let viewport = null, overlay = null, start = null, moved = false;

  const mode = () => model.get("mode");
  const local = (e) => {
    const r = viewport.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top, r.width, r.height];
  };
  const lonlat = (px, py, w, h) => {
    const [x0, y0, x1, y1] = model.get("extent");
    return toLonLat(x0 + (px / w) * (x1 - x0), y1 - (py / h) * (y1 - y0));
  };
  const send = (kind, coords) => {
    model.set("pick", { kind, coords, n: Date.now() });
    model.save_changes();
  };
  const clearOverlay = () => { if (overlay) { overlay.remove(); overlay = null; } };

  const onDown = (e) => {
    if (!mode() || e.button !== 0) return;
    start = local(e); moved = false;
    if (mode() === "rect") {
      e.stopPropagation(); e.preventDefault();
      viewport.setPointerCapture?.(e.pointerId);
      clearOverlay();
      overlay = document.createElement("div");
      Object.assign(overlay.style, {
        position: "absolute", border: "2px dashed #ffd84d", background: "rgba(255,216,77,0.15)",
        pointerEvents: "none", zIndex: 1000, left: start[0] + "px", top: start[1] + "px", width: "0px", height: "0px",
      });
      viewport.appendChild(overlay);
    }
  };
  const onMove = (e) => {
    if (!start) return;
    const p = local(e);
    if (Math.abs(p[0] - start[0]) + Math.abs(p[1] - start[1]) > 4) moved = true;
    if (mode() === "rect" && overlay) {
      e.stopPropagation(); e.preventDefault();
      Object.assign(overlay.style, {
        left: Math.min(p[0], start[0]) + "px", top: Math.min(p[1], start[1]) + "px",
        width: Math.abs(p[0] - start[0]) + "px", height: Math.abs(p[1] - start[1]) + "px",
      });
    }
  };
  const onUp = (e) => {
    if (!start) return;
    const p = local(e);
    const s = start; start = null;
    if (mode() === "rect") {
      e.stopPropagation(); e.preventDefault();
      clearOverlay();
      if (!moved) return;
      const a = lonlat(s[0], s[1], p[2], p[3]), b = lonlat(p[0], p[1], p[2], p[3]);
      send("rect", [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])]);
    } else if (mode() === "point" && !moved) {
      send("point", lonlat(p[0], p[1], p[2], p[3]));
    }
  };

  const attach = () => {
    const found = document.querySelector(model.get("selector"));
    if (found === viewport) return;
    if (viewport) {
      viewport.removeEventListener("pointerdown", onDown, true);
      viewport.removeEventListener("pointermove", onMove, true);
      viewport.removeEventListener("pointerup", onUp, true);
    }
    viewport = found;
    if (!viewport) return;
    viewport.addEventListener("pointerdown", onDown, true);
    viewport.addEventListener("pointermove", onMove, true);
    viewport.addEventListener("pointerup", onUp, true);
    updateCursor();
  };
  const updateCursor = () => {
    if (viewport) viewport.style.cursor = mode() ? "crosshair" : "";
    if (!mode()) clearOverlay();
  };

  model.on("change:mode", updateCursor);
  attach();
  const timer = setInterval(attach, 1000);  // the map may be (re)rendered later
  return () => { clearInterval(timer); clearOverlay(); };
}
export default { render };
"""


class MapPicker(anywidget.AnyWidget):
    _esm = _ESM
    selector = traitlets.Unicode("").tag(sync=True)
    #: "" (inactive), "point" or "rect"
    mode = traitlets.Unicode("").tag(sync=True)
    #: current map extent in EPSG:3857 [xmin, ymin, xmax, ymax]
    extent = traitlets.List([]).tag(sync=True)
    #: last pick: {"kind": "point"|"rect", "coords": [...], "n": timestamp}
    pick = traitlets.Dict({}).tag(sync=True)
