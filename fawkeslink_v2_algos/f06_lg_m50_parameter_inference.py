# Parameter inference for the semiempirical degradation model (f03) for the LG Chem INR21700-M50 / M50T cell
# (5 Ah cylindrical 21700, NMC811 / graphite-SiOx), using f05 on public test data.
#
# Test data (see data/build_lg_m50_test_data.py for the sources and how the CSVs were made):
#   data/lg_m50_calendar_tests.csv  - WMG (Warwick) calendar-ageing study, LG M50: 0, 25 and 45 degC, 13 SOCs, ~2 years
#   data/lg_m50t_cycling_tests.csv  - Imperial College (Kirkaldy et al. 2024) cycle-ageing study, LG M50T: 10, 25 and
#                                     40 degC set points, five SOC windows, 0.3C charge / 1C discharge
#
# Choices made in the fit (change them in the constants below):
#   * Only check-ups down to 80 % SOH are used. Many cycled cells show a knee (sudden fast fade) below that, which the
#     model's power law cannot follow, and 80 % is the usual end of life for a vehicle battery.
#   * CALENDAR_MIN_TEMP_C and CYCLING_EXPERIMENTS select the tests that are fitted. The reasons are given next to them.
#   * The calendar ageing during each cycling test is subtracted before the cyclic fit (see f05).
#   * k_C (C-rate stress) cannot be fitted: every cycling test used the same 0.3C charge. It stays at f03's default.
#   * The cycling tests' mean SOC is used twice: for the cyclic SOC stress (k_SOC) and for the calendar ageing during the test.
#
# Run this file from the project folder. It prints the fit reports, writes the fitted parameters to
# data/lg_m50_fit_result.json and saves two plots. That file is a record of the fit; the model reads its parameters
# from vehicle_params_soh_rul.xlsx (see f03). To use the fitted values for a vehicle, type them into its row there.

import json

import numpy as np
import pandas as pd

from f05_parameter_estimation_tool import (
    fit_calendric_parameters,
    fit_cyclic_parameters,
    predict_calendric,
    predict_cyclic,
    print_fit_report,
)

CALENDAR_CSV = "data/lg_m50_calendar_tests.csv"
CYCLING_CSV = "data/lg_m50t_cycling_tests.csv"
FIT_RESULT_JSON = "data/lg_m50_fit_result.json"

MAX_CAPACITY_LOSS = 20.0  # %, check-ups beyond this are left out of both fits

# Calendar tests at or above this storage temperature are fitted. The 0 degC tests are left out: they lost almost as
# much capacity as the 25 degC tests (about 4 % against 5 % after 450 days), which one Arrhenius law cannot describe
# together with the clear rise from 25 to 45 degC. Fitting 25 and 45 degC gives an unbiased fit over the range a parked
# vehicle battery sees in a warm climate, but it underestimates the measured loss at 0 degC by about 1.7 % points.
# Set this to 0.0 to fit all three temperatures instead (Ea drops to about 14 kJ/mol; the fit is then about 0.8 %
# points too high at 25 degC and too low at 0 and 45 degC).
CALENDAR_MIN_TEMP_C = 25.0

# A check-up is used only if at least this many cells of the storage condition were measured. The dataset gives the
# mean capacity of the cells of a condition; when only one cell is left the mean jumps (45 degC, 90 % SOC).
CALENDAR_MIN_CELLS = 2

# Cycling experiments that are fitted (keys as in the dataset): "1" 0-30 %, "2,2" 70-85 %, "3" 85-100 %,
# "4" 0-100 % with a drive-cycle discharge, "5" 0-100 % at constant current.
# The fit is aimed at personal vehicles, which are driven with a varying load and often sit near full charge:
#   * Experiment 4 (drive-cycle discharge) is the full-range reference. Experiment 5 covers the same window with a
#     constant 1C discharge and loses clearly more capacity (18.6 % against 13.5 % after 500 cycles at 10 degC). The
#     model sees the two as the same condition, so only the one closer to real driving is used.
#   * Experiments 2,2 and 3 (70-85 % and 85-100 %) give the effect of cycling near full charge (k_SOC) and of the DoD
#     (gamma). These two parameters rest on three conditions only (DoD 15 % at two SOC windows, DoD 100 % at one), so
#     they are strongly linked: do not read either on its own.
#   * Experiment 1 (0-30 %) is left out: cycling at low SOC works the silicon in the anode hard and the cells lose
#     capacity much faster than in any other window. The SOC term rises with the mean SOC, so it cannot describe this
#     as well; the parameters therefore understate the ageing of a battery that is cycled mostly below 50 % SOC.
CYCLING_EXPERIMENTS = ("2,2", "3", "4")


