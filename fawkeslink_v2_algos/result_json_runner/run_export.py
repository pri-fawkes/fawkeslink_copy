#!/usr/bin/env python3
# Run from this directory: python run_export.py
# Uses ../vehicle_params_soh_rul.xlsx and NASA POWER (internet).

import argparse
import json
import os
import sys

from f01_total_etp import calculate_total_energy_throughput
from f02_equivalent_full_cycles import estimate_number_of_equivalent_full_cycles
from f03_semiempirical_degradation_model import list_vehicles
from forecast_pipeline import PARAMETERS_FILE, forecast_soh, forecast_until_eol
from result_builder import build_result_json


def main():
    parser = argparse.ArgumentParser(description="Export result.json + SoH projection charts from the degradation model.")
    parser.add_argument(
        "--output",
        default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "output", "result.json"),
    )
    parser.add_argument(
        "--plot",
        default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "output", "soh_projections.png"),
        help="Pass '' to skip PNG",
    )
    parser.add_argument(
        "--vehicle",
        default="Ather_450X_2.9kWh",
        help=f"vehicle_model in {os.path.basename(PARAMETERS_FILE)}",
    )
    parser.add_argument("--list-vehicles", action="store_true", help="Print vehicle_model names from the workbook and exit")
    args = parser.parse_args()

    if args.list_vehicles:
        for name in list_vehicles(PARAMETERS_FILE):
            print(name)
        return 0

    lat, lon = 12.9716, 77.5946
    years_in_service = 4.0
    odo_km = 30000.0
    forecast_years = 1.0
    consumption = (21, 33, 29)  # Wh/km: min, max, avg (same as ../f04_example_run.py)
    consumption_wh_per_km = consumption[2]
    soc, c_rate, dod = 0.6, 0.3, 0.9
    cycling_temp_c = 35
    cycling_soc = 0.55
    start_month = 1

    vehicle_model = args.vehicle
    etp = calculate_total_energy_throughput(odo_km, *consumption)
    print("Energy Throughput:", etp)

    chart_model = forecast_soh(
        vehicle_model, lat, lon, years_in_service, odo_km, forecast_years, consumption_wh_per_km,
        soc=soc, c_rate=c_rate, dod=dod, cycling_temp_c=cycling_temp_c, cycling_soc=cycling_soc,
        start_month=start_month,
    )
    efc = estimate_number_of_equivalent_full_cycles(
        odo_km, *consumption, chart_model["nominal_energy"])
    print("Equivalent Full Cycles:", efc)

    eol_model = forecast_until_eol(
        vehicle_model, lat, lon, years_in_service, odo_km, consumption_wh_per_km,
        soc=soc, c_rate=c_rate, dod=dod, cycling_temp_c=cycling_temp_c, cycling_soc=cycling_soc,
        start_month=start_month,
    )

    vehicle = chart_model["vehicle"]
    vehicle_input = {
        "odometer_km": int(odo_km),
        "time_on_road_days": int(round(years_in_service * 365.25)),
        "battery_capacity_kwh": chart_model["nominal_energy"],
        "oem": vehicle.get("manufacturer") or "",
        "make": vehicle.get("model") or "",
        "model": vehicle.get("model") or "",
        "variant": vehicle.get("variant") or "",
        "vehicle_design_life_km": int(vehicle["warranty_km"]) if vehicle.get("warranty_km") else None,
    }

    extras = {
        "energy_throughput_kwh": etp,
        "equivalent_full_cycles": efc,
        "model_inputs": {
            "lat": lat,
            "lon": lon,
            "forecast_years": forecast_years,
            "consumption_wh_per_km": {
                "min": consumption[0],
                "max": consumption[1],
                "avg": consumption[2],
            },
            "consumption_wh_per_km_for_model": consumption_wh_per_km,
            "soc": soc,
            "c_rate": c_rate,
            "dod": dod,
            "cycling_temp_c": cycling_temp_c,
            "cycling_soc": cycling_soc,
            "start_month": start_month,
        },
        "input_parameter_extensions": {
            "consumption_wh_per_km_min": consumption[0],
            "consumption_wh_per_km_max": consumption[1],
            "consumption_wh_per_km_avg": consumption[2],
        },
    }
    payload = build_result_json(eol_model, vehicle_input, chart_model=chart_model, extras=extras)
    payload["input_parameters"]["vehicle_model"] = vehicle_model

    out_path = os.path.abspath(args.output)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
        f.write("\n")

    print(f"Wrote {out_path}")
    print(f"Vehicle: {vehicle_model}, SOH today: {payload['sohc']} %")
    print(f"RUL: {payload['rulKm']} km, {payload['rulYears']} years")

    if args.plot:
        import matplotlib
        matplotlib.use("Agg")
        from plot_soh_projections import plot_soh_projections

        plot_path = os.path.abspath(args.plot)
        os.makedirs(os.path.dirname(plot_path) or ".", exist_ok=True)
        plot_soh_projections(payload, model_result=chart_model, save_path=plot_path, show=False)
        print(f"Wrote {plot_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())