# Example of how to forecast the state of health (SOH) of a vehicle battery with the semiempirical degradation model (f03).
#
# The workflow for a vehicle with a known time in service and mileage:
#   1. History: the model is run from a new battery over the years in service and the mileage so far. This gives the
#      model's own SOH estimate for today and how today's loss splits into calendric and cyclic ageing.
#   2. Today: the estimated SOH is plugged in as start_soh. It can be an estimate from elsewhere (estimated_soh) or,
#      if none is given, the model's own estimate from step 1.
#   3. Forecast: the model continues from that SOH for the given number of years, at the same km per year unless
#      future_km_per_year is given. Three forecasts are made, for the min, avg and max temperature at the place.
#   4. Warranty curve: if the workbook gives the vehicle a warranty (warranty_years and warranty_km), a battery that
#      is driven exactly warranty_km in warranty_years is simulated from new under the same conditions. The curve is
#      the worst case of that simulation: the lowest SOH of the three temperature profiles at every point in time.
# The result is printed and plotted as SOH against time, with the odometer on a second axis (the plot is in f07).
#
# The vehicle is chosen by its vehicle_model name in vehicle_params_soh_rul.xlsx. Its model parameters and its battery
# size (from the variant column) are read from that workbook; empty parameter cells take the defaults of Sheet2 (see
# f03). In the example at the bottom, the place, consumption, cycling temperature, SOC, C-rate and DoD are placeholder
# values and must be replaced with the vehicle's real data.
# Run this file from the project folder so that the imports resolve. It needs internet access for the temperature lookup.

from f00_get_temp_values import get_monthly_temperature
from f01_total_etp import calculate_total_energy_throughput
from f02_equivalent_full_cycles import estimate_number_of_equivalent_full_cycles
from f03_semiempirical_degradation_model import calculate_degradation_profile, load_vehicle
from f07_plot_soh_forecast import plot_soh_forecast

STATS = ("min", "avg", "max")


