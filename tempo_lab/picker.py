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
// Ask JupyterGIS to register its maps in this global (it only does so when the
// object exists): this gives access to the MapLibre map for exact coordinates.
window.jupytergisMaps = window.jupytergisMaps || {};

function render({ model, el }) {
  el.style.display = "none";
  let container = null, overlay = null, start = null, moved = false, map = null, ro = null;

  const mode = () => model.get("mode");
  const local = (e) => {
    const r = container.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top, r.width, r.height];
  };
  const lonlat = (px, py, w, h) => {
    if (map && map.unproject) {
      const ll = map.unproject([px, py]);
      return [ll.lng, ll.lat];
    }
    const [x0, y0, x1, y1] = model.get("extent");
    return toLonLat(x0 + (px / w) * (x1 - x0), y1 - (py / h) * (y1 - y0));
  };
  const send = (kind, coords) => {
    model.set("pick", { kind, coords, n: Date.now() });
    model.save_changes();
  };
  const clearOverlay = () => { if (overlay) { overlay.remove(); overlay = null; } };
  const block = (e) => { e.stopPropagation(); e.preventDefault(); };

  const onDown = (e) => {
    if (!mode() || e.button !== 0) return;
    start = local(e); moved = false;
    if (mode() === "rect") {
      block(e);
      clearOverlay();
      overlay = document.createElement("div");
      Object.assign(overlay.style, {
        position: "absolute", border: "2px dashed #ffd84d", background: "rgba(255,216,77,0.15)",
        pointerEvents: "none", zIndex: 1000, left: start[0] + "px", top: start[1] + "px", width: "0px", height: "0px",
      });
      container.appendChild(overlay);
    }
  };
  const onMove = (e) => {
    if (!start) return;
    const p = local(e);
    if (Math.abs(p[0] - start[0]) + Math.abs(p[1] - start[1]) > 4) moved = true;
    if (mode() === "rect" && overlay) {
      block(e);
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
      block(e);
      clearOverlay();
      if (!moved) return;
      const a = lonlat(s[0], s[1], p[2], p[3]), b = lonlat(p[0], p[1], p[2], p[3]);
      send("rect", [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])]);
    } else if (mode() === "point" && !moved) {
      send("point", lonlat(p[0], p[1], p[2], p[3]));
    }
  };
  // MapLibre pans on mouse events: swallow them too while drawing a rectangle
  const swallow = (e) => { if (mode() === "rect") block(e); };
  // the drag continues outside of the map
  const onWindowMove = (e) => { if (start && mode() === "rect") onMove(e); };
  const onWindowUp = (e) => { if (start && mode() === "rect") onUp(e); };

  const listeners = [
    ["pointerdown", onDown], ["pointermove", onMove], ["pointerup", onUp],
    ["mousedown", swallow], ["mousemove", swallow], ["mouseup", swallow], ["dblclick", swallow],
  ];
  const sendSize = () => {
    if (!container) return;
    const w = Math.round(container.clientWidth), h = Math.round(container.clientHeight);
    const [ow, oh] = model.get("size") || [0, 0];
    if (w && h && (w !== ow || h !== oh)) { model.set("size", [w, h]); model.save_changes(); }
  };
  const findMap = () => {
    if (!container) return null;
    const key = container.getAttribute("data-jgis-map") ||
      container.closest("[data-jgis-map]")?.getAttribute("data-jgis-map");
    const m = key ? window.jupytergisMaps[key] : null;
    if (m && m !== map && m.dragRotate) {
      // keep the map north-up and flat, as in the original app
      m.dragRotate.disable();
      m.touchZoomRotate?.disableRotation?.();
      m.keyboard?.disableRotation?.();
      if (m.setMaxPitch) m.setMaxPitch(0);
    }
    return m;
  };

  const attach = () => {
    const found = document.querySelector(model.get("selector"));
    if (found !== container) {
      if (container) {
        for (const [t, f] of listeners) container.removeEventListener(t, f, true);
        ro?.disconnect();
      }
      container = found;
      map = null;
      if (container) {
        for (const [t, f] of listeners) container.addEventListener(t, f, true);
        ro = new ResizeObserver(sendSize);
        ro.observe(container);
        sendSize();
        updateCursor();
      }
    }
    if (container && !map) map = findMap();
  };
  const updateCursor = () => {
    if (container) {
      const canvas = container.querySelector("canvas");
      for (const node of [container, canvas]) if (node) node.style.cursor = mode() ? "crosshair" : "";
    }
    if (!mode()) clearOverlay();
  };

  window.addEventListener("pointermove", onWindowMove, true);
  window.addEventListener("pointerup", onWindowUp, true);
  model.on("change:mode", updateCursor);
  attach();
  const timer = setInterval(attach, 1000);  // the map may be (re)rendered later
  return () => {
    clearInterval(timer); clearOverlay(); ro?.disconnect();
    window.removeEventListener("pointermove", onWindowMove, true);
    window.removeEventListener("pointerup", onWindowUp, true);
  };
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
    #: size of the map in CSS pixels [width, height], reported by the browser
    size = traitlets.List([]).tag(sync=True)
    #: last pick: {"kind": "point"|"rect", "coords": [...], "n": timestamp}
    pick = traitlets.Dict({}).tag(sync=True)
