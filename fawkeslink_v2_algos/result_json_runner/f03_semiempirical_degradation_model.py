# For now, we can implement this semiempirical degradation model to understand the degradation of a vehicle's battery over time
# The degradation will be classified into calendric and cyclic components
# 1) Calendric degradation will be dependent on State of Charge, battery temperature and time.
# 2) Cyclic degradation will be dependent on the number of depth of discharge, the battery temperature, C-rate and energy throughput

# This model basically derives from the Fawkes cell model but it states assumptions and estimates as explicit factors for calendric and cyclic degradation.

import math
import os
import re

from f00_get_temp_values import MONTHS, get_monthly_temperature

# ---------------------------------------------------------------------------
# Parameters
# ---------------------------------------------------------------------------
# The model's parameters are read from an Excel workbook, not written in this module: PARAMETERS_FILE,
# vehicle_params_soh_rul.xlsx in the project folder.
#   Sheet1  one row per vehicle. The columns manufacturer, model, variant and vehicle_model identify the vehicle; the
#           columns cyclic_... and calendric_... hold its parameters. The variant is the battery size, e.g. "2.9kWh".
#           warranty_years and warranty_km are the battery warranty (may be empty; they have no default).
#   Sheet2  for each parameter column of Sheet1: the name used in this code ("Code parameter") and a "Default value".
# An empty parameter cell of a vehicle takes the default value of Sheet2, parameter by parameter.
# DEFAULT_CYCLIC_PARAMS and DEFAULT_CALENDRIC_PARAMS are the Sheet2 defaults (generic literature values); they are
# read when this module is imported. To use a vehicle's parameters:
#   vehicle = load_vehicle("Ather_450X_2.9kWh")
#   calculate_degradation_profile(..., nominal_energy=vehicle["nominal_energy"],
#                                 cyclic_params=vehicle["cyclic_params"], calendric_params=vehicle["calendric_params"])
# The workbook is read each time load_vehicle or load_parameters is called, so close and save it in Excel first.
#
# Keys of "cyclic_params" (the "Code parameter" names of the cyclic_... columns):
#   d       : %, scale factor: the cyclic loss after one equivalent full cycle (ETP = E_nom) at reference conditions.
#             The default 0.866 = 30 / sqrt(1200): 30 % cyclic loss after 1200 equivalent full cycles
#   e       : throughput exponent (0.5 - 0.55 in the literature)
#   T_ref   : K, reference temperature (298.15 K = 25 degC)
#   C_ref   : 1/h, reference C-rate
#   DoD_ref : fraction, reference depth of discharge
#   Ea_high : J/mol, activation energy above T_ref, where SEI growth dominates (Wang 2011, LFP: 31700; 20 - 50 kJ/mol
#             across chemistries)
#   Ea_low  : J/mol, activation energy below T_ref at C_ref, where lithium plating dominates (Waldmann 2014: 55500);
#             scaled by C / C_ref
#   k_C     : per unit C-rate (0.15 = 370.3 / (R * 298 K) from Wang 2011)
#   gamma   : DoD exponent beyond throughput (NMC: 0.3 - 1.0, LFP: ~0 below 80 % DoD)
#   k_SOC   : sensitivity to the mean SOC of the cycling window. 0 switches the term off (the generic default);
#             fitted for the LG M50T, where cycling near full charge ages the cell faster
#   SOC_ref : fraction, reference mean SOC of the cycling window

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PARAMETERS_FILE = os.path.join(_REPO_ROOT, "vehicle_params_soh_rul.xlsx")
VEHICLE_SHEET = "Sheet1"
MAPPING_SHEET = "Sheet2"

CYCLIC_KEYS = ("d", "e", "T_ref", "C_ref", "DoD_ref", "Ea_high", "Ea_low", "k_C", "gamma", "k_SOC", "SOC_ref")
CALENDRIC_KEYS = ("a", "b", "c", "T_ref", "SOC_ref", "Ea")

def _number(value, where):
    # A parameter cell as a float; None for an empty cell
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{where}: {value!r} is not a number") from None