def forecast_soh(vehicle_model, lat, lon, years_in_service, odo_km, forecast_years, consumption_wh_per_km,
                 soc, c_rate, dod, cycling_temp_c=None, cycling_soc=None, estimated_soh=None,
                 future_km_per_year=None, nominal_energy=None, start_month=1, parameters_file=None):
    # SOH forecast for a vehicle with a known time in service and mileage.
    # vehicle_model         : the vehicle's name in the vehicle_model column of the workbook, e.g. "Ather_450X_2.9kWh"
    # lat, lon              : where the vehicle is kept, decimal degrees
    # years_in_service      : years since the battery entered service
    # odo_km                : odometer today in km
    # forecast_years        : number of years to forecast from today
    # consumption_wh_per_km : average energy consumption in Wh/km (turns km into energy throughput)
    # soc, c_rate, dod      : average SOC (fraction), charge C-rate (1/h) and depth of discharge (fraction)
    # cycling_temp_c        : battery temperature in degC while driving and charging (None: the place's temperature)
    # cycling_soc           : mean SOC of the window the battery is cycled in, fraction, e.g. 0.55 for a vehicle used
    #                         between 10 and 100 % (None: soc is used). Cycling near full charge ages the cell faster
    # estimated_soh         : SOH (%) today from another source. None: use the model's own estimate from the history
    # future_km_per_year    : km per year during the forecast. None: the same as so far (odo_km / years_in_service)
    # nominal_energy        : nominal battery energy in kWh. None: the size in the vehicle's variant (2.9 for "2.9kWh")
    # start_month           : month the battery entered service, 1 = January ... 12 = December
    # parameters_file       : the workbook. None: vehicle_params_soh_rul.xlsx in the project folder
    #
    # Returns a dict:
    #   history   profiles from new to today (as from calculate_degradation_profile)
    #   forecast  profiles from today on; their "cyclic", "calendric" and "total" are the cumulative losses since new.
    #             "start" is today's state for the avg profile, "start_by_profile" today's state for each profile
    #   model_soh the model's own SOH estimate for today (avg temperature profile), start_soh the value used
    #   years_in_service, odo_km, forecast_years, km_per_year, future_km_per_year
    #   vehicle   the vehicle's entry from the workbook (see load_vehicle in f03), nominal_energy the value used
    #   warranty  the warranty curve (see warranty_curve), None if the workbook gives the vehicle no warranty
    vehicle = load_vehicle(vehicle_model, parameters_file)
    cyclic_params, calendric_params = vehicle["cyclic_params"], vehicle["calendric_params"]
    if nominal_energy is None:
        nominal_energy = vehicle["nominal_energy"]
    if nominal_energy is None:
        raise ValueError(f"the variant of {vehicle_model} gives no battery size in kWh; pass nominal_energy")
    monthly_temperature = get_monthly_temperature(lat, lon)
    km_per_year = odo_km / years_in_service
    if future_km_per_year is None:
        future_km_per_year = km_per_year
    common = dict(soc=soc, c_rate=c_rate, dod=dod, nominal_energy=nominal_energy, cycling_temp_c=cycling_temp_c,
                  cycling_soc=cycling_soc,
                  monthly_temperature=monthly_temperature, cyclic_params=cyclic_params,
                  calendric_params=calendric_params)

    # 1. History, from a new battery
    history = calculate_degradation_profile(
        lat, lon, years_in_service, start_month=start_month,
        energy_throughput=odo_km * consumption_wh_per_km / 1000, **common)
    today = history["avg"][-1]

    # 2. Today's SOH, and 3. the forecast, starting in the calendar month after the history ends.
    # With an estimated SOH, all three forecasts start from that one value. With the model's own estimate, each
    # temperature profile carries on from where its own history ended, so the band of the history continues unbroken.
    # In both cases today's loss is split between calendric and cyclic in the ratio the history gives.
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

    # 4. Warranty curve
    warranty = None
    if vehicle["warranty_years"] and vehicle["warranty_km"]:
        warranty = warranty_curve(lat, lon, vehicle["warranty_years"], vehicle["warranty_km"],
                                  consumption_wh_per_km, start_month=start_month, **common)

    return {"history": history, "forecast": forecast, "warranty": warranty, "model_soh": today["soh"], "start_soh": start_soh,
            "soh_is_estimate_from_elsewhere": estimated_soh is not None,
            "years_in_service": years_in_service, "odo_km": odo_km, "forecast_years": forecast_years,
            "km_per_year": km_per_year, "future_km_per_year": future_km_per_year,
            "vehicle": vehicle, "nominal_energy": nominal_energy}


def warranty_curve(lat, lon, warranty_years, warranty_km, consumption_wh_per_km, **profile_options):
    # SOH of a battery that is driven exactly warranty_km in warranty_years, from new, at an even km per year.
    # Worst case: at every point in time the lowest SOH of the min, avg and max temperature profiles (the profile
    # that is worst can change along the curve). profile_options are passed to calculate_degradation_profile
    # (soc, c_rate, dod, nominal_energy, cycling_temp_c, cycling_soc, start_month, parameters ...).
    # Returns a dict: years, km (the warranty terms), end_soh (SOH at the end of the warranty) and curve, a list of
    # monthly rows with years, km, soh and profile (the temperature profile that is worst at that point).
    profiles = calculate_degradation_profile(
        lat, lon, warranty_years, energy_throughput=warranty_km * consumption_wh_per_km / 1000, **profile_options)
    curve = []
    for rows in zip(*(profiles[stat] for stat in STATS)):
        soh, stat = min((r["soh"], stat) for r, stat in zip(rows, STATS))
        years = rows[0]["years"]
        curve.append({"years": years, "km": warranty_km * years / warranty_years, "soh": soh, "profile": stat})
    return {"years": warranty_years, "km": warranty_km, "end_soh": curve[-1]["soh"], "curve": curve}


