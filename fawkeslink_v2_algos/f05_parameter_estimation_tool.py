# Parameter estimation for the semiempirical degradation model (f03) from battery test data.
#
# The model has two components, and each is fitted from its own kind of test:
#   1) Calendric parameters (a, b, c, Ea) from calendar-ageing (storage) tests: cells held at a fixed temperature and SOC,
#      with the capacity loss measured at several check-ups.
#   2) Cyclic parameters (d, e, Ea_high, Ea_low, k_C, gamma, k_SOC) from cycling tests: cells cycled at a fixed temperature,
#      charge C-rate and DoD, with the capacity loss measured at several check-ups.
# Every test must run at one constant condition. The fit uses the same equations as f03 (it calls f03's functions),
# so the fitted parameter dicts can be passed straight to f03, e.g.
#   calculate_degradation_profile(..., calendric_params=cal_fit["params"], cyclic_params=cyc_fit["params"])
#
# Test data: a pandas DataFrame or a CSV file path, one row per check-up (measurement point).
#   Calendar tests, required columns:
#     temp_c         storage temperature in degC
#     soc            storage SOC, fraction (0.5 for 50 %)
#     time_days      days since the start of the test
#     capacity_loss  measured capacity loss in % (100 - SOH)
#   Cycling tests, required columns:
#     temp_c         battery temperature while cycling in degC
#     c_rate         charge C-rate in 1/h
#     dod            depth of discharge, fraction
#     capacity_loss  measured capacity loss in % (100 - SOH)
#     and either efc (equivalent full cycles, = energy throughput / nominal energy, as in f02)
#     or both energy_throughput (kWh) and nominal_energy (kWh)
#   Optional columns, both kinds:
#     test_id        name of the test (cell). Used to draw one curve per test in the plots
#   Optional columns, cycling tests:
#     soc            mean SOC of the cycling window, fraction (0.925 for cycling between 85 and 100 %). Needed to fit
#                    k_SOC, the effect of where the SOC window sits; without it the SOC stress is left out
#     time_days      test duration in days. When time_days and soc are both present and calendric parameters are
#                    given, the calendar ageing that happened during the cycling test is subtracted before the cyclic
#                    fit, because a cycling test's measured loss contains both components
#
# A parameter is only fitted if the data can tell it apart from the others (e.g. Ea needs at least two temperatures,
# b at least two SOCs); otherwise it is kept at its starting value and the reason is listed in the result's "fixed".
# Check the "std_error" of each fitted parameter as well: a standard error as large as the value means the data hardly
# constrains it, and more varied tests are needed.

import math

import numpy as np
import pandas as pd
from scipy.optimize import least_squares

from f03_semiempirical_degradation_model import (
    DEFAULT_CALENDRIC_PARAMS,
    DEFAULT_CYCLIC_PARAMS,
    calculate_calendric_degradation,
    calculate_cyclic_degradation,
)

CALENDRIC_FIT = ("a", "b", "c", "Ea")
CYCLIC_FIT = ("d", "e", "Ea_high", "Ea_low", "k_C", "gamma", "k_SOC")

# Lower and upper limits for each fitted parameter (physically sensible ranges, wide enough for common chemistries)
DEFAULT_BOUNDS = {
    "a": (1e-6, 100.0),        # %/year^c
    "b": (0.0, 10.0),
    "c": (0.1, 1.0),
    "Ea": (0.0, 150000.0),     # J/mol
    "d": (1e-6, 100.0),        # %
    "e": (0.1, 1.0),
    "Ea_high": (0.0, 150000.0),
    "Ea_low": (0.0, 200000.0),
    "k_C": (0.0, 3.0),
    "gamma": (0.0, 3.0),
    "k_SOC": (-10.0, 10.0),    # negative if cycling at low SOC is the harder case
}


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------

def load_test_data(source):
    # source is a DataFrame or the path of a CSV file. Returns a copy as a DataFrame.
    if isinstance(source, pd.DataFrame):
        return source.copy()
    return pd.read_csv(source)


