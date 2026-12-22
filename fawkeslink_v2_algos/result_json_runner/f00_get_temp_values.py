import requests
import pandas as pd

NASA_POWER_URL = "https://power.larc.nasa.gov/api/temporal/monthly/point"
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun",
          "jul", "aug", "sep", "oct", "nov", "dec"]


def get_monthly_temperature(lat, lon):
    """Average monthly air temperature (2 m) at a location, from NASA POWER, over 2016-2025.

    Returns {"jan": {"avg": .., "min": .., "max": ..}, ...} in degrees Celsius.
    """
    params = {
        "parameters": "T2M,T2M_MIN,T2M_MAX",
        "community": "AG",
        "longitude": lon,
        "latitude": lat,
        "start": 2016,
        "end": 2025,
        "format": "JSON",
    }

    response = requests.get(NASA_POWER_URL, params=params, timeout=60)
    response.raise_for_status()
    data = response.json()["properties"]["parameter"]

    df = pd.DataFrame({
        "avg": pd.Series(data["T2M"]),
        "min": pd.Series(data["T2M_MIN"]),
        "max": pd.Series(data["T2M_MAX"]),
    })
    df = df.mask(df == -999)  # NASA POWER marks missing values with -999
    df["month"] = df.index.astype(str).str[-2:]  # keys are YYYYMM; MM=13 is the annual mean and is skipped

    monthly_temperature = {}
    for i, month in enumerate(MONTHS, start=1):
        values = df[df["month"] == f"{i:02d}"]
        monthly_temperature[month] = {
            "avg": round(float(values["avg"].mean()), 1),
            "min": round(float(values["min"].mean()), 1),
            "max": round(float(values["max"].mean()), 1),
        }

    return monthly_temperature


if __name__ == "__main__":
    print(get_monthly_temperature(12.9716, 77.5946))  # Bengaluru
