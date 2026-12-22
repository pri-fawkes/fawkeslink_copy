# For now, we can implement this simple method for estimating the equivalent full cycles of a vehicle given :
# a) the vehicle's odometer value (km)
# b) the minimum, maximum, and average energy consumption rates (Wh/km)

def estimate_number_of_equivalent_full_cycles(odo_value, min_consumption, max_consumption, avg_consumption, nom_capacity):
    from math import ceil as roundup
    # odo_value is in km
    # min_consumption, max_consumption, and avg_consumption are in energy per km (e.g., Wh/km)
    # Illustration:
    # If odo_value = 22500 km, min_consumption = 21 Wh/km, max_consumption = 29 Wh/km, avg_consumption = 33 Wh/km
    # Then the returned dictionary will be:
    # {
    #     "min_cycles": 4.73,  # equivalent full cycles
    #     "max_cycles": 6.53,  # equivalent full cycles
    #     "avg_cycles": 7.43   # equivalent full cycles
    # }
    # Out of this, the average number of equivalent full cycles will be shown in the report with the min and max displayed in smaller font as the range of values.

    return {
        "min_cycles": roundup(odo_value * min_consumption/1000 / nom_capacity),
        "max_cycles": roundup(odo_value * max_consumption/1000 / nom_capacity),
        "avg_cycles": roundup(odo_value * avg_consumption/1000 / nom_capacity)
    }