def _require(df, columns, kind):
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise ValueError(f"{kind} test data is missing the column(s): {', '.join(missing)}")
    if df.empty:
        raise ValueError(f"{kind} test data has no rows")
    if df[list(columns)].isna().any().any():
        raise ValueError(f"{kind} test data has empty values in: {', '.join(columns)}")


def _cycling_efc(df):
    # Equivalent full cycles of each row, from the efc column or from energy_throughput / nominal_energy
    if "efc" in df.columns:
        return df["efc"].to_numpy(dtype=float)
    _require(df, ("energy_throughput", "nominal_energy"), "Cycling")
    return (df["energy_throughput"] / df["nominal_energy"]).to_numpy(dtype=float)


# ---------------------------------------------------------------------------
# Model predictions (through f03, so the fit and the model can never disagree)
# ---------------------------------------------------------------------------

def predict_calendric(df, params):
    # Calendric capacity loss (%) for every row of calendar test data
    return np.array([
        calculate_calendric_degradation(row.time_days, row.temp_c, row.soc, params)
        for row in df[["time_days", "temp_c", "soc"]].itertuples(index=False)
    ])


def predict_cyclic(df, params):
    # Cyclic capacity loss (%) for every row of cycling test data. The model depends on throughput / nominal energy
    # only, so it is evaluated with the equivalent full cycles and a nominal energy of 1.
    # The SOC stress uses the soc column (mean SOC of the cycling window) and is left out when there is none.
    efc = _cycling_efc(df)
    soc = df["soc"].to_numpy(dtype=float) if "soc" in df.columns else [None] * len(df)
    return np.array([
        calculate_cyclic_degradation(n, row.temp_c, row.c_rate, row.dod, 1.0, mean_soc, params)
        for n, mean_soc, row in zip(efc, soc, df[["temp_c", "c_rate", "dod"]].itertuples(index=False))
    ])


def _calendric_during_cycling(df, calendric_params):
    # Calendar ageing during each cycling check-up, or None when the data or the parameters for it are missing
    if calendric_params is None or not {"time_days", "soc"} <= set(df.columns):
        return None
    return predict_calendric(df, calendric_params)


# ---------------------------------------------------------------------------
# Which parameters the data can identify
# ---------------------------------------------------------------------------

def _n_distinct(values):
    return len(np.unique(np.round(np.asarray(values, dtype=float), 9)))


def _calendric_identifiable(df, params):
    # Returns {name: reason} for the calendric parameters the data cannot determine
    reasons = {}
    if _n_distinct(df["temp_c"]) < 2:
        reasons["Ea"] = "all calendar tests are at one temperature"
    if _n_distinct(df["soc"]) < 2:
        reasons["b"] = "all calendar tests are at one SOC"
    if _n_distinct(df["time_days"][df["time_days"] > 0]) < 2:
        reasons["c"] = "fewer than two check-up times after the start"
    return reasons


def _cyclic_identifiable(df, params):
    # Returns {name: reason} for the cyclic parameters the data cannot determine
    reasons = {}
    temp_k = df["temp_c"].to_numpy(dtype=float) + 273.15
    t_ref = params["T_ref"]
    above = temp_k > t_ref + 1e-9
    below = (temp_k < t_ref - 1e-9) & (df["c_rate"].to_numpy(dtype=float) > 0)
    if not above.any():
        reasons["Ea_high"] = f"no cycling test above the reference temperature ({t_ref - 273.15:.0f} degC)"
    elif _n_distinct(temp_k[~below]) < 2:
        reasons["Ea_high"] = "only one cycling temperature at or above the reference temperature"
    if not below.any():
        reasons["Ea_low"] = f"no cycling test below the reference temperature ({t_ref - 273.15:.0f} degC) with a charge current"
    if _n_distinct(df["c_rate"]) < 2:
        reasons["k_C"] = "all cycling tests are at one C-rate"
    if _n_distinct(df["dod"]) < 2:
        reasons["gamma"] = "all cycling tests are at one DoD"
    if "soc" not in df.columns:
        reasons["k_SOC"] = "the cycling tests have no soc column"
    elif _n_distinct(df["soc"]) < 2:
        reasons["k_SOC"] = "all cycling tests are at one mean SOC"
    elif "gamma" not in reasons and len(df[["dod", "soc"]].round(9).drop_duplicates()) < 3:
        reasons["k_SOC"] = "DoD and mean SOC change together in the cycling tests, so their effects cannot be separated"
    efc = _cycling_efc(df)
    if _n_distinct(efc[efc > 0]) < 2:
        reasons["e"] = "fewer than two check-up throughputs after the start"
    return reasons


