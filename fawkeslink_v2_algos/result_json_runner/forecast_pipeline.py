# SOH forecast pipeline — aligned with ../f04_example_run.py (workbook, warranty, per-profile forecast).

import os

from f00_get_temp_values import get_monthly_temperature
from f03_semiempirical_degradation_model import calculate_degradation_profile, load_vehicle

STATS = ("min", "avg", "max")

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PARAMETERS_FILE = os.path.join(_ROOT, "vehicle_params_soh_rul.xlsx")
DAYS_PER_YEAR = 365.25
DEFAULT_EOL_SOH_PCT = 70.0


def warranty_curve(lat, lon, warranty_years, warranty_km, consumption_wh_per_km, **profile_options):
    profiles = calculate_degradation_profile(
        lat, lon, warranty_years, energy_throughput=warranty_km * consumption_wh_per_km / 1000, **profile_options)
    curve = []
    for rows in zip(*(profiles[stat] for stat in STATS)):
        soh, stat = min((r["soh"], stat) for r, stat in zip(rows, STATS))
        years = rows[0]["years"]
        curve.append({"years": years, "km": warranty_km * years / warranty_years, "soh": soh, "profile": stat})
    return {"years": warranty_years, "km": warranty_km, "end_soh": curve[-1]["soh"], "curve": curve}


def forecast_soh(vehicle_model, lat, lon, years_in_service, odo_km, forecast_years, consumption_wh_per_km,
                   soc, c_rate, dod, cycling_temp_c=None, cycling_soc=None, estimated_soh=None,
                   future_km_per_year=None, nominal_energy=None, start_month=1, parameters_file=None):
    vehicle = load_vehicle(vehicle_model, parameters_file or PARAMETERS_FILE)
    cyclic_params, calendric_params = vehicle["cyclic_params"], vehicle["calendric_params"]
    if nominal_energy is None:
        nominal_energy = vehicle["nominal_energy"]
    if nominal_energy is None:
        raise ValueError(f"the variant of {vehicle_model} gives no battery size in kWh; pass nominal_energy")
    monthly_temperature = get_monthly_temperature(lat, lon)
    if years_in_service <= 0:
        raise ValueError("years_in_service must be positive")
    km_per_year = odo_km / years_in_service
    if future_km_per_year is None:
        future_km_per_year = km_per_year
    common = dict(soc=soc, c_rate=c_rate, dod=dod, nominal_energy=nominal_energy, cycling_temp_c=cycling_temp_c,
                  cycling_soc=cycling_soc,
                  monthly_temperature=monthly_temperature, cyclic_params=cyclic_params,
                  calendric_params=calendric_params)

    history = calculate_degradation_profile(
        lat, lon, years_in_service, start_month=start_month,
        energy_throughput=odo_km * consumption_wh_per_km / 1000, **common)
    today = history["avg"][-1]
    forecast_start_month = (start_month - 1 + round(years_in_service * 12)) % 12 + 1

    def run_forecast(history_end):
        soh_today = history_end["soh"] if estimated_soh is None else estimated_soh
        share = history_end["calendric"] / history_end["total"] if history_end["total"] > 0 else None
        return calculate_degradation_profile(
            lat, lon, forecast_years, start_month=forecast_start_month, start_soh=soh_today,
            start_calendric_share=share,
            energy_throughput=future_km_per_year * forecast_years * consumption_wh_per_km / 1000, **common)

    if estimated_soh is None:
        runs = {stat: run_forecast(history[stat][-1]) for stat in STATS}
    else:
        runs = dict.fromkeys(STATS, run_forecast(today))
    forecast = {stat: runs[stat][stat] for stat in STATS}
    forecast["start"] = runs["avg"]["start"]
    forecast["start_by_profile"] = {stat: runs[stat]["start"] for stat in STATS}
    start_soh = forecast["start"]["soh"]

    warranty = None
    if vehicle["warranty_years"] and vehicle["warranty_km"]:
        warranty = warranty_curve(lat, lon, vehicle["warranty_years"], vehicle["warranty_km"],
                                  consumption_wh_per_km, start_month=start_month, **common)

    return {
        "history": history, "forecast": forecast, "warranty": warranty, "model_soh": today["soh"],
        "start_soh": start_soh, "soh_is_estimate_from_elsewhere": estimated_soh is not None,
        "years_in_service": years_in_service, "odo_km": odo_km, "forecast_years": forecast_years,
        "km_per_year": km_per_year, "future_km_per_year": future_km_per_year,
        "vehicle": vehicle, "nominal_energy": nominal_energy, "lat": lat, "lon": lon,
    }