def _read_mapping(workbook, path):
    # Sheet2 -> {column name: (section, code parameter, default value)}, section is "cyclic" or "calendric"
    rows = workbook[MAPPING_SHEET].iter_rows(values_only=True)
    header = [str(h).strip() if h is not None else "" for h in next(rows)]
    try:
        i_col, i_code, i_default = (header.index(h) for h in ("Column name", "Code parameter", "Default value"))
    except ValueError:
        raise ValueError(f"{path}: {MAPPING_SHEET} needs the columns Column name, Code parameter and Default value") from None
    mapping = {}
    for row in rows:
        if row[i_col] is None:
            continue
        column = str(row[i_col]).strip()
        section = column.split("_", 1)[0]
        if section not in ("cyclic", "calendric"):
            raise ValueError(f"{path}: {MAPPING_SHEET} column name {column!r} must start with cyclic_ or calendric_")
        default = _number(row[i_default], f"{path}: default value of {column}")
        if default is None:
            raise ValueError(f"{path}: {MAPPING_SHEET} has no default value for {column}")
        mapping[column] = (section, str(row[i_code]).strip(), default)
    for section, keys in (("cyclic", CYCLIC_KEYS), ("calendric", CALENDRIC_KEYS)):
        present = {code for sec, code, _ in mapping.values() if sec == section}
        missing = [k for k in keys if k not in present]
        if missing:
            raise ValueError(f"{path}: {MAPPING_SHEET} has no {section} parameter(s) {', '.join(missing)}")
    return mapping

def _parameter_sets(mapping, values=None):
    # (cyclic_params, calendric_params) from the defaults, overridden by the non-empty values {column name: number}
    sets = {"cyclic": {}, "calendric": {}}
    for column, (section, code, default) in mapping.items():
        value = None if values is None else values.get(column)
        sets[section][code] = default if value is None else value
    return {k: sets["cyclic"][k] for k in CYCLIC_KEYS}, {k: sets["calendric"][k] for k in CALENDRIC_KEYS}

def list_vehicles(path=None):
    # The vehicle_model names in the workbook, in the order of the sheet
    return [v["vehicle_model"] for v in _read_vehicles(PARAMETERS_FILE if path is None else path)[1]]

def _read_vehicles(path):
    # Returns (mapping, list of the vehicle rows as {column name: cell value})
    import openpyxl  # imported here so that the pure model functions work without it

    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        mapping = _read_mapping(workbook, path)
        rows = workbook[VEHICLE_SHEET].iter_rows(values_only=True)
        header = [str(h).strip() if h is not None else "" for h in next(rows)]
        if "vehicle_model" not in header:
            raise ValueError(f"{path}: {VEHICLE_SHEET} has no vehicle_model column")
        vehicles = [dict(zip(header, row)) for row in rows if row[header.index("vehicle_model")] is not None]
    finally:
        workbook.close()
    return mapping, vehicles

def load_vehicle(vehicle_model, path=None):
    # Reads one vehicle from the workbook. vehicle_model is the name in the vehicle_model column, e.g.
    # "Ather_450X_2.9kWh". path defaults to PARAMETERS_FILE.
    # Returns a dict:
    #   vehicle_model, manufacturer, model, variant
    #   nominal_energy    kWh, the number in the variant (e.g. 2.9 for "2.9kWh"); None if the variant has no number
    #   cyclic_params, calendric_params   the parameter dicts for the model functions
    #   from_defaults     the parameter columns that were empty and so took the Sheet2 default
    #   warranty_years, warranty_km   the battery warranty from the columns of the same names; None for an empty cell
    path = PARAMETERS_FILE if path is None else path
    mapping, vehicles = _read_vehicles(path)
    wanted = str(vehicle_model).strip()
    matches = [v for v in vehicles if str(v["vehicle_model"]).strip() == wanted]
    if not matches:
        names = ", ".join(str(v["vehicle_model"]) for v in vehicles)
        raise ValueError(f"vehicle_model {wanted!r} is not in {path}. Available: {names}")
    if len(matches) > 1:
        raise ValueError(f"vehicle_model {wanted!r} appears {len(matches)} times in {path}")
    row = matches[0]
    values = {column: _number(row.get(column), f"{path}: {wanted}, {column}") for column in mapping}
    cyclic_params, calendric_params = _parameter_sets(mapping, values)
    size = re.search(r"(\d+(?:\.\d+)?)\s*kWh", str(row.get("variant") or ""), re.IGNORECASE)
    return {
        "vehicle_model": wanted,
        "manufacturer": row.get("manufacturer"),
        "model": row.get("model"),
        "variant": row.get("variant"),
        "nominal_energy": float(size.group(1)) if size else None,
        "cyclic_params": cyclic_params,
        "calendric_params": calendric_params,
        "from_defaults": [column for column, value in values.items() if value is None],
        "warranty_years": _number(row.get("warranty_years"), f"{path}: {wanted}, warranty_years"),
        "warranty_km": _number(row.get("warranty_km"), f"{path}: {wanted}, warranty_km"),
    }