def load_calendar():
    df = pd.read_csv(CALENDAR_CSV)
    keep = ((df["time_days"] > 0) & (df["capacity_loss"] <= MAX_CAPACITY_LOSS)
            & (df["temp_c"] >= CALENDAR_MIN_TEMP_C) & (df["n_cells"] >= CALENDAR_MIN_CELLS))
    return df[keep].reset_index(drop=True)


def load_cycling(experiments=CYCLING_EXPERIMENTS):
    df = pd.read_csv(CYCLING_CSV, dtype={"experiment": str})
    keep = (df["efc"] > 0) & (df["capacity_loss"] <= MAX_CAPACITY_LOSS) & df["experiment"].isin(experiments)
    # drop a cell's later check-ups once it has crossed the limit, even if a later reading dips back under it
    crossed = (df["capacity_loss"] > MAX_CAPACITY_LOSS).groupby(df["test_id"]).cummax()
    return df[keep & ~crossed].reset_index(drop=True)


def residual_table(result, by):
    # Mean error (fitted - measured) and RMSE per group of tests, in % capacity loss
    df = result["data"].assign(error=result["predicted"] - result["measured"])
    table = df.groupby(by)["error"].agg(points="size", mean_error="mean", rmse=lambda e: float(np.sqrt((e ** 2).mean())))
    return table.round(2)


# ---------------------------------------------------------------------------
# Plots
# ---------------------------------------------------------------------------

TEXT_COLOUR = "#191919"
MUTED_COLOUR = "#666666"
GRID_COLOUR = "#e6e6e6"
TEMP_COLOURS = ["#257de0", "#f47230", "#00b894"]  # coldest to hottest set point (first three categorical slots)


def _style_axis(ax, title):
    ax.set_title(title, loc="left", fontsize=10, color=TEXT_COLOUR)
    ax.grid(color=GRID_COLOUR, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID_COLOUR)
    ax.tick_params(colors=MUTED_COLOUR, labelsize=8, length=0)


def plot_calendar_fit(result, save_path=None, show=True):
    # One panel per storage temperature. Dots: measured, lines: fitted, shade: storage SOC (light = low, dark = high).
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap

    df = result["data"].assign(measured=result["measured"])
    temps = sorted(df["temp_c"].unique())
    ramp = LinearSegmentedColormap.from_list("soc", ["#a9cdf5", "#257de0", "#0b2f5e"])
    fig, axes = plt.subplots(1, len(temps), figsize=(4.6 * len(temps), 4.6), sharey=True, squeeze=False)
    for ax, temp in zip(axes[0], temps):
        at_temp = df[df["temp_c"] == temp]
        for soc, test in at_temp.groupby("soc"):
            colour = ramp(soc)
            grid = pd.DataFrame({"time_days": np.linspace(0, test["time_days"].max(), 60), "temp_c": temp, "soc": soc})
            ax.plot(grid["time_days"], predict_calendric(grid, result["params"]), color=colour, linewidth=1.5)
            ax.scatter(test["time_days"], test["measured"], s=14, color=colour, edgecolor="white", linewidth=0.5, zorder=3)
        _style_axis(ax, f"Stored at {temp:g} °C")
        ax.set_xlabel("Storage time (days)", color=MUTED_COLOUR, fontsize=9)
    axes[0][0].set_ylabel("Capacity loss (%)", color=MUTED_COLOUR, fontsize=9)
    scale = plt.cm.ScalarMappable(cmap=ramp, norm=plt.Normalize(0, 100))
    bar = fig.colorbar(scale, ax=axes[0].tolist(), pad=0.015, aspect=30)
    bar.set_label("Storage SOC (%)", color=MUTED_COLOUR, fontsize=9)
    bar.ax.tick_params(colors=MUTED_COLOUR, labelsize=8, length=0)
    bar.outline.set_visible(False)
    fig.suptitle(f"LG M50 calendar ageing: measured (dots) and fitted (lines). RMSE {result['rmse']:.2f} %",
                 x=0.01, ha="left", fontsize=12, color=TEXT_COLOUR)
    if save_path:
        fig.savefig(save_path, dpi=150, bbox_inches="tight")
    if show:
        plt.show()
    return fig


