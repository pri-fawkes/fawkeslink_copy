# Build a result.json-shaped document from the degradation model (no rangePrediction).

from datetime import datetime, timezone, timedelta

from forecast_pipeline import DEFAULT_EOL_SOH_PCT, DAYS_PER_YEAR, build_f07_series, unified_timelines

IST = timezone(timedelta(hours=5, minutes=30))


def _time_shift_days(model_result, time_on_road_days):
    """Map model timeline (days since new) to API time_on_road_days at 'today'."""
    if time_on_road_days is None:
        return 0.0
    model_today = model_result["years_in_service"] * DAYS_PER_YEAR
    return time_on_road_days - model_today


def _interp_forward_at_soh(points, target_soh, axis_key, axis_floor):
    """SOH crossing on the forward timeline (axis at or beyond today's odometer / days)."""
    ahead = [p for p in points if p[axis_key] >= axis_floor - 1e-9]
    if not ahead:
        return points[-1]["days"], points[-1]["km"]
    if target_soh >= ahead[0]["soh"]:
        return ahead[0]["days"], ahead[0][axis_key]
    for i in range(len(ahead) - 1):
        a, b = ahead[i], ahead[i + 1]
        if a["soh"] >= target_soh >= b["soh"]:
            if abs(a["soh"] - b["soh"]) < 1e-12:
                return b["days"], b[axis_key]
            t = (a["soh"] - target_soh) / (a["soh"] - b["soh"])
            days = a["days"] + t * (b["days"] - a["days"])
            axis = a[axis_key] + t * (b[axis_key] - a[axis_key])
            return days, axis
    last = ahead[-1]
    return last["days"], last[axis_key]


def _interp_axis_at_soh(points, target_soh):
    """Linear interpolation of days or km when SOH falls to target_soh (%)."""
    if target_soh >= points[0]["soh"]:
        return points[0]["days"], points[0]["km"]
    if target_soh <= points[-1]["soh"]:
        return points[-1]["days"], points[-1]["km"]
    for i in range(len(points) - 1):
        a, b = points[i], points[i + 1]
        if a["soh"] >= target_soh >= b["soh"]:
            if abs(a["soh"] - b["soh"]) < 1e-12:
                return b["days"], b["km"]
            t = (a["soh"] - target_soh) / (a["soh"] - b["soh"])
            days = a["days"] + t * (b["days"] - a["days"])
            km = a["km"] + t * (b["km"] - a["km"])
            return days, km
    return points[-1]["days"], points[-1]["km"]


def _soh_fraction_levels(start_soh_pct, eol_soh_pct=DEFAULT_EOL_SOH_PCT, step_pct=1.0):
    top = min(100.0, start_soh_pct)
    levels = []
    s = top
    while s >= eol_soh_pct - 1e-9:
        levels.append(s / 100.0)
        s -= step_pct
    if levels[-1] > eol_soh_pct / 100.0 + 1e-9:
        levels.append(eol_soh_pct / 100.0)
    return levels


def build_visualization_data(chart_model, eol_soh_pct=DEFAULT_EOL_SOH_PCT):
    """
    Same SOH curves as degradation_profile.png (f07), split for API consumers:
      soh_vs_odometer       — x in km
      soh_vs_time_on_road   — x in years in service (matches f07 bottom axis)
    """
    s = build_f07_series(chart_model)
    threshold = eol_soh_pct / 100.0
    shared = {
        "history_soh_avg_pct": s["history_soh_avg"],
        "history_band_low_pct": s["history_band_low"],
        "history_band_high_pct": s["history_band_high"],
        "forecast_soh_min_pct": s["forecast_soh_min"],
        "forecast_soh_avg_pct": s["forecast_soh_avg"],
        "forecast_soh_max_pct": s["forecast_soh_max"],
        "forecast_band_low_pct": s["forecast_band_low"],
        "forecast_band_high_pct": s["forecast_band_high"],
        "today_soh_pct": s["today_soh"],
        "threshold": threshold,
    }
    warranty_block = None
    if s.get("warranty_soh"):
        warranty_block = {
            "x_years": s["warranty_years"],
            "x_km": s["warranty_km"],
            "soh_pct": s["warranty_soh"],
        }
    viz = {
        "soh_vs_odometer": {
            **shared,
            "history_x_km": s["history_km"],
            "forecast_x_km": s["forecast_km"],
            "today_x_km": s["odo_km"],
        },
        "soh_vs_time_on_road": {
            **shared,
            "history_x_years": s["history_years"],
            "forecast_x_years": s["forecast_years"],
            "today_x_years": s["years_in_service"],
        },
    }
    if warranty_block:
        viz["warranty_curve"] = warranty_block
    return viz


