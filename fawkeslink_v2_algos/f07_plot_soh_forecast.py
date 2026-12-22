# Plot of an SOH forecast: state of health against time in service, with the odometer on a second axis.
# It draws the result of forecast_soh in f04_example_run.

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.ticker import FuncFormatter

STATS = ("min", "avg", "max")

# Colours (blue for the forecast, orange for the warranty curve, neutral inks for the history, text and grid)
SOH_COLOUR = "#257de0"
WARRANTY_COLOUR = "#f47230"
HISTORY_COLOUR = "#8a8a8a"
TEXT_COLOUR = "#191919"
MUTED_COLOUR = "#666666"
GRID_COLOUR = "#e6e6e6"


def plot_soh_forecast(result, title=None, save_path=None, show=True):
    # SOH against time since new (bottom axis) and odometer (top axis).
    #   grey line  : the model's history from a new battery to today (avg temperature profile)
    #   dot        : today's SOH, the start of the forecast
    #   blue line  : forecast for the avg temperature profile
    #   bands      : the range across the min, avg and max temperature profiles, for the history and the forecast.
    #                They show how much the place's temperature range matters; they are not statistical confidence
    #                intervals and do not include the uncertainty of the fitted parameters
    #   orange dashed line : the warranty curve, if the result has one: a battery driven exactly the warranty km in
    #                the warranty years, worst temperature profile (see warranty_curve in f04). It is drawn as far
    #                as the chart goes; the odometer axis at the top is the vehicle's and does not apply to it
    # A text box gives the calendric and cyclic ageing today and at the end of the forecast.
    # save_path writes the figure to a file (PNG, PDF, SVG ...). show opens a window. Returns the matplotlib figure.
    t0, horizon = result["years_in_service"], result["forecast_years"]
    history, forecast = result["history"], result["forecast"]
    start = forecast["start"]

    fig, ax = plt.subplots(figsize=(10, 6.2))

    # History: band over the three profiles (point by point, the avg profile is not always in the middle), avg line
    x_hist = [0.0] + [r["years"] for r in history["avg"]]
    soh_hist = {stat: [100.0] + [r["soh"] for r in history[stat]] for stat in STATS}
    hist_low = [min(v) for v in zip(*soh_hist.values())]
    hist_high = [max(v) for v in zip(*soh_hist.values())]
    ax.fill_between(x_hist, hist_low, hist_high, color=HISTORY_COLOUR, alpha=0.18, linewidth=0)
    ax.plot(x_hist, soh_hist["avg"], color=HISTORY_COLOUR, linewidth=2)

    # Forecast: the same, each profile from its own starting SOH
    x_fc = [t0] + [t0 + r["years"] for r in forecast["avg"]]
    starts = forecast.get("start_by_profile", dict.fromkeys(STATS, start))
    soh = {stat: [starts[stat]["soh"]] + [r["soh"] for r in forecast[stat]] for stat in STATS}
    low = [min(v) for v in zip(*soh.values())]
    high = [max(v) for v in zip(*soh.values())]
    ax.fill_between(x_fc, low, high, color=SOH_COLOUR, alpha=0.18, linewidth=0)
    ax.plot(x_fc, soh["avg"], color=SOH_COLOUR, linewidth=2)

    # Warranty curve, up to the end of the chart
    warranty = result.get("warranty")
    x_w = soh_w = None
    if warranty:
        rows = [r for r in warranty["curve"] if r["years"] <= t0 + horizon + 1e-9]
        x_w = [0.0] + [r["years"] for r in rows]
        soh_w = [100.0] + [r["soh"] for r in rows]
        ax.plot(x_w, soh_w, color=WARRANTY_COLOUR, linewidth=2, linestyle=(0, (5, 2)), zorder=3)

    # Today
    ax.axvline(t0, color=MUTED_COLOUR, linewidth=1, linestyle=(0, (4, 3)))
    ax.scatter([t0], [start["soh"]], s=60, color=SOH_COLOUR, edgecolor="white", linewidth=2, zorder=4)
    # The lower 40 % of the plot is kept free for the text box, so the curve never runs behind it
    y_high = 100.8
    lowest = min(low + soh_w) if warranty else min(low)
    y_low = y_high - (y_high - lowest) / 0.6
    ax.set_ylim(y_low, y_high)
    ax.text(t0, y_high, " Today", ha="left", va="top", fontsize=9, color=MUTED_COLOUR)
    span = y_high - y_low
    history_share = t0 / (t0 + horizon)  # the history label is shortened or dropped when its part is narrow
    history_label = "History (model, from new)" if history_share >= 0.3 else "History" if history_share >= 0.1 else ""
    ax.text(t0 / 2, y_low + 0.012 * span, history_label, ha="center", va="bottom", fontsize=9, color=MUTED_COLOUR)
    ax.text(t0 + horizon / 2, y_low + 0.012 * span, "Forecast", ha="center", va="bottom", fontsize=9, color=MUTED_COLOUR)

    # End labels, highest SOH first, pushed apart where the three forecasts end close together
    # The warranty curve joins them when it reaches the end of the chart; otherwise it is labelled where it ends
    labels = [(soh[stat][-1], f"{stat} temp {soh[stat][-1]:.1f} %", TEXT_COLOUR if stat == "avg" else MUTED_COLOUR)
              for stat in STATS]
    if warranty:
        if x_w[-1] >= t0 + horizon - 1e-6:
            labels.append((soh_w[-1], f"warranty {soh_w[-1]:.1f} %", MUTED_COLOUR))
        else:
            ax.text(x_w[-1] - 0.01 * (t0 + horizon), soh_w[-1] - 0.02 * span, f"warranty ends {soh_w[-1]:.1f} %",
                    ha="right", va="top",
                    fontsize=9, color=MUTED_COLOUR)
    label_y = None
    for value, text, colour in sorted(labels, key=lambda item: -item[0]):
        label_y = value if label_y is None else min(value, label_y - 0.045 * span)
        ax.text(x_fc[-1] + 0.012 * (t0 + horizon), label_y, text, va="center", fontsize=9, color=colour,
                clip_on=False)

    # Calendric and cyclic ageing, today and at the end of the forecast (avg temperature profile)
    end = forecast["avg"][-1]
    end_km = result["odo_km"] + horizon * result["future_km_per_year"]
    source = "estimated" if result["soh_is_estimate_from_elsewhere"] else "model estimate"
    def years_text(n):
        return f"{n:g} year" if n == 1 else f"{n:g} years"

    if not result["soh_is_estimate_from_elsewhere"]:
        source += f", range {hist_low[-1]:.1f} to {hist_high[-1]:.1f} %"
    lines = [
        f"Today ({years_text(t0)}, {result['odo_km']:,.0f} km): SOH {start['soh']:.1f} % ({source})",
        f"    calendric loss {start['calendric']:.1f} %  +  cyclic loss {start['cyclic']:.1f} %",
        f"In {years_text(horizon)} ({years_text(t0 + horizon)}, {end_km:,.0f} km): SOH {end['soh']:.1f} %"
        f"  (range {low[-1]:.1f} to {high[-1]:.1f} %)",
        f"    calendric loss {end['calendric']:.1f} %  +  cyclic loss {end['cyclic']:.1f} %",
        "Calendric: ageing with time, driven by temperature and SOC.",
        "Cyclic: ageing with use, driven by energy throughput, C-rate and DoD.",
    ]
    if warranty:
        lines.append(f"Warranty curve (dashed): {years_text(warranty['years'])} and {warranty['km']:,.0f} km from new, "
                     f"worst temperature profile; SOH {warranty['end_soh']:.1f} % at its end.")
    if result["soh_is_estimate_from_elsewhere"]:
        lines.insert(2, f"    (the model's own estimate for today is {result['model_soh']:.1f} %,"
                        f" range {hist_low[-1]:.1f} to {hist_high[-1]:.1f} %)")
    ax.text(0.015, 0.075, "\n".join(lines), transform=ax.transAxes, ha="left", va="bottom", fontsize=9,
            color=TEXT_COLOUR, linespacing=1.5,
            bbox=dict(boxstyle="round,pad=0.6", facecolor="white", edgecolor=GRID_COLOUR))

    # Axes: years since new at the bottom, odometer at the top (the same axis in other units)
    ax.set_xlim(0, t0 + horizon)
    ax.set_xlabel("Time in service (years)", color=MUTED_COLOUR, fontsize=9)
    ax.set_ylabel("State of health (%)", color=MUTED_COLOUR, fontsize=9)
    ax.grid(axis="y", color=GRID_COLOUR, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID_COLOUR)
    ax.tick_params(colors=MUTED_COLOUR, labelsize=9, length=0)

    # The last point continues the forecast's km per year past the chart, so that a tick beyond the end of the
    # forecast is not drawn at the edge
    years_points = [0.0, t0, t0 + horizon + 1e-9, t0 + horizon + 100]
    km_points = [0.0, result["odo_km"], end_km + 1e-9, end_km + 100 * max(result["future_km_per_year"], 1.0)]
    top = ax.secondary_xaxis("top", functions=(lambda y: np.interp(y, years_points, km_points),
                                                lambda km: np.interp(km, km_points, years_points)))
    top.set_xlabel("Odometer (km)", color=MUTED_COLOUR, fontsize=9)
    top.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:,.0f}"))
    top.tick_params(colors=MUTED_COLOUR, labelsize=9, length=3, color=GRID_COLOUR)
    top.spines["top"].set_color(GRID_COLOUR)

    if title:
        fig.suptitle(title, x=0.02, ha="left", fontsize=13, color=TEXT_COLOUR)
    fig.tight_layout(rect=(0, 0, 0.9, 1))  # leave room on the right for the end labels

    if save_path:
        fig.savefig(save_path, dpi=150)
    if show:
        plt.show()
    return fig