def print_summary(result):
    # Today's state and the forecast at the end of every year, for the three temperature profiles
    start = result["forecast"]["start"]
    vehicle = result["vehicle"]
    n_default = len(vehicle["from_defaults"])
    n_columns = len(vehicle["cyclic_params"]) + len(vehicle["calendric_params"])
    print(f"Vehicle {vehicle['vehicle_model']}, {result['nominal_energy']:g} kWh. Parameters: "
          + ("all from the vehicle's row" if n_default == 0 else
             f"{n_default} of {n_columns} from the Sheet2 defaults (empty cells in the vehicle's row)"))
    print(f"Today, after {result['years_in_service']:g} years and {result['odo_km']:,.0f} km: SOH {start['soh']:.2f} % "
          f"(calendric {start['calendric']:.2f} %, cyclic {start['cyclic']:.2f} %)")
    model_today = [result["history"][stat][-1]["soh"] for stat in STATS]
    print(f"  Range of the model's estimate for today over the temperature profiles: "
          f"{min(model_today):.2f} to {max(model_today):.2f} %")
    if result["soh_is_estimate_from_elsewhere"]:
        print(f"  The model's own estimate for today is {result['model_soh']:.2f} %")
    warranty = result["warranty"]
    if warranty is None:
        print("No warranty curve: the workbook gives this vehicle no warranty_years and warranty_km")
    else:
        print(f"Warranty curve ({warranty['years']:g} years, {warranty['km']:,.0f} km, worst temperature profile): "
              f"SOH {warranty['end_soh']:.2f} % at the end of the warranty")
        at_today = [r for r in warranty["curve"] if r["years"] <= result["years_in_service"] + 1e-9]
        if at_today and result["years_in_service"] <= warranty["years"] + 1e-9:
            print(f"  Warranty curve today: {at_today[-1]['soh']:.2f} %, the vehicle is "
                  f"{start['soh'] - at_today[-1]['soh']:+.2f} points from it")
    for stat in STATS:
        print(f"--- forecast, {stat} temperature profile ---")
        rows = result["forecast"][stat]
        for r in rows:
            if abs(r["years"] - round(r["years"])) < 1e-9 or r is rows[-1]:
                km = result["odo_km"] + r["years"] * result["future_km_per_year"]
                print(f"In {r['years']:.2f} years ({km:,.0f} km): cyclic {r['cyclic']:.2f} %, "
                      f"calendric {r['calendric']:.2f} %, SOH {r['soh']:.2f} %")


if __name__ == "__main__":
    # Vehicle data
    vehicle_model = "Ather_450X_2.9kWh"  # a name from the vehicle_model column of vehicle_params_soh_rul.xlsx
    lat, lon = 12.9716, 77.5946  # Bengaluru
    years_in_service = 4         # years since the battery entered service
    odo_km = 30000               # odometer today
    estimated_soh = None         # SOH (%) today from the SOH estimate; None uses the model's own estimate
    forecast_years = 4          # how far to predict from today
    consumption = (21, 33, 29)   # Wh/km: min, max, avg

    etp = calculate_total_energy_throughput(odo_km, *consumption)
    print("Energy Throughput:", etp)
    nominal_energy = load_vehicle(vehicle_model)["nominal_energy"]  # kWh, from the variant column
    efc = estimate_number_of_equivalent_full_cycles(odo_km, *consumption, nominal_energy)
    print("Equivalent Full Cycles:", efc)

    result = forecast_soh(
        vehicle_model, lat, lon, years_in_service, odo_km, forecast_years,
        consumption_wh_per_km=consumption[2],
        soc=0.6,
        c_rate=0.3,
        dod=0.9,
        cycling_temp_c=35,
        cycling_soc=0.55,  # charged to 100 % and used down to 10 %
        estimated_soh=estimated_soh,
    )

    print_summary(result)
    plot_soh_forecast(result, title=f"Battery SOH forecast: {vehicle_model} at {lat:.2f}, {lon:.2f}", save_path="degradation_profile.png")