def forecast_until_eol(vehicle_model, lat, lon, years_in_service, odo_km, consumption_wh_per_km,
                       soc, c_rate, dod, cycling_temp_c=None, cycling_soc=None, estimated_soh=None,
                       future_km_per_year=None, nominal_energy=None, start_month=1,
                       eol_soh_pct=DEFAULT_EOL_SOH_PCT, max_forecast_years=30.0, parameters_file=None):
    """Long forecast for RUL; extends per temperature profile like f04."""
    base = forecast_soh(vehicle_model, lat, lon, years_in_service, odo_km, 1.0, consumption_wh_per_km,
                        soc, c_rate, dod, cycling_temp_c=cycling_temp_c, cycling_soc=cycling_soc,
                        estimated_soh=estimated_soh, future_km_per_year=future_km_per_year,
                        nominal_energy=nominal_energy, start_month=start_month, parameters_file=parameters_file)
    vehicle = base["vehicle"]
    nominal_energy = base["nominal_energy"]
    monthly_temperature = get_monthly_temperature(lat, lon)
    common = dict(soc=soc, c_rate=c_rate, dod=dod, nominal_energy=nominal_energy,
                  cycling_temp_c=cycling_temp_c, cycling_soc=cycling_soc,
                  monthly_temperature=monthly_temperature,
                  cyclic_params=vehicle["cyclic_params"], calendric_params=vehicle["calendric_params"])
    km_future = base["future_km_per_year"]
    forecast_start_month = (start_month - 1 + round(years_in_service * 12)) % 12 + 1

    profile_rows = {stat: list(base["forecast"][stat]) for stat in STATS}
    ends = {stat: (base["history"][stat][-1] if estimated_soh is None else base["forecast"]["start_by_profile"][stat])
            for stat in STATS}

    elapsed = base["forecast_years"]
    chunk_years = 1.0
    month = forecast_start_month
    while elapsed < max_forecast_years and profile_rows["avg"][-1]["soh"] > eol_soh_pct:
        chunk_energy = km_future * chunk_years * consumption_wh_per_km / 1000
        for stat in STATS:
            soh_today = ends[stat]["soh"] if estimated_soh is None else estimated_soh
            share = ends[stat]["calendric"] / ends[stat]["total"] if ends[stat].get("total", 0) > 0 else None
            run = calculate_degradation_profile(
                lat, lon, chunk_years, start_month=month, start_soh=soh_today, start_calendric_share=share,
                energy_throughput=chunk_energy, **common)
            new_rows = run[stat]
            t0 = profile_rows[stat][-1]["years"]
            for r in new_rows:
                y = t0 + r["years"]
                if profile_rows[stat] and abs(y - profile_rows[stat][-1]["years"]) < 1e-9:
                    continue
                profile_rows[stat].append({**r, "years": y})
            ends[stat] = profile_rows[stat][-1]
        elapsed += chunk_years
        month = (month - 1 + round(chunk_years * 12)) % 12 + 1

    forecast = {stat: profile_rows[stat] for stat in STATS}
    forecast["start"] = base["forecast"]["start"]
    forecast["start_by_profile"] = base["forecast"]["start_by_profile"]
    forecast_years = profile_rows["avg"][-1]["years"] if profile_rows["avg"] else 0.0

    out = {k: v for k, v in base.items() if k not in ("forecast", "forecast_years", "warranty")}
    out["forecast"] = forecast
    out["forecast_years"] = forecast_years
    out["warranty"] = base["warranty"]
    out["eol_soh_pct"] = eol_soh_pct
    return out