# ---------------------------------------------------------------------------
# Fitting
# ---------------------------------------------------------------------------

def _fit(names, base_params, bounds, predict, df, measured, loss):
    # Least-squares fit of the parameters `names`, keeping the rest of base_params fixed.
    # The parameters are optimised relative to their starting values, so that a, Ea (~1e4) and gamma (~1) have
    # comparable step sizes.
    names = list(names)
    start = np.array([base_params[n] for n in names], dtype=float)
    scale = np.where(np.abs(start) > 0, np.abs(start), 1.0)
    lower = np.array([bounds[n][0] for n in names]) / scale
    upper = np.array([bounds[n][1] for n in names]) / scale
    x0 = np.clip(start / scale, lower, upper)

    def params_from(x):
        p = dict(base_params)
        p.update({n: float(v) for n, v in zip(names, x * scale)})
        return p

    def residuals(x):
        return predict(df, params_from(x)) - measured

    solution = least_squares(residuals, x0, bounds=(lower, upper), loss=loss)
    params = params_from(solution.x)
    predicted = predict(df, params)
    resid = predicted - measured

    # Standard errors from the Jacobian at the solution (linearised, so only a guide)
    n, k = len(measured), len(names)
    ss_res = float(np.sum(resid ** 2))
    std_error = {}
    if n > k:
        jac = solution.jac
        cov = np.linalg.pinv(jac.T @ jac) * ss_res / (n - k)
        std_error = {name: float(math.sqrt(max(cov[i, i], 0.0)) * scale[i]) for i, name in enumerate(names)}
    at_bound = [name for name, x, lo, hi in zip(names, solution.x, lower, upper)
                if math.isclose(x, lo, rel_tol=1e-6, abs_tol=1e-12) or math.isclose(x, hi, rel_tol=1e-6)]

    ss_tot = float(np.sum((measured - measured.mean()) ** 2))
    return {
        "params": params,
        "fitted": names,
        "std_error": std_error,
        "at_bound": at_bound,
        "rmse": math.sqrt(ss_res / n),
        "r2": 1 - ss_res / ss_tot if ss_tot > 0 else float("nan"),
        "n_points": n,
        "success": bool(solution.success),
        "message": solution.message,
        "measured": measured,
        "predicted": predicted,
    }


def _choose(fit, defaults, unidentifiable):
    # Parameters to fit: the requested ones minus those the data cannot determine
    requested = list(defaults if fit is None else fit)
    unknown = [n for n in requested if n not in defaults]
    if unknown:
        raise ValueError(f"cannot fit {', '.join(unknown)}; choose from {', '.join(defaults)}")
    names = [n for n in requested if n not in unidentifiable]
    if not names:
        raise ValueError("the data cannot determine any of the requested parameters: " +
                         "; ".join(f"{n}: {r}" for n, r in unidentifiable.items()))
    fixed = {n: unidentifiable[n] for n in requested if n in unidentifiable}
    fixed.update({n: "not requested" for n in defaults if n not in requested})
    return names, fixed


