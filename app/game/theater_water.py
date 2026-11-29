"""Rules for the fixed theater's live power and water controls."""

import json


_WATER = {
    "kind": "water",
    "capacity": 5,
    "pump_min": 3,
    "pin_min": 4,
    "start_water": 72,
    "safe_water": 40,
    "pump_rate": 3,
    "rise_rate": 2,
    "tick_ms": 250,
    "hold_ticks": 12,
    "max_ticks": 2880,
}


def water_configuration():
    """Return the rules shared with the browser's simulation."""
    return _WATER.copy()


def water_run_complete(value):
    """Validate and replay the submitted power allocations."""
    if not isinstance(value, str) or not value or len(value) > 8192:
        return False
    try:
        runs = json.loads(value)
    except (ValueError, RecursionError):
        return False
    if not isinstance(runs, list) or not runs:
        return False

    total_ticks = 0
    for run in runs:
        if not isinstance(run, list) or len(run) != 2:
            return False
        pump, ticks = run
        if type(pump) is not int or not 0 <= pump <= _WATER["capacity"]:
            return False
        if type(ticks) is not int or ticks <= 0:
            return False
        total_ticks += ticks
        if total_ticks > _WATER["max_ticks"]:
            return False

    water = _WATER["start_water"]
    charge = 0
    for pump, ticks in runs:
        pumping = pump >= _WATER["pump_min"]
        powering_pin = _WATER["capacity"] - pump >= _WATER["pin_min"]
        for _ in range(ticks):
            water = max(0, water - _WATER["pump_rate"]) if pumping else min(100, water + _WATER["rise_rate"])
            if powering_pin and water <= _WATER["safe_water"]:
                charge += 1
                if charge >= _WATER["hold_ticks"]:
                    return True
            else:
                charge = 0
    return False
