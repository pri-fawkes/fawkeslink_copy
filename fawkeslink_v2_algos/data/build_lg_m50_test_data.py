# Builds the two test-data CSVs for the LG Chem INR21700-M50 / M50T (5 Ah, NMC811 / graphite-SiOx) in the format of
# f05_parameter_estimation_tool, from two public datasets (both CC-BY 4.0):
#
#   Calendar ageing - WMG, University of Warwick: "WMG Calendar Ageing Dataset - LGM50 Commercial Cells (39 Storage
#     Conditions)", https://doi.org/10.5281/zenodo.14577286 (Kuzhiyil et al., Applied Energy 2025,
#     https://doi.org/10.1016/j.apenergy.2024.125221). LG M50 cells stored at 0, 25 and 45 degC and 13 SOCs for about
#     two years. Uses the "Analysed MAT files" (mean capacity of the cells of a condition at each check-up).
#   Cycle ageing - Imperial College London: Kirkaldy et al., "Lithium-ion battery degradation: comprehensive cycle
#     ageing data and analysis for commercial 21700 cells", https://doi.org/10.5281/zenodo.10637534 (J. Power Sources
#     2024, https://doi.org/10.1016/j.jpowsour.2024.234185). LG M50T cells cycled at 10, 25 and 40 degC (set point)
#     in five SOC windows, all at 0.3C charge / 1C discharge. Uses the "Performance Summary" CSV of every cell.
#
# usage: python3 build_lg_m50_test_data.py <folder with the WMG "Analysed MAT files"> <folder with the Kirkaldy data>
# Each folder is searched recursively. The CSVs are written next to this script.

import glob
import os
import re
import sys

import numpy as np
import pandas as pd
import scipy.io

NOMINAL_CAPACITY_AH = 5.0
HERE = os.path.dirname(os.path.abspath(__file__))

# Kirkaldy experiments: SOC window (%) -> depth of discharge and mean SOC as fractions
EXPERIMENTS = {
    "1": ("0-30 %", 0.30, 0.15),
    "2,2": ("70-85 %", 0.15, 0.775),
    "3": ("85-100 %", 0.15, 0.925),
    "4": ("0-100 % drive cycle", 1.00, 0.50),
    "5": ("0-100 %", 1.00, 0.50),
}


def build_calendar(folder):
    rows = []
    for path in sorted(glob.glob(os.path.join(folder, "**", "calAnal_*.mat"), recursive=True)):
        soc_pct, temp_c = re.search(r"calAnal_(\d+)Per_(\d+)degC", os.path.basename(path)).groups()
        res = scipy.io.loadmat(path, squeeze_me=True, struct_as_record=False)["calResults"]
        days = np.atleast_1d(res.Time_d).astype(float)
        cap = np.atleast_1d(res.Capacity.meanCap).astype(float)
        err = np.atleast_1d(res.Capacity.meanCapStdErr).astype(float)
        n_cells = np.sum(~np.isnan(np.atleast_2d(res.Capacity.indCap)), axis=1)
        for i in range(len(days)):
            rows.append({
                "test_id": f"{int(temp_c)} degC, SOC {int(soc_pct)} %",
                "temp_c": float(temp_c),
                "soc": int(soc_pct) / 100,
                "time_days": days[i],
                "capacity_loss": 100 * (1 - cap[i] / cap[0]),
                "capacity_ah": cap[i],
                "capacity_std_err_ah": err[i],
                "n_cells": int(n_cells[i]) if i < len(n_cells) else np.nan,
            })
    return pd.DataFrame(rows)


def build_cycling(folder):
    rows = []
    pattern = os.path.join(folder, "**", "Performance Summary", "*Processed Data.csv")
    for path in sorted(glob.glob(pattern, recursive=True)):
        expt, cell, set_temp = re.search(r"Expt ([\d,]+) - cell (\w) \((\d+)degC\)", os.path.basename(path)).groups()
        window, dod, mean_soc = EXPERIMENTS[expt]
        d = pd.read_csv(path)
        cap = d["C/10 Capacity [mA h]"] / 1000
        # Measured cell surface temperature, averaged over all ageing sets (the cells run warmer than the set point)
        temp_c = d["Age set av. temperature [°C]"].mean()
        for i in range(len(d)):
            rows.append({
                "test_id": f"Expt {expt} cell {cell}: {window}, {set_temp} degC",
                "experiment": expt,
                "cell": cell,
                "soc_window": window,
                "set_temp_c": int(set_temp),
                "temp_c": round(temp_c, 2),
                "c_rate": 0.3,
                "dod": dod,
                # the dataset's charge throughput counts charge and discharge, so one full cycle is 2 x 5 Ah
                "efc": d["Charge Throughput [A h]"].iloc[i] / (2 * NOMINAL_CAPACITY_AH),
                "time_days": d["Days of degradation"].iloc[i],
                "soc": mean_soc,
                "capacity_loss": 100 * (1 - cap.iloc[i] / cap.iloc[0]),
                "capacity_ah": cap.iloc[i],
            })
    return pd.DataFrame(rows)


if __name__ == "__main__":
    calendar = build_calendar(sys.argv[1])
    cycling = build_cycling(sys.argv[2])
    calendar.to_csv(os.path.join(HERE, "lg_m50_calendar_tests.csv"), index=False)
    cycling.to_csv(os.path.join(HERE, "lg_m50t_cycling_tests.csv"), index=False)
    print(f"calendar: {len(calendar)} rows, {calendar['test_id'].nunique()} conditions")
    print(f"cycling:  {len(cycling)} rows, {cycling['test_id'].nunique()} cells")