def fit_calendric_parameters(data, fit=None, initial=None, bounds=None, loss="linear"):
    # Fit the calendric parameters to calendar-ageing test data.
    # data    : DataFrame or CSV path (see the column list at the top of this file)
    # fit     : names of the parameters to fit, default all of a, b, c, Ea
    # initial : starting values and fixed values, default f03's DEFAULT_CALENDRIC_PARAMS (T_ref and SOC_ref stay fixed)
    # bounds  : {name: (low, high)} to override DEFAULT_BOUNDS
    # loss    : "linear" for ordinary least squares, or "soft_l1" / "huber" to reduce the pull of outliers
    # Returns a dict:
    #   params     full parameter dict, ready for f03
    #   fitted     names of the fitted parameters
    #   fixed      {name: reason} for the parameters kept at their starting value
    #   std_error  {name: standard error} of the fitted parameters
    #   at_bound   fitted parameters that ended on a bound (widen the bound or check the data)
    #   rmse, r2   goodness of fit in % capacity loss
    #   data, measured, predicted   the test data and the measured and fitted loss per row
    df = load_test_data(data)
    _require(df, ("temp_c", "soc", "time_days", "capacity_loss"), "Calendar")
    base = {**DEFAULT_CALENDRIC_PARAMS, **(initial or {})}
    names, fixed = _choose(fit, CALENDRIC_FIT, _calendric_identifiable(df, base))
    measured = df["capacity_loss"].to_numpy(dtype=float)
    result = _fit(names, base, {**DEFAULT_BOUNDS, **(bounds or {})}, predict_calendric, df, measured, loss)
    result.update({"kind": "calendric", "fixed": fixed, "data": df})
    return result


def fit_cyclic_parameters(data, calendric_params=None, fit=None, initial=None, bounds=None, loss="linear"):
    # Fit the cyclic parameters to cycling test data.
    # calendric_params : fitted (or assumed) calendric parameters. When given and the data has time_days and soc, the
    #                    calendar ageing during each test is subtracted from the measured loss before fitting
    # The other arguments and the result are as in fit_calendric_parameters. The result's "measured" and "predicted"
    # are the cyclic part only; "calendric_removed" holds the subtracted calendric loss per row (or None).
    df = load_test_data(data)
    _require(df, ("temp_c", "c_rate", "dod", "capacity_loss"), "Cycling")
    _cycling_efc(df)  # checks that the throughput columns are present
    base = {**DEFAULT_CYCLIC_PARAMS, **(initial or {})}
    names, fixed = _choose(fit, CYCLIC_FIT, _cyclic_identifiable(df, base))
    measured = df["capacity_loss"].to_numpy(dtype=float)
    calendric = _calendric_during_cycling(df, calendric_params)
    if calendric is not None:
        measured = measured - calendric
    result = _fit(names, base, {**DEFAULT_BOUNDS, **(bounds or {})}, predict_cyclic, df, measured, loss)
    result.update({"kind": "cyclic", "fixed": fixed, "data": df, "calendric_removed": calendric})
    return result


def estimate_parameters(calendar_data=None, cycling_data=None, **options):
    # Fit both components in the right order: calendric first, then cyclic with the calendar ageing removed.
    # Either kind of data may be left out. options are passed to both fits as calendric_options / cyclic_options, e.g.
    #   estimate_parameters(cal_df, cyc_df, cyclic_options={"fit": ["d", "e", "Ea_high"]})
    # Returns {"calendric": result or None, "cyclic": result or None}.
    if calendar_data is None and cycling_data is None:
        raise ValueError("give calendar_data, cycling_data or both")
    unknown = set(options) - {"calendric_options", "cyclic_options"}
    if unknown:
        raise ValueError(f"unknown option(s): {', '.join(sorted(unknown))}")
    cal = None
    if calendar_data is not None:
        cal = fit_calendric_parameters(calendar_data, **options.get("calendric_options", {}))
    cyc = None
    if cycling_data is not None:
        cyc = fit_cyclic_parameters(cycling_data, calendric_params=cal["params"] if cal else None,
                                    **options.get("cyclic_options", {}))
    return {"calendric": cal, "cyclic": cyc}


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------

def print_fit_report(result, true_params=None):
    # Table of the fitted parameters with their standard errors (and the true values, when known, e.g. for a test)
    print(f"--- {result['kind']} fit: {result['n_points']} points, RMSE {result['rmse']:.3f} %, R2 {result['r2']:.4f} ---")
    header = f"{'parameter':<10}{'value':>14}{'std error':>14}"
    if true_params:
        header += f"{'true':>14}"
    print(header)
    for name in result["fitted"]:
        line = f"{name:<10}{result['params'][name]:>14.5g}{result['std_error'].get(name, float('nan')):>14.3g}"
        if true_params:
            line += f"{true_params[name]:>14.5g}"
        if name in result["at_bound"]:
            line += "   (at bound)"
        print(line)
    for name, reason in result["fixed"].items():
        print(f"{name:<10}{result['params'][name]:>14.5g}   fixed: {reason}")
    if result.get("calendric_removed") is not None:
        print("(calendar ageing during the cycling tests was subtracted before fitting)")
    if not result["success"]:
        print(f"WARNING: the optimiser did not converge: {result['message']}")