def load_parameters(vehicle_model=None, path=None):
    # Returns (cyclic_params, calendric_params) as two dicts of floats: the parameters of a vehicle, or the
    # Sheet2 defaults when vehicle_model is None. path defaults to PARAMETERS_FILE.
    if vehicle_model is not None:
        vehicle = load_vehicle(vehicle_model, path)
        return vehicle["cyclic_params"], vehicle["calendric_params"]
    mapping, _ = _read_vehicles(PARAMETERS_FILE if path is None else path)
    return _parameter_sets(mapping)

DEFAULT_CYCLIC_PARAMS, DEFAULT_CALENDRIC_PARAMS = load_parameters()

# ---------------------------------------------------------------------------
# Cyclic degradation
# ---------------------------------------------------------------------------
# Like with the FawkesLink model, the cyclic degradation has the same number of contributing factors. 
# There are 5 parts to the cyclic degradation model: temperature stress, C-rate stress, DoD stress, SOC stress, and energy throughput.
#
# Q_loss_cyc [%] = d * S_T(T) * S_C(C) * S_DoD(DoD) * S_SOC(SOC) * (ETP / E_nom)^e
# d = Scale factor for the cyclic degradation, typically calibrated to match observed capacity loss at a reference energy throughput (e.g., ETP = 2000 * E_nom)
# S_T = Temperature stress factor - two-branch Arrhenius temperature stress (SEI growth above T_ref, lithium plating below T_ref), = 1 at T_ref
#       The cold branch interacts with the charge C-rate: its activation energy is Ea_low * (C / C_ref), because
#       lithium plating needs both a cold battery and a high charging current. Slow charging in the cold is
#       nearly harmless, fast charging in the cold is very damaging
# S_C = C-rate stress factor - exponential C-rate stress, = 1 at C_ref (use the charging C-rate for EVs, fast charging dominates)
# S_DoD = Depth-of-discharge stress factor -power-law depth-of-discharge stress, = 1 at DoD_ref. The exponent gamma is the DoD effect beyond what
#         the energy throughput already counts (throughput is already linear in DoD), so gamma = beta - 1 for a Wohler law N ~ DoD^-beta
# S_SOC = Cycling-SOC stress factor - exponential stress exp(k_SOC * (SOC - SOC_ref)) in the mean SOC of the cycling window, = 1 at SOC_ref.
#         Two cells cycled over the same DoD age differently depending on where the window sits: 85-100 % is harder on the cell than 70-85 %
#         (high cathode potential, lithium plating at the end of charge). The mean SOC of a window is its middle, e.g. 0.55 for 10-100 %

# ETP   : total energy throughput in kWh
# E_nom : nominal usable battery energy in kWh. 

R_GAS = 8.314  # J/(mol K)


