"""Small ipywidgets building blocks (layer cards, legends, list items)."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import ipywidgets as widgets

from . import config

STYLE = (Path(__file__).parent / "style.css").read_text(encoding="utf-8")


def style_widget() -> widgets.HTML:
    return widgets.HTML(f"<style>{STYLE}</style>", layout=widgets.Layout(height="0px", margin="0"))


def html(value: str = "", cls: str | None = None, **layout) -> widgets.HTML:
    w = widgets.HTML(value, layout=widgets.Layout(**layout))
    if cls:
        for c in cls.split():
            w.add_class(c)
    return w


def button(description: str, cls: str = "tl-yellow", tooltip: str = "", icon: str = "", **layout) -> widgets.Button:
    b = widgets.Button(description=description, tooltip=tooltip or description, icon=icon,
                       layout=widgets.Layout(**layout) if layout else widgets.Layout(width="auto"))
    for c in cls.split():
        b.add_class(c)
    return b


def mini_button(text: str, tooltip: str) -> widgets.Button:
    b = widgets.Button(description=text, tooltip=tooltip, layout=widgets.Layout(width="22px", height="22px", padding="0"))
    b.add_class("tl-mini-btn")
    return b


def box(children, cls: str = "", vertical: bool = True, **layout) -> widgets.Box:
    w = (widgets.VBox if vertical else widgets.HBox)(children, layout=widgets.Layout(**layout))
    for c in cls.split():
        w.add_class(c)
    return w


# ---------------------------------------------------------------------------
# legends
# ---------------------------------------------------------------------------
def colorbar_html(cmap: str, reverse: bool, vmin: float, vmax: float, unit_html: str) -> str:
    def fmt(v):
        return f"{v:g}" if abs(v) < 1e5 else f"{v:.3g}"

    return (
        '<div class="tl-colorbar"><div class="labels">'
        f"<span>{fmt(vmin)}</span><span>{unit_html}</span><span>{fmt(vmax)}</span></div>"
        f'<div class="bar" style="background:{config.css_gradient(cmap, reverse)}"></div></div>'
    )


def molecule_colorbar(mol: config.Molecule, rgb: bool = False) -> str:
    lo, hi = mol.rgb_stretch if rgb else mol.stretch
    cmap, rev = (mol.rgb_colormap, False) if rgb else (mol.colormap, mol.reverse)
    return colorbar_html(cmap, rev, lo / mol.scale, hi / mol.scale, mol.unit_html)


def aqi_legend() -> str:
    items = "".join(
        f'<span title="{label} ({rng})"><span class="sw" style="background:{color}"></span>{rng}</span>'
        for _, label, color, rng in config.AQI_CATEGORIES
    )
    return f'<div class="tl-legend">{items}</div>'


def landuse_legend() -> str:
    items = "".join(
        f'<span><span class="sq" style="background:{c}"></span>{label}</span>' for label, c in config.LANDUSE_LEGEND
    )
    return f'<div class="tl-legend">{items}</div>'


def population_legend() -> str:
    items = "".join(
        f'<span><span class="sq" style="background:{c}"></span>{label}</span>'
        for label, c in zip(config.POP_DENSITY_LABELS, config.population_colors())
    )
    return f'<div class="tl-legend">{items}<span style="color:#b8b8b8">people / km²</span></div>'


def power_plant_legend() -> str:
    items = "".join(
        f'<span><span class="sw" style="background:{c}"></span>{name}</span>'
        for name, c in config.POWER_PLANT_COLORS.items()
    )
    return f'<div class="tl-legend">{items}</div>'


def fire_legend() -> str:
    return ('<div class="tl-legend"><span><span class="sw" style="background:#ff4500"></span>'
            "satellite fire detection (NOAA HMS)</span></div>")


def info_html(key: str) -> str:
    info = config.LAYER_TEXT["info"].get(key)
    if not info:
        return ""
    parts = [f"<h4>{info['title']}</h4>", f"<div>{info['description']}</div>"]
    if info.get("timescale"):
        parts.append(f"<p><b>Time resolution:</b> {info['timescale']}</p>")
    parts.append(f"<p>{info['source']}<br/>{info.get('da', '')}</p>")
    return "".join(parts)


# ---------------------------------------------------------------------------
# layer card
# ---------------------------------------------------------------------------
class LayerCard:
    """Checkbox + opacity slider + info + legend, like the original cards."""

    def __init__(
        self,
        key: str,
        title: str,
        *,
        visible: bool = False,
        opacity: float = 1.0,
        legend: str = "",
        info_key: str | None = None,
        on_visible: Callable[[str, bool], None] | None = None,
        on_opacity: Callable[[str, float], None] | None = None,
        on_move: Callable[[str, int], None] | None = None,
    ):
        self.key = key
        self.checkbox = widgets.Checkbox(value=visible, description=title, indent=False)
        self.opacity = widgets.FloatSlider(
            value=opacity, min=0, max=1, step=0.05, readout=False, continuous_update=False,
            layout=widgets.Layout(width="80px"),
        )
        self.up = mini_button("▲", "Move layer up")
        self.down = mini_button("▼", "Move layer down")
        self.info_btn = mini_button("ⓘ", "About this layer")
        self.legend = html(legend if visible else "", "tl-legend-host")
        self._legend_html = legend
        self.info = html("", "tl-info")
        self.info.layout.display = "none"
        children = [box([self.up, self.down], vertical=True, width="22px"), self.checkbox]
        if info_key:
            self.info.value = info_html(info_key)
            children.append(self.info_btn)
        children.append(self.opacity)
        self.status = html("", "tl-status")
        self.widget = box(
            [box(children, "tl-card-row", vertical=False), self.legend, self.status, self.info], "tl-card"
        )

        self.checkbox.observe(self._visible_changed, "value")
        if on_opacity:
            self.opacity.observe(lambda ch: on_opacity(self.key, ch["new"]), "value")
        self._on_visible = on_visible
        if on_move:
            self.up.on_click(lambda _: on_move(self.key, -1))
            self.down.on_click(lambda _: on_move(self.key, +1))
        self.info_btn.on_click(self._toggle_info)

    @property
    def visible(self) -> bool:
        return self.checkbox.value

    def set_legend(self, legend: str) -> None:
        self._legend_html = legend
        if self.visible:
            self.legend.value = legend

    def set_status(self, text: str, error: bool = False) -> None:
        self.status.value = text
        if error:
            self.status.add_class("error")
        else:
            self.status.remove_class("error")

    def _visible_changed(self, change) -> None:
        self.legend.value = self._legend_html if change["new"] else ""
        if self._on_visible:
            self._on_visible(self.key, change["new"])

    def _toggle_info(self, _=None) -> None:
        shown = self.info.layout.display != "none"
        self.info.layout.display = "none" if shown else ""
        if shown:
            self.info_btn.remove_class("mod-active")
        else:
            self.info_btn.add_class("mod-active")


def list_item(text_html: str, color: str, buttons: list[widgets.Button]) -> widgets.HBox:
    item = box([html(text_html, "tl-item-text"), *buttons], "tl-item", vertical=False)
    item.layout.border_left = f"6px solid {color}"
    return item