# Reference categorical palette, fixed order (one colour per test, up to eight tests)
TEST_COLOURS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
TEXT_COLOUR = "#191919"
MUTED_COLOUR = "#666666"
GRID_COLOUR = "#e6e6e6"


def _style_axis(ax, xlabel, ylabel, title):
    ax.set_title(title, loc="left", fontsize=11, color=TEXT_COLOUR)
    ax.set_xlabel(xlabel, color=MUTED_COLOUR, fontsize=9)
    ax.set_ylabel(ylabel, color=MUTED_COLOUR, fontsize=9)
    ax.grid(color=GRID_COLOUR, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID_COLOUR)
    ax.tick_params(colors=MUTED_COLOUR, labelsize=9, length=0)


def plot_fit(result, title=None, save_path=None, show=True):
    # Two panels: left, the measured points and the fitted curve of every test against time (calendric) or
    # equivalent full cycles (cyclic); right, fitted against measured for every point, with the 1:1 line.
    # With more than eight tests the curves are drawn in grey without a legend. Returns the matplotlib figure.
    import matplotlib.pyplot as plt

    df = result["data"]
    cyclic = result["kind"] == "cyclic"
    x_values = _cycling_efc(df) if cyclic else df["time_days"].to_numpy(dtype=float)
    measured, predicted = result["measured"], result["predicted"]
    if "test_id" in df.columns:
        groups = df["test_id"].astype(str).to_numpy()
    elif cyclic:
        groups = df.apply(lambda r: f"{r.temp_c:g} degC, {r.c_rate:g}C, DoD {r.dod:g}", axis=1).to_numpy()
    else:
        groups = df.apply(lambda r: f"{r.temp_c:g} degC, SOC {r.soc:g}", axis=1).to_numpy()
    tests = list(dict.fromkeys(groups))
    coloured = len(tests) <= len(TEST_COLOURS)

    fig, (ax_curve, ax_parity) = plt.subplots(1, 2, figsize=(12, 5.2), gridspec_kw={"width_ratios": [1.6, 1]})

    for i, test in enumerate(tests):
        rows = groups == test
        colour = TEST_COLOURS[i] if coloured else MUTED_COLOUR
        # Fitted curve on a fine grid from 0 to the last check-up, at this test's condition
        first = df[rows].iloc[[0]]
        x_grid = np.linspace(0, x_values[rows].max(), 60)
        grid = pd.concat([first] * len(x_grid), ignore_index=True)
        if cyclic:
            grid = grid.drop(columns=["energy_throughput", "nominal_energy"], errors="ignore")
            grid["efc"] = x_grid
            curve = predict_cyclic(grid, result["params"])
        else:
            grid["time_days"] = x_grid
            curve = predict_calendric(grid, result["params"])
        ax_curve.plot(x_grid, curve, color=colour, linewidth=2, label=test if coloured else None)
        ax_curve.scatter(x_values[rows], measured[rows], s=36, color=colour, edgecolor="white", linewidth=1.2, zorder=3)
        ax_parity.scatter(measured[rows], predicted[rows], s=36, color=colour, edgecolor="white", linewidth=1.2, zorder=3)

    loss_label = "Cyclic capacity loss (%)" if cyclic else "Calendric capacity loss (%)"
    if cyclic and result.get("calendric_removed") is not None:
        loss_label += ", calendar ageing removed"
    _style_axis(ax_curve, "Equivalent full cycles" if cyclic else "Time (days)", loss_label,
                "Measured (dots) and fitted (lines) per test")
    if coloured:
        ax_curve.legend(frameon=False, fontsize=8, labelcolor=TEXT_COLOUR, loc="upper left")

    limit = max(measured.max(), predicted.max()) * 1.05
    ax_parity.plot([0, limit], [0, limit], color=MUTED_COLOUR, linewidth=1, linestyle="--")
    ax_parity.set_xlim(0, limit)
    ax_parity.set_ylim(0, limit)
    ax_parity.set_aspect("equal")
    _style_axis(ax_parity, "Measured loss (%)", "Fitted loss (%)",
                f"Fitted vs measured (RMSE {result['rmse']:.2f} %, R² {result['r2']:.3f})")

    fig.suptitle(title or f"{result['kind'].capitalize()} parameter fit", x=0.01, ha="left", fontsize=13,
                 color=TEXT_COLOUR)
    fig.tight_layout()
    if save_path:
        fig.savefig(save_path, dpi=150)
    if show:
        plt.show()
    return fig


# ---------------------------------------------------------------------------
# Demonstration with synthetic data
# ---------------------------------------------------------------------------

def make_synthetic_test_data(calendric_params, cyclic_params, noise=0.1, seed=0):
    # Calendar and cycling test data generated from known parameters plus Gaussian noise (noise is the standard
    # deviation in % capacity loss). Use it to check that the fit recovers the parameters; it is not real data.
    rng = np.random.default_rng(seed)
    cal_rows = []
    # Eight storage conditions: three temperatures and three SOCs, not every combination
    for temp, soc in [(25, 0.3), (25, 0.6), (25, 0.95), (35, 0.6), (35, 0.95), (45, 0.3), (45, 0.6), (45, 0.95)]:
        for days in range(30, 361, 30):
            cal_rows.append({"test_id": f"{temp} degC, SOC {soc}", "temp_c": temp, "soc": soc, "time_days": days})
    cal = pd.DataFrame(cal_rows)
    cal["capacity_loss"] = predict_calendric(cal, calendric_params) + rng.normal(0, noise, len(cal))

    cyc_rows = []
    # Eight cycling conditions covering heat, cold, C-rate, DoD and the SOC window
    for temp, c_rate, dod, soc in [(25, 1.0, 0.8, 0.5), (40, 1.0, 0.8, 0.5), (10, 0.5, 0.8, 0.6), (15, 1.0, 0.8, 0.5),
                                   (25, 2.0, 0.8, 0.6), (25, 1.0, 0.4, 0.8), (40, 0.5, 1.0, 0.5), (25, 1.0, 0.4, 0.3)]:
        for efc in range(100, 1001, 100):
            # A full cycle charges and discharges at c_rate: about 2 / c_rate hours per equivalent full cycle
            cyc_rows.append({"test_id": f"{temp} degC, {c_rate}C, DoD {dod}, SOC {soc}", "temp_c": temp,
                             "c_rate": c_rate, "dod": dod, "efc": efc, "time_days": efc * 2 / c_rate / 24, "soc": soc})
    cyc = pd.DataFrame(cyc_rows)
    cyc["capacity_loss"] = (predict_cyclic(cyc, cyclic_params) + predict_calendric(cyc, calendric_params)
                            + rng.normal(0, noise, len(cyc)))
    return cal, cyc


if __name__ == "__main__":
    # Synthetic check: make test data from known "true" parameters, fit, and compare.
    # Replace this with your own data, e.g.
    #   results = estimate_parameters("calendar_tests.csv", "cycling_tests.csv")
    true_cal = {**DEFAULT_CALENDRIC_PARAMS, "a": 2.5, "b": 1.3, "c": 0.55, "Ea": 45000.0}
    true_cyc = {**DEFAULT_CYCLIC_PARAMS, "d": 0.4, "e": 0.55, "Ea_high": 28000.0, "Ea_low": 60000.0,
                "k_C": 0.25, "gamma": 0.7, "k_SOC": 1.5}
    calendar_data, cycling_data = make_synthetic_test_data(true_cal, true_cyc)

    results = estimate_parameters(calendar_data, cycling_data)
    print_fit_report(results["calendric"], true_cal)
    print()
    print_fit_report(results["cyclic"], true_cyc)

    plot_fit(results["calendric"], title="Calendric parameter fit (synthetic test data)",
             save_path="calendric_fit.png", show=False)
    plot_fit(results["cyclic"], title="Cyclic parameter fit (synthetic test data)",
             save_path="cyclic_fit.png", show=True)