def _eol_from_timelines(timelines, model_result, odo_km, time_on_road_days, eol_soh_pct):
    _, km_avg = _interp_axis_at_soh(timelines["avg"], eol_soh_pct)
    _, km_min = _interp_axis_at_soh(timelines["min"], eol_soh_pct)
    _, km_max = _interp_axis_at_soh(timelines["max"], eol_soh_pct)
    days_avg, _ = _interp_axis_at_soh(timelines["avg"], eol_soh_pct)
    days_min, _ = _interp_axis_at_soh(timelines["min"], eol_soh_pct)
    days_max, _ = _interp_axis_at_soh(timelines["max"], eol_soh_pct)

    shift = _time_shift_days(model_result, time_on_road_days)
    days_avg += shift
    days_min += shift
    days_max += shift

    today_days = time_on_road_days if time_on_road_days is not None else model_result["years_in_service"] * DAYS_PER_YEAR

    return {
        "eol_odometer_range_km": {
            "lower_bound": int(round(km_max)),
            "average": int(round(km_avg)),
            "upper_bound": int(round(km_min)),
        },
        "eol_time_range_days": {
            "lower_bound": int(round(days_max)),
            "average": int(round(days_avg)),
            "upper_bound": int(round(days_min)),
        },
        "rul_km_remaining": max(0, int(round(km_avg - odo_km))),
        "rul_time_remaining_days": max(0, int(round(days_avg - today_days))),
    }


def build_result_json(model_result, vehicle_input, chart_model=None, extras=None):
    """
    vehicle_input: odometer_km, time_on_road_days, battery_capacity_kwh, optional vehicle metadata fields.
    model_result: long forecast to EOL for RUL / soh_analysis (forecast_until_eol).
    chart_model: forecast_soh with the display horizon (same as f04 / degradation_profile); defaults to model_result.
    extras: optional stubs for valuation, test_session_info, telemetry zeros, etc.
    """
    extras = extras or {}
    chart_model = chart_model or model_result
    eol_soh = model_result.get("eol_soh_pct", DEFAULT_EOL_SOH_PCT)
    timelines = unified_timelines(model_result)
    start = chart_model["forecast"]["start"]
    sohc = round(start["soh"], 1)
    cap = vehicle_input["battery_capacity_kwh"]
    residual = round(cap * start["soh"] / 100.0, 4)

    time_days = vehicle_input.get("time_on_road_days")
    if time_days is None:
        time_days = int(round(model_result["years_in_service"] * DAYS_PER_YEAR))

    eol = _eol_from_timelines(timelines, model_result, model_result["odo_km"], time_days, eol_soh)
    rul_years = round(eol["rul_time_remaining_days"] / DAYS_PER_YEAR, 1)

    viz = build_visualization_data(chart_model, eol_soh)

    design_km = vehicle_input.get("vehicle_design_life_km") or extras.get("vehicle_design_life_km")
    bench_odo = bench_time = None
    if design_km and design_km > 0:
        bench_odo = round(100.0 * eol["eol_odometer_range_km"]["average"] / design_km, 1)
    design_days = vehicle_input.get("vehicle_design_life_days")
    if design_days and design_days > 0:
        bench_time = round(100.0 * eol["eol_time_range_days"]["average"] / design_days, 1)

    now = datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST")

    payload = {
        "testSessionId": extras.get("testSessionId", ""),
        "sohc": sohc,
        "rulKm": eol["rul_km_remaining"],
        "rulYears": rul_years,
        "avgVoltage": extras.get("avgVoltage", 0),
        "avgCurrent": extras.get("avgCurrent", 0),
        "minVoltage": extras.get("minVoltage", 0),
        "maxVoltage": extras.get("maxVoltage", 0),
        "dataPoints": extras.get("dataPoints", 0),
        "analysisTimestamp": now,
        "input_parameters": {
            "odometer_km": vehicle_input["odometer_km"],
            "time_on_road_days": time_days,
            "time_years": round(time_days / DAYS_PER_YEAR, 4),
            "oem": vehicle_input.get("oem", ""),
            "make": vehicle_input.get("make", ""),
            "model": vehicle_input.get("model", ""),
            "variant": vehicle_input.get("variant", ""),
            "vin": vehicle_input.get("vin", ""),
            "registration": vehicle_input.get("registration", ""),
            "purchase_year": vehicle_input.get("purchase_year"),
            "battery_capacity_kwh": cap,
            **(extras.get("input_parameter_extensions") or {}),
        },
        "soh_analysis": {
            "sohc_pct": sohc,
            "sohr_pct": extras.get("sohr_pct", sohc),
            "nameplate_capacity_kwh": cap,
            "residual_capacity_kwh": residual,
            **eol,
            "rul_time_remaining_years": rul_years,
            "benchmarking_pct_odo": bench_odo if bench_odo is not None else extras.get("benchmarking_pct_odo", 0),
            "benchmarking_pct_time": bench_time if bench_time is not None else extras.get("benchmarking_pct_time", 0),
        },
        "visualization_data": viz,
    }

    for section in ("battery_valuation", "vehicle_valuation", "test_session_info", "model_inputs",
                    "energy_throughput_kwh", "equivalent_full_cycles"):
        if section in extras:
            payload[section] = extras[section]

    return payload