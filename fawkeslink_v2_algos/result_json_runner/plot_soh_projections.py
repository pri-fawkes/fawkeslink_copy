# Dashboard: degradation_profile (f07) split — SOH vs km | SOH vs years (+ optional warranty).

import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np
from matplotlib.ticker import FuncFormatter

from forecast_pipeline import DAYS_PER_YEAR, build_f07_series

BG = "#1a1a1a"
PANEL = "#141414"
GRID = "#4a4a4a"
TEXT = "#e8e8e8"
MUTED = "#a0a0a0"
GREY_HIST = "#9a9a9a"
ORANGE = "#e89542"
BLUE = "#5ba3e8"
WARRANTY = "#f47230"
BAND = "#257de0"
THRESHOLD = "#d9534f"


def _format_km_axis(km, _):
    return f"{km / 1000:g}k" if km >= 1000 else f"{int(km)}"


def _format_years_axis(years, _):
    return f"{int(years * DAYS_PER_YEAR)}d" if years < 0.15 else f"{years:.1f}y"


def _series_from_payload(payload, model_result):
    if model_result is not None:
        return build_f07_series(model_result)
    viz = payload["visualization_data"]
    o, t = viz["soh_vs_odometer"], viz["soh_vs_time_on_road"]
    s = {
        "years_in_service": t["today_x_years"],
        "odo_km": o["today_x_km"],
        "today_soh": o["today_soh_pct"],
        "history_years": t["history_x_years"],
        "history_km": o["history_x_km"],
        "history_soh_avg": o["history_soh_avg_pct"],
        "history_band_low": o["history_band_low_pct"],
        "history_band_high": o["history_band_high_pct"],
        "forecast_years": t["forecast_x_years"],
        "forecast_km": o["forecast_x_km"],
        "forecast_soh_avg": o["forecast_soh_avg_pct"],
        "forecast_band_low": o["forecast_band_low_pct"],
        "forecast_band_high": o["forecast_band_high_pct"],
        "warranty_years": None,
        "warranty_km": None,
        "warranty_soh": None,
    }
    w = viz.get("warranty_curve")
    if w:
        s["warranty_years"] = w["x_years"]
        s["warranty_km"] = w["x_km"]
        s["warranty_soh"] = w["soh_pct"]
    return s


def _draw_panel(ax, *, title, x_label, x_hist, x_fc, hist_low, hist_high, hist_avg,
                fc_low, fc_high, fc_avg, today_x, today_soh, thresh, x_formatter,
                warranty_x=None, warranty_soh=None):
    ax.set_facecolor(PANEL)
    ax.set_title(title, color=TEXT, fontsize=11, fontweight="bold", pad=8)
    ax.set_ylabel("SoH-C (%)", color=MUTED, fontsize=9)
    ax.set_xlabel(x_label, color=MUTED, fontsize=9)
    ax.tick_params(colors=MUTED, labelsize=8)
    for spine in ax.spines.values():
        spine.set_color(GRID)
    ax.grid(True, color=GRID, linestyle="--", linewidth=0.6, alpha=0.65)
    ax.axhline(thresh, color=THRESHOLD, linestyle="--", linewidth=1.2, alpha=0.9)

    ax.fill_between(x_hist, hist_low, hist_high, color=GREY_HIST, alpha=0.18, linewidth=0)
    ax.plot(x_hist, hist_avg, color=GREY_HIST, linestyle="--", linewidth=1.8, zorder=2)
    ax.fill_between(x_fc, fc_low, fc_high, color=BAND, alpha=0.22, linewidth=0, zorder=1)
    ax.plot(x_fc, fc_avg, color=BLUE, linewidth=2, zorder=3)

    if warranty_x and warranty_soh:
        ax.plot(warranty_x, warranty_soh, color=WARRANTY, linewidth=2, linestyle=(0, (5, 2)), zorder=3)

    ax.axvline(today_x, color=MUTED, linestyle=(0, (4, 3)), linewidth=1)
    ax.scatter([x_hist[0]], [100], s=50, color=GREY_HIST, edgecolors=TEXT, linewidths=0.8, zorder=4)
    ax.scatter([today_x], [today_soh], s=65, color=BLUE, edgecolors=TEXT, linewidths=1, zorder=5)

    ymin = min(min(fc_low), min(hist_low)) - 3
    ax.set_ylim(max(60, ymin), 100.5)
    ax.set_xlim(left=0, right=max(x_fc) * 1.02)
    ax.xaxis.set_major_formatter(FuncFormatter(x_formatter))


def plot_soh_projections(payload, model_result=None, previous_tests=None, save_path=None, show=True):
    s = _series_from_payload(payload, model_result)
    thresh = payload["visualization_data"]["soh_vs_odometer"].get("threshold", 0.7) * 100

    fig = plt.figure(figsize=(12.5, 5.8), facecolor=BG)
    fig.suptitle("SoH-C Projections", color=TEXT, fontsize=14, fontweight="bold", x=0.06, ha="left", y=0.98)

    ax1 = fig.add_subplot(1, 2, 1)
    _draw_panel(
        ax1, title="SoH-C vs Odometer", x_label="Odometer (km)",
        x_hist=s["history_km"], x_fc=s["forecast_km"],
        hist_low=s["history_band_low"], hist_high=s["history_band_high"], hist_avg=s["history_soh_avg"],
        fc_low=s["forecast_band_low"], fc_high=s["forecast_band_high"], fc_avg=s["forecast_soh_avg"],
        today_x=s["odo_km"], today_soh=s["today_soh"], thresh=thresh, x_formatter=_format_km_axis,
        warranty_x=s.get("warranty_km"), warranty_soh=s.get("warranty_soh"),
    )

    ax2 = fig.add_subplot(1, 2, 2)
    _draw_panel(
        ax2, title="SoH-C vs Time on Road", x_label="Time in service (years)",
        x_hist=s["history_years"], x_fc=s["forecast_years"],
        hist_low=s["history_band_low"], hist_high=s["history_band_high"], hist_avg=s["history_soh_avg"],
        fc_low=s["forecast_band_low"], fc_high=s["forecast_band_high"], fc_avg=s["forecast_soh_avg"],
        today_x=s["years_in_service"], today_soh=s["today_soh"], thresh=thresh, x_formatter=_format_years_axis,
        warranty_x=s.get("warranty_years"), warranty_soh=s.get("warranty_soh"),
    )

    handles = [
        mpatches.Patch(facecolor=GREY_HIST, edgecolor=TEXT, label="History (avg + band)"),
        mpatches.Patch(facecolor=BLUE, edgecolor=TEXT, label="Current / forecast (avg)"),
        mpatches.Patch(facecolor=BAND, alpha=0.35, label="Min–max temp band"),
        plt.Line2D([0], [0], color=WARRANTY, linewidth=2, linestyle=(0, (5, 2)), label="Warranty (worst case)"),
        plt.Line2D([0], [0], color=THRESHOLD, linestyle="--", linewidth=1.2, label="70% EOL"),
    ]
    fig.legend(handles=handles, loc="lower center", ncol=5, frameon=False, labelcolor=TEXT,
               fontsize=8, bbox_to_anchor=(0.5, 0.02))
    fig.tight_layout(rect=(0, 0.08, 1, 0.94))

    if save_path:
        fig.savefig(save_path, dpi=150, facecolor=BG, edgecolor="none")
    if show:
        plt.show()
    return fig