def build_f07_series(model_result):
    """Same series as ../f07_plot_soh_forecast.py (history + forecast bands, optional warranty)."""
    t0 = model_result["years_in_service"]
    horizon = model_result["forecast_years"]
    history = model_result["history"]
    forecast = model_result["forecast"]
    start = forecast["start"]
    starts = forecast.get("start_by_profile", dict.fromkeys(STATS, start))
    odo = model_result["odo_km"]
    km_hist = model_result["km_per_year"]
    km_future = model_result["future_km_per_year"]

    x_hist_y = [0.0] + [r["years"] for r in history["avg"]]
    soh_hist = {stat: [100.0] + [r["soh"] for r in history[stat]] for stat in STATS}
    history_band_low = [min(v) for v in zip(*soh_hist.values())]
    history_band_high = [max(v) for v in zip(*soh_hist.values())]
    history_km = [0.0] + [r["years"] * km_hist for r in history["avg"]]

    x_fc_y = [t0] + [t0 + r["years"] for r in forecast["avg"]]
    forecast_km = [odo] + [odo + r["years"] * km_future for r in forecast["avg"]]
    soh_fc = {stat: [starts[stat]["soh"]] + [r["soh"] for r in forecast[stat]] for stat in STATS}
    band_low = [min(v) for v in zip(*soh_fc.values())]
    band_high = [max(v) for v in zip(*soh_fc.values())]

    warranty = model_result.get("warranty")
    warranty_years = warranty_km = warranty_soh = None
    if warranty:
        rows = [r for r in warranty["curve"] if r["years"] <= t0 + horizon + 1e-9]
        warranty_years = [0.0] + [r["years"] for r in rows]
        warranty_km = [0.0] + [r["km"] for r in rows]
        warranty_soh = [100.0] + [r["soh"] for r in rows]

    return {
        "years_in_service": t0,
        "forecast_years_horizon": horizon,
        "odo_km": odo,
        "today_soh": start["soh"],
        "history_years": x_hist_y,
        "history_km": history_km,
        "history_soh_avg": soh_hist["avg"],
        "history_band_low": history_band_low,
        "history_band_high": history_band_high,
        "forecast_years": x_fc_y,
        "forecast_km": forecast_km,
        "forecast_soh_min": soh_fc["min"],
        "forecast_soh_avg": soh_fc["avg"],
        "forecast_soh_max": soh_fc["max"],
        "forecast_band_low": band_low,
        "forecast_band_high": band_high,
        "warranty_years": warranty_years,
        "warranty_km": warranty_km,
        "warranty_soh": warranty_soh,
    }


def unified_timelines(model_result):
    y0 = model_result["years_in_service"]
    odo0 = model_result["odo_km"]
    km_hist = model_result["km_per_year"]
    km_future = model_result["future_km_per_year"]
    time0_days = y0 * DAYS_PER_YEAR

    series = {}
    for stat in STATS:
        points = []
        for r in model_result["history"][stat]:
            points.append({
                "years": r["years"], "days": r["years"] * DAYS_PER_YEAR,
                "km": r["years"] * km_hist, "soh": r["soh"],
            })
        fc = model_result["forecast"][stat]
        for r in fc:
            yrs = y0 + r["years"]
            points.append({
                "years": yrs, "days": yrs * DAYS_PER_YEAR,
                "km": odo0 + r["years"] * km_future, "soh": r["soh"],
            })
        points.sort(key=lambda p: p["years"])
        series[stat] = points
    return series