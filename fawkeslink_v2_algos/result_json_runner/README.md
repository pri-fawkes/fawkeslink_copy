# result.json export

Runs the semiempirical degradation model and writes API-shaped JSON **without** `rangePrediction`. Root `f*.py` files are unchanged; this folder holds copies of the model modules plus export code.

## Run

```bash
cd result_json_runner
source ../.venv/bin/activate   # or your venv with requests, pandas, numpy, scipy
python run_export.py
```

Default outputs: `result_json_runner/output/result.json` and `soh_projections.png` (dashboard charts)

Skip the image: `python run_export.py --plot ''`

Custom path:

```bash
python run_export.py --output /path/to/result.json
```

Requires internet (NASA POWER temperatures) and **openpyxl**. Vehicle parameters: `../vehicle_params_soh_rul.xlsx` (see `f03` / `f04` in the repo root).

List workbook vehicles: `python run_export.py --list-vehicles`

Override vehicle: `python run_export.py --vehicle Ather_450X_2.9kWh`

Consumption matches `f04_example_run.py`: tuple `(21, 33, 29)` Wh/km (min, max, avg). The degradation model uses **avg (29)** only; `result.json` also includes `energy_throughput_kwh`, `equivalent_full_cycles`, and `model_inputs.consumption_wh_per_km`.

## Output shape

- Top-level: `sohc`, `rulKm`, `rulYears`, `input_parameters`, `soh_analysis`, …
- `visualization_data`: `soh_vs_odometer` (SOH vs km) and `soh_vs_time_on_road` (SOH vs years) — same curves as `degradation_profile.png` / `f07`, split on x-axis (no `rangePrediction`)

Optional sections (`battery_valuation`, `vehicle_valuation`, `test_session_info`) are omitted unless passed via `extras` in `build_result_json()`.

## Customize

Edit vehicle and model inputs at the bottom of `run_export.py`, or call `forecast_until_eol` + `build_result_json` from your own script.