def temperature_stress(temp_c, c_rate, params=DEFAULT_CYCLIC_PARAMS):
    # temp_c is the battery temperature in degC, c_rate is the charge C-rate in 1/h
    # Above T_ref the stress depends on temperature only. Below T_ref it also depends on the charge C-rate.
    # Illustration (default parameters):
    #   35 degC, any C-rate -> 1.51
    #   10 degC, 0.2C -> 1.27
    #   10 degC, 1.0C -> 3.27
    #   10 degC, 2.0C -> 10.72
    if c_rate < 0:
        raise ValueError("c_rate must be non-negative")
    temp_k = temp_c + 273.15
    inv_diff = 1 / temp_k - 1 / params["T_ref"]
    if temp_k >= params["T_ref"]:
        return math.exp(-params["Ea_high"] / R_GAS * inv_diff)
    ea_low = params["Ea_low"] * c_rate / params["C_ref"]
    return math.exp(ea_low / R_GAS * inv_diff)

def c_rate_stress(c_rate, params=DEFAULT_CYCLIC_PARAMS):
    # c_rate is the charge C-rate in 1/h (e.g. 1.5 for 1.5C)
    return math.exp(params["k_C"] * (c_rate - params["C_ref"]))

def dod_stress(dod, params=DEFAULT_CYCLIC_PARAMS):
    # dod is a fraction between 0 and 1 (e.g. 0.7 for 70 %)
    if not 0 < dod <= 1:
        raise ValueError("dod must be a fraction in (0, 1]")
    return (dod / params["DoD_ref"]) ** params["gamma"]

def cycling_soc_stress(soc, params=DEFAULT_CYCLIC_PARAMS):
    # soc is the mean SOC of the cycling window as a fraction (e.g. 0.925 for cycling between 85 and 100 %)
    # Illustration (k_SOC = 3.5, SOC_ref = 0.5): 0.5 -> 1.0, 0.775 -> 2.62, 0.925 -> 4.43
    if not 0 <= soc <= 1:
        raise ValueError("soc must be a fraction in [0, 1]")
    return math.exp(params["k_SOC"] * (soc - params["SOC_ref"]))

def cyclic_stress(temp_c, c_rate, dod, soc=None, params=DEFAULT_CYCLIC_PARAMS):
    # Combined multiplicative stress factor S_T * S_C * S_DoD * S_SOC (= 1 at reference conditions)
    # soc is the mean SOC of the cycling window; if it is None the SOC stress is left out (factor 1)
    stress = temperature_stress(temp_c, c_rate, params) * c_rate_stress(c_rate, params) * dod_stress(dod, params)
    return stress if soc is None else stress * cycling_soc_stress(soc, params)

def calculate_cyclic_degradation(energy_throughput, temp_c, c_rate, dod, nominal_energy, soc=None, params=DEFAULT_CYCLIC_PARAMS):
    # Cyclic capacity loss (%) for a constant operating condition
    # soc is the mean SOC of the cycling window as a fraction; if it is None the SOC stress is left out
    # energy_throughput is the total energy throughput in kWh (e.g. the avg_energy from f01)
    # nominal_energy is the nominal battery energy in kWh (50 kWh by default, the same assumption as in f02)
    # Illustration (default parameters, 50 kWh battery):
    #   energy_throughput = 742.5,  temp_c = 25, c_rate = 1.0, dod = 0.8 -> 1.72 %
    #   energy_throughput = 742.5,  temp_c = 35, c_rate = 1.5, dod = 0.7 -> 2.63 %
    #   energy_throughput = 100000, temp_c = 35, c_rate = 1.5, dod = 0.7 -> 30.54 %
    if energy_throughput < 0:
        raise ValueError("energy_throughput must be non-negative")
    if nominal_energy <= 0:
        raise ValueError("nominal_energy must be positive")
    return params["d"] * cyclic_stress(temp_c, c_rate, dod, soc, params) * (energy_throughput / nominal_energy) ** params["e"]

# ---------------------------------------------------------------------------
# Calendric degradation
# ---------------------------------------------------------------------------
# Q_loss_cal [%] = a * S_T_cal(T) * S_SOC(SOC) * t^c
#
# S_T_cal : Arrhenius temperature stress, = 1 at T_ref. Unlike the cyclic term it has a single branch: there is no
#           lithium plating at rest, so a colder battery always ages more slowly on the shelf
# S_SOC   : exponential state-of-charge stress exp(b * (SOC - SOC_ref)), = 1 at SOC_ref. A higher SOC means a lower
#           anode potential, which speeds up SEI growth
# t       : time in years (the functions take days and convert)
#

