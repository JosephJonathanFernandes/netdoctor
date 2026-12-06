"""Matplotlib canvas widget for NetDoctor charts.

Theme-matched, transparent background charts with clean axes and subtle area fills.
"""

from __future__ import annotations

from matplotlib import pyplot as plt
from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator

from app.ui.theme import palette_dict


class MplCanvas(FigureCanvas):
    def __init__(
        self,
        width: float = 5,
        height: float = 2.6,
        dpi: int = 100,
        dark: bool = True,
    ):
        self._dark = dark
        self._high_contrast = False
        self._colors = palette_dict(dark)

        plt.rcParams.update({
            "font.size": 8,
            "font.family": "sans-serif",
            "text.color": self._colors["text"],
            "axes.labelcolor": self._colors["text_muted"],
            "xtick.color": self._colors["text_muted"],
            "ytick.color": self._colors["text_muted"],
            "axes.edgecolor": self._colors["border"],
        })

        self.figure = Figure(figsize=(width, height), dpi=dpi)
        self.figure.patch.set_facecolor("none")
        self._axes = self.figure.add_subplot(111)
        self._axes.set_facecolor("none")
        self._apply_style()

        super().__init__(self.figure)
        self.setStyleSheet("background: transparent; border: none;")

    def set_theme(self, dark: bool, high_contrast: bool = False) -> None:
        self._dark = dark
        self._high_contrast = high_contrast
        self._colors = palette_dict(dark, high_contrast)
        self._apply_style()
        self.draw()

    def clear(self) -> None:
        self._axes.clear()
        self._apply_style()
        self.figure.tight_layout()
        self.draw()

    def _apply_style(self, show_y_ticks: bool = True) -> None:
        c = self._colors
        self._axes.set_facecolor("none")
        self._axes.grid(True, axis="y", color=c["border"], linestyle="--", linewidth=0.6, alpha=0.45)
        self._axes.spines["top"].set_visible(False)
        self._axes.spines["right"].set_visible(False)
        self._axes.spines["left"].set_color(c["border"])
        self._axes.spines["bottom"].set_color(c["border"])
        self._axes.tick_params(axis="x", colors=c["text_muted"], labelsize=8)
        self._axes.tick_params(axis="y", colors=c["text_muted"], labelsize=8, length=0)
        self._axes.set_xticks([])
        if show_y_ticks:
            self._axes.yaxis.set_major_locator(MaxNLocator(4, integer=False))
        else:
            self._axes.set_yticks([])

    def plot_line(
        self,
        x,
        y,
        color=None,
        label: str | None = None,
        xlabel: str | None = None,
        ylabel: str | None = None,
        title: str | None = None,
    ) -> None:
        self._axes.clear()
        c = self._colors
        line_color = color or c["accent"]
        self._axes.plot(x, y, color=line_color, linewidth=2.0, label=label)
        if len(x) >= 2:
            self._axes.fill_between(x, y, color=line_color, alpha=0.14)
        if xlabel:
            self._axes.set_xlabel(xlabel, color=c["text_muted"], fontsize=8)
        if ylabel:
            self._axes.set_ylabel(ylabel, color=c["text_muted"], fontsize=8)
        if title:
            self._axes.set_title(title, color=c["text"], fontsize=10, fontweight="semibold", loc="left", pad=8)
        if label:
            self._axes.legend(fontsize=8, frameon=False, loc="upper left", labelcolor=c["text_muted"])
        self._apply_style(show_y_ticks=True)
        self.figure.tight_layout()
        self.draw()

    def plot_empty(self, message: str = "No data available") -> None:
        self._axes.clear()
        c = self._colors
        self._axes.text(
            0.5, 0.5, message,
            transform=self._axes.transAxes,
            ha="center", va="center",
            color=c["text_muted"],
            fontsize=9,
        )
        self._apply_style(show_y_ticks=False)
        self.figure.tight_layout()
        self.draw()