def plot_cycling_fit(result, calendric_params, save_path=None, show=True):
    # One panel per SOC window, colour by temperature set point. Dots: measured total loss of every cell,
    # lines: fitted total loss (cyclic + calendar ageing during the test) of every cell.
    import matplotlib.pyplot as plt

    df = result["data"]
    total = result["measured"] + (result["calendric_removed"] if result["calendric_removed"] is not None else 0)
    df = df.assign(total=total)
    windows = list(dict.fromkeys(df.sort_values("experiment")["soc_window"]))
    set_temps = sorted(df["set_temp_c"].unique())
    fig, axes = plt.subplots(1, len(windows), figsize=(4.2 * len(windows), 4.6), sharey=True, squeeze=False)
    for ax, window in zip(axes[0], windows):
        for test_id, cell in df[df["soc_window"] == window].groupby("test_id"):
            colour = TEMP_COLOURS[set_temps.index(cell["set_temp_c"].iloc[0])]
            # fitted curve at this cell's own condition and test pace (days per cycle)
            grid = pd.concat([cell.iloc[[0]]] * 60, ignore_index=True)
            grid["efc"] = np.linspace(0, cell["efc"].max(), 60)
            grid["time_days"] = grid["efc"] * cell["time_days"].max() / cell["efc"].max()
            fitted = predict_cyclic(grid, result["params"])
            if result["calendric_removed"] is not None:
                fitted = fitted + predict_calendric(grid, calendric_params)
            ax.plot(grid["efc"], fitted, color=colour, linewidth=1.5)
            ax.scatter(cell["efc"], cell["total"], s=14, color=colour, edgecolor="white", linewidth=0.5, zorder=3)
        _style_axis(ax, f"Cycled {window}")
        ax.set_xlabel("Equivalent full cycles", color=MUTED_COLOUR, fontsize=9)
    axes[0][0].set_ylabel("Capacity loss (%)", color=MUTED_COLOUR, fontsize=9)
    handles = [plt.Line2D([], [], color=c, linewidth=2, label=f"{t} °C set point") for c, t in zip(TEMP_COLOURS, set_temps)]
    fig.legend(handles=handles, loc="upper right", bbox_to_anchor=(0.985, 1.0), ncol=len(handles), frameon=False, fontsize=9, labelcolor=TEXT_COLOUR)
    fig.suptitle(f"LG M50T cycle ageing: measured (dots) and fitted (lines), per cell. RMSE {result['rmse']:.2f} %",
                 x=0.01, ha="left", fontsize=12, color=TEXT_COLOUR)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    if save_path:
        fig.savefig(save_path, dpi=150)
    if show:
        plt.show()
    return fig


if __name__ == "__main__":
    calendric = fit_calendric_parameters(load_calendar())
    print_fit_report(calendric)
    print(residual_table(calendric, "temp_c"), "\n")

    cyclic = fit_cyclic_parameters(load_cycling(), calendric_params=calendric["params"])
    print_fit_report(cyclic)
    print(residual_table(cyclic, ["soc_window", "set_temp_c"]), "\n")

    with open(FIT_RESULT_JSON, "w") as f:
        json.dump({
            "cell": "LG Chem INR21700-M50 / M50T, 5 Ah",
            "calendric_params": calendric["params"],
            "cyclic_params": cyclic["params"],
            "fit": {
                "calendric": {"fitted": calendric["fitted"], "rmse": calendric["rmse"], "r2": calendric["r2"],
                              "n_points": calendric["n_points"], "std_error": calendric["std_error"]},
                "cyclic": {"fitted": cyclic["fitted"], "rmse": cyclic["rmse"], "r2": cyclic["r2"],
                           "n_points": cyclic["n_points"], "std_error": cyclic["std_error"],
                           "not_fitted": cyclic["fixed"]},
            },
        }, f, indent=2)
    print(f"parameters written to {FIT_RESULT_JSON}")

    plot_calendar_fit(calendric, save_path="lg_m50_calendar_fit.png", show=False)
    plot_cycling_fit(cyclic, calendric["params"], save_path="lg_m50t_cycling_fit.png", show=True)