DAYS_PER_YEAR = 365.25

# The calendric parameters are read from the workbook (see load_vehicle above). Keys of "calendric_params":
#   a       : %/year^c, calendric loss after 1 year at reference conditions
#   b       : SOC sensitivity: with b = 1, 100 % SOC ages exp(0.5) = 1.65 times faster than 50 % SOC
#   c       : time exponent (0.5 for diffusion-limited SEI growth, up to 0.75 in Schmalstieg 2014)
#   T_ref   : K, reference temperature
#   SOC_ref : fraction, reference SOC
#   Ea      : J/mol, activation energy; 50000 roughly doubles the rate per 10 K (20 - 60 kJ/mol across the literature)

def calendric_temperature_stress(temp_c, params=DEFAULT_CALENDRIC_PARAMS):
    # temp_c is the battery temperature in degC
    # Illustration: 25 degC -> 1.0, 35 degC -> 1.92, 10 degC -> 0.34 (with the default parameters)
    temp_k = temp_c + 273.15
    return math.exp(-params["Ea"] / R_GAS * (1 / temp_k - 1 / params["T_ref"]))

def soc_stress(soc, params=DEFAULT_CALENDRIC_PARAMS):
    # soc is a fraction between 0 and 1 (e.g. 0.8 for 80 %)
    if not 0 <= soc <= 1:
        raise ValueError("soc must be a fraction in [0, 1]")
    return math.exp(params["b"] * (soc - params["SOC_ref"]))

def calendric_stress(temp_c, soc, params=DEFAULT_CALENDRIC_PARAMS):
    # Combined multiplicative stress factor S_T_cal * S_SOC (= 1 at reference conditions)
    return calendric_temperature_stress(temp_c, params) * soc_stress(soc, params)

def calculate_calendric_degradation(time_days, temp_c, soc, params=DEFAULT_CALENDRIC_PARAMS):
    # Calendric capacity loss (%) for a constant condition
    # time_days is the battery age in days, temp_c the average battery temperature in degC, soc the average SOC as a fraction
    # Illustration (default parameters):
    #   time_days = 365.25,  temp_c = 25, soc = 0.5 -> 3.00 %
    #   time_days = 365.25,  temp_c = 35, soc = 0.8 -> 7.79 %
    #   time_days = 3652.5,  temp_c = 25, soc = 0.5 -> 9.49 %
    if time_days < 0:
        raise ValueError("time_days must be non-negative")
    return params["a"] * calendric_stress(temp_c, soc, params) * (time_days / DAYS_PER_YEAR) ** params["c"]

# ---------------------------------------------------------------------------
# Combined degradation profile
# ---------------------------------------------------------------------------
# Total capacity loss [%] = Q_loss_cal + Q_loss_cyc, and SOH [%] = 100 - total capacity loss

def _advance_power_law(q_loss, scale, amount, exponent):
    # One step of the "virtual" (time-hardening) method for a loss curve of the form q = scale * x^exponent.
    # Because the exponent is below 1 the losses of separate periods cannot simply be added. Instead, find the x that
    # would have produced the loss so far under this period's stress, then continue the curve from there by `amount`.
    x_virtual = (q_loss / scale) ** (1 / exponent)
    return scale * (x_virtual + amount) ** exponent

def _run_periods(periods, nominal_energy, include_cyclic, include_calendric, cyclic_params, calendric_params,
                 start_cyclic=0.0, start_calendric=0.0):
    # Capacity loss (%) and state of health (%) when the operating condition changes over time.
    # periods is a list of dicts, one per period, with keys:
    #   "temp_c"            : average battery temperature in degC over the period (calendric)
    #   "cycling_temp_c"    : average battery temperature in degC while driving and charging (cyclic)
    #   "cycling_soc"       : mean SOC of the cycling window, fraction (cyclic only)
    #   "energy_throughput" : kWh in this period            (cyclic only)
    #   "c_rate"            : charge C-rate in 1/h          (cyclic only)
    #   "dod"               : depth of discharge, fraction  (cyclic only)
    #   "time_days"         : days in this period           (calendric only)
    #   "soc"               : average SOC, fraction         (calendric only)
    # start_cyclic and start_calendric are the losses (%) the battery already has at the start; the curves continue
    # from them (virtual time), so an aged battery degrades more slowly than a new one under the same conditions.
    # Returns one dict per period with the cumulative values after that period, the starting losses included.
    q_cyc = start_cyclic
    q_cal = start_calendric
    history = []
    for period in periods:
        if include_cyclic:
            e = cyclic_params["e"]
            # the scale includes the division by nominal_energy, so the virtual throughput is in kWh
            scale = cyclic_params["d"] * cyclic_stress(period["cycling_temp_c"], period["c_rate"], period["dod"], period["cycling_soc"], cyclic_params) / nominal_energy ** e
            q_cyc = _advance_power_law(q_cyc, scale, period["energy_throughput"], e)
        if include_calendric:
            scale = calendric_params["a"] * calendric_stress(period["temp_c"], period["soc"], calendric_params)
            q_cal = _advance_power_law(q_cal, scale, period["time_days"] / DAYS_PER_YEAR, calendric_params["c"])
        total = q_cyc + q_cal
        history.append({"cyclic": q_cyc, "calendric": q_cal, "total": total, "soh": 100 - total})
    return history

