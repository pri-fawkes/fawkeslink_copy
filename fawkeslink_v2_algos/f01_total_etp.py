# For now, we can implement this simple method for estimating the total energy throughput of a vehicle given :
# a) the vehicle's odometer value (km)
# b) the minimum, maximum, and average energy consumption rates (Wh/km)

def calculate_total_energy_throughput(odo_value, min_consumption, max_consumption, avg_consumption):
    # odo_value is in km
    # min_consumption, max_consumption, and avg_consumption are in energy per km (e.g., Wh/km)
    # Illustration:
    # If odo_value = 22500 km, min_consumption = 21 Wh/km, max_consumption = 29 Wh/km, avg_consumption = 33 Wh/km
    # Then the returned dictionary will be:
    # {
    #     "min_energy": 472.5,  # kWh
    #     "max_energy": 652.5,  # kWh
    #     "avg_energy": 742.5   # kWh
    # }
    # Out of this, the average ETP will be shown in the report as the Total Energy Throughput with the min and max displayed in smaller font as the range of values.

    return {
        "min_energy": odo_value * min_consumption/1000,
        "max_energy": odo_value * max_consumption/1000,
        "avg_energy": odo_value * avg_consumption/1000
    }
