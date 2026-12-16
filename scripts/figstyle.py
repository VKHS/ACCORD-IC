"""Shared figure style: light surface, thin marks, recessive solid hairline grid.

Sizes are given in CSS pixels (1 px = 0.75 pt) so that the specs read the same on every figure:
lines 2 px, markers >= 8 px with a 2 px surface ring. Colours are the validated categorical
slots 1 and 2 (blue, orange) plus grays for context; text always wears the ink tokens, never a
series colour. Layout helpers work in inches so label offsets stay predictable.
"""
from __future__ import annotations

import logging

import matplotlib

matplotlib.use("Agg")
import matplotlib.patheffects as pe                       # noqa: E402
import matplotlib.pyplot as plt                           # noqa: E402
from matplotlib import font_manager                       # noqa: E402

logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)

DPI = 200
SURFACE, INK, INK2, MUTED = "#fcfcfb", "#0b0b0b", "#52514e", "#898781"
GRID, BASE, LIGHT = "#e1e0d9", "#c3c2b7", "#cfcec6"
BLUE, ORANGE = "#2a78d6", "#eb6834"
BLUE_RAMP = {250: "#86b6ef", 300: "#6da7ec", 400: "#3987e5", 500: "#256abf", 600: "#184f95"}


def _family() -> str:
    for fam in ("Inter", "Liberation Sans", "DejaVu Sans"):
        try:
            font_manager.findfont(fam, fallback_to_default=False)
            return fam
        except ValueError:
            continue
    return "DejaVu Sans"


FAMILY = _family()
W_STRONG = "semibold" if FAMILY == "Inter" else "bold"


def pt(css_px: float) -> float:
    return css_px * 0.75


def setup() -> None:
    plt.rcParams.update({
        "figure.dpi": DPI, "savefig.dpi": DPI, "figure.facecolor": SURFACE,
        "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
        "font.family": "sans-serif", "font.sans-serif": [FAMILY, "DejaVu Sans"], "font.size": 8.5,
        "text.color": INK2, "axes.labelcolor": INK2, "xtick.color": MUTED, "ytick.color": MUTED,
        "axes.edgecolor": BASE, "axes.linewidth": pt(1), "axes.grid": False,
        "xtick.major.size": 0, "ytick.major.size": 0, "legend.frameon": False,
        "axes.spines.top": False, "axes.spines.right": False, "mathtext.default": "regular",
        "svg.hashsalt": "accord-ic",          # stable element ids: the same figure gives the same file
    })


# ----------------------------------------------------------------------------- layout
def axes_in(fig, left, bottom, width, height, **kw):
    """Axes placed by inches from the figure's lower-left corner."""
    w, h = fig.get_size_inches()
    return fig.add_axes([left / w, bottom / h, width / w, height / h], **kw)


def overlay(fig):
    """A transparent full-figure axes whose data units are inches (free-form text and swatches)."""
    w, h = fig.get_size_inches()
    ov = fig.add_axes([0, 0, 1, 1], zorder=20)
    ov.set_xlim(0, w)
    ov.set_ylim(0, h)
    ov.axis("off")
    ov.patch.set_alpha(0)
    return ov


def style(ax, grid: str | None = "y", spines=("bottom",)) -> None:
    for s in ("left", "bottom"):
        ax.spines[s].set_visible(s in spines)
        ax.spines[s].set_color(BASE)
        ax.spines[s].set_linewidth(pt(1))
    if grid:
        ax.grid(axis=grid, color=GRID, linewidth=pt(1), linestyle="-")
        ax.set_axisbelow(True)
    ax.tick_params(colors=MUTED, labelsize=8, length=0, pad=4)


# ------------------------------------------------------------------------------- marks
def dot(ax, x, y, color, marker: str = "o", size: float = 8, z: int = 5, **kw):
    """Marker of at least 8 CSS px carrying a 2 px surface ring."""
    return ax.scatter([x], [y], s=pt(size) ** 2, marker=marker, c=color, edgecolors=SURFACE,
                      linewidths=pt(2), zorder=z, **kw)


def line(ax, xs, ys, color, lw: float = 2, z: int = 3, **kw):
    return ax.plot(xs, ys, color=color, lw=pt(lw), solid_capstyle="round", solid_joinstyle="round", zorder=z, **kw)


HALO = [pe.withStroke(linewidth=pt(3.2), foreground=SURFACE)]


def lab(ax, x, y, text, dx=0.0, dy=0.0, ha="left", va="center", color=INK2, size=8, weight="normal",
        leader=False, halo=True, z=8, **kw):
    """Direct label at data point (x, y), offset by (dx, dy) CSS px; a hairline leader is optional."""
    arrow = dict(arrowstyle="-", color=BASE, lw=pt(1), shrinkA=0, shrinkB=pt(5)) if leader else None
    return ax.annotate(text, (x, y), xytext=(pt(dx), pt(dy)), textcoords="offset points", ha=ha, va=va,
                       fontsize=size, color=color, fontweight=weight, zorder=z, arrowprops=arrow,
                       path_effects=HALO if halo else None, annotation_clip=False, **kw)


def title(fig, x_in, y_in, text, size=11, color=INK, weight=None, **kw):
    w, h = fig.get_size_inches()
    return fig.text(x_in / w, y_in / h, text, fontsize=size, color=color, fontweight=weight or W_STRONG,
                    ha=kw.pop("ha", "left"), va=kw.pop("va", "baseline"), **kw)


def save(fig, path) -> None:
    """Write the figure (format from the suffix) and close it. SVG output carries no date, so a
    figure redrawn from the same numbers gives the same file."""
    kw = {"metadata": {"Date": None}} if str(path).endswith(".svg") else {}
    fig.savefig(path, dpi=DPI, **kw)
    plt.close(fig)