def calculate_degradation_profile(lat, lon, years, soc, energy_throughput=0.0, c_rate=None, dod=None,
                                  nominal_energy=None, cycling_temp_c=None, cycling_soc=None, start_month=1,
                                  start_soh=100.0, start_calendric_share=None, include_cyclic=True, include_calendric=True, monthly_temperature=None,
                                  cyclic_params=DEFAULT_CYCLIC_PARAMS, calendric_params=DEFAULT_CALENDRIC_PARAMS):
    # Capacity loss (%) and state of health (%) month by month for a vehicle kept at a place (lat, lon).
    # The place's monthly air temperature (NASA POWER, 2016-2025 average, see f00) is used as the battery temperature
    # for the calendric component. Three profiles are reported, one per temperature statistic:
    #   "min" : every month at the mean daily minimum temperature (coolest case, slowest calendric ageing)
    #   "avg" : every month at the mean daily average temperature (best estimate)
    #   "max" : every month at the mean daily maximum temperature (hottest case, fastest calendric ageing)
    # Air temperature is a stand-in for the parked battery's temperature: a battery parked in the sun or in a warm
    # garage will be warmer, so read "max" as the upper bound rather than "avg".
    #
    # lat, lon            : location of the place in decimal degrees
    # years               : battery age in years (may be fractional, e.g. 2.5); split into months of 365.25 / 12 days
    # soc                 : average SOC, fraction                                      (calendric)
    # energy_throughput   : total energy throughput in kWh over the whole period, spread evenly over time (cyclic)
    # c_rate, dod         : charge C-rate in 1/h and depth of discharge as a fraction  (cyclic)
    # nominal_energy      : nominal battery energy in kWh                              (cyclic)
    # cycling_temp_c      : battery temperature in degC while driving and charging (cyclic). If None, the place's
    #                       monthly temperature of the profile is used for the cyclic component too
    # cycling_soc         : mean SOC of the cycling window, fraction (cyclic), e.g. 0.55 for a vehicle used between
    #                       10 and 100 %. If None, soc is used
    # start_month         : month the profile starts in, 1 = January ... 12 = December
    # start_soh           : SOH (%) at the start of the profile, 100 for a new battery. For a used battery, years,
    #                       energy_throughput etc. describe the period from now on. The loss it already has
    #                       (100 - start_soh) is treated as past ageing and the curves continue from it, so it degrades
    #                       more slowly than a new battery would under the same conditions
    # start_calendric_share : fraction (0 to 1) of the existing loss that is calendric; the rest is cyclic. If None,
    #                       the ratio of the avg profile's projected calendric and cyclic loss is used (the ratio the
    #                       battery would age in at this place). Ignored when only one component is included
    # monthly_temperature : optional, the dict from get_monthly_temperature, to skip the online lookup
    #
    # Returns {"min": [...], "avg": [...], "max": [...], "start": {...}}. Each list has one dict per month with the
    # cumulative values after that month, the starting loss included:
    #   {"month": "jan", "temp_c": 21.0, "years": 0.08, "cyclic": .., "calendric": .., "total": .., "soh": ..}
    # "years" counts from the start of the profile. "start" holds the state at the start, the same for all three
    # profiles: {"cyclic": .., "calendric": .., "total": .., "soh": start_soh}
    if not include_cyclic and not include_calendric:
        raise ValueError("at least one of include_cyclic and include_calendric must be True")
    if years <= 0:
        raise ValueError("years must be positive")
    if not 1 <= start_month <= 12:
        raise ValueError("start_month must be between 1 and 12")
    if not 0 < start_soh <= 100:
        raise ValueError("start_soh must be in (0, 100]")
    if start_calendric_share is not None and not 0 <= start_calendric_share <= 1:
        raise ValueError("start_calendric_share must be a fraction in [0, 1]")
    if include_cyclic:
        if nominal_energy is None or nominal_energy <= 0:
            raise ValueError("a positive nominal_energy is required when include_cyclic is True")
        if c_rate is None or dod is None:
            raise ValueError("c_rate and dod are required when include_cyclic is True")
        if energy_throughput < 0:
            raise ValueError("energy_throughput must be non-negative")
    if include_calendric:
        soc_stress(soc, calendric_params)  # validates soc

    if monthly_temperature is None:
        monthly_temperature = get_monthly_temperature(lat, lon)

    # Month lengths: whole months of 365.25 / 12 days, then the remaining fraction of a month
    month_days = DAYS_PER_YEAR / 12
    n_months = years * 12
    fractions = [1.0] * int(n_months)
    if n_months - int(n_months) > 1e-9:
        fractions.append(n_months - int(n_months))

    def run(stat, start_cyclic, start_calendric):
        periods = []
        labels = []
        for i, fraction in enumerate(fractions):
            month = MONTHS[(start_month - 1 + i) % 12]
            temp_c = monthly_temperature[month][stat]
            periods.append({
                "temp_c": temp_c,
                "cycling_temp_c": temp_c if cycling_temp_c is None else cycling_temp_c,
                "cycling_soc": soc if cycling_soc is None else cycling_soc,
                "energy_throughput": energy_throughput * fraction / n_months,
                "c_rate": c_rate,
                "dod": dod,
                "time_days": month_days * fraction,
                "soc": soc,
            })
            labels.append((month, temp_c))
        history = _run_periods(periods, nominal_energy, include_cyclic, include_calendric, cyclic_params,
                               calendric_params, start_cyclic, start_calendric)
        elapsed = 0.0
        for (month, temp_c), fraction, row in zip(labels, fractions, history):
            elapsed += fraction / 12
            row.update({"month": month, "temp_c": temp_c, "years": elapsed})
        return history

    # Split the existing loss between the two components
    start_loss = 100.0 - start_soh
    if not include_cyclic:
        share = 1.0
    elif not include_calendric:
        share = 0.0
    elif start_calendric_share is not None:
        share = start_calendric_share
    elif start_loss > 0:
        fresh = run("avg", 0.0, 0.0)[-1]
        share = fresh["calendric"] / fresh["total"] if fresh["total"] > 0 else 0.5
    else:
        share = 0.0
    start_calendric = start_loss * share
    start_cyclic = start_loss - start_calendric

    profiles = {stat: run(stat, start_cyclic, start_calendric) for stat in ("min", "avg", "max")}
    profiles["start"] = {"cyclic": start_cyclic, "calendric": start_calendric, "total": start_loss, "soh": start_soh}
    return profiles
