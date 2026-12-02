from __future__ import annotations

import math
from typing import Any


_E24_VALUES = (
    1.0,
    1.1,
    1.2,
    1.3,
    1.5,
    1.6,
    1.8,
    2.0,
    2.2,
    2.4,
    2.7,
    3.0,
    3.3,
    3.6,
    3.9,
    4.3,
    4.7,
    5.1,
    5.6,
    6.2,
    6.8,
    7.5,
    8.2,
    9.1,
)


def _finite_number(name: str, value: float, *, minimum: float | None = None) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
    ):
        raise ValueError(f"{name} must be a finite number.")
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be at least {minimum}.")
    return value


def calculate_ohms_law(
    voltage_v: float | None = None,
    current_a: float | None = None,
    resistance_ohm: float | None = None,
) -> dict[str, Any]:
    """Derive one missing Ohm's-law value and power from the other two."""
    supplied = {
        "voltage_v": voltage_v,
        "current_a": current_a,
        "resistance_ohm": resistance_ohm,
    }
    known = {key: value for key, value in supplied.items() if value is not None}
    if len(known) != 2:
        raise ValueError("Provide exactly two of voltage_v, current_a, resistance_ohm.")
    for key, value in known.items():
        _finite_number(key, value)
    if resistance_ohm is not None and resistance_ohm <= 0:
        raise ValueError("resistance_ohm must be greater than zero.")

    if voltage_v is None:
        voltage_v = current_a * resistance_ohm
    elif current_a is None:
        current_a = voltage_v / resistance_ohm
    elif resistance_ohm is None:
        if current_a == 0:
            raise ValueError("Cannot derive resistance when current_a is zero.")
        resistance_ohm = voltage_v / current_a
        if resistance_ohm <= 0:
            raise ValueError("Derived resistance must be greater than zero.")

    _finite_number("voltage_v", voltage_v)
    _finite_number("current_a", current_a)
    _finite_number("resistance_ohm", resistance_ohm, minimum=0)
    power_w = voltage_v * current_a
    _finite_number("power_w", power_w)
    return {
        "voltage_v": voltage_v,
        "current_a": current_a,
        "resistance_ohm": resistance_ohm,
        "power_w": power_w,
        "formula": "V = I * R; P = V * I",
        "note": "Ideal DC calculation; verify component ratings and operating conditions.",
    }


def calculate_voltage_divider(
    source_voltage_v: float,
    upper_resistance_ohm: float,
    lower_resistance_ohm: float,
    load_resistance_ohm: float | None = None,
    resistor_tolerance_percent: float = 0,
    source_tolerance_percent: float = 0,
) -> dict[str, Any]:
    """Calculate a loaded divider and worst-case output from stated tolerances."""
    _finite_number("source_voltage_v", source_voltage_v, minimum=0)
    _finite_number("upper_resistance_ohm", upper_resistance_ohm, minimum=0)
    _finite_number("lower_resistance_ohm", lower_resistance_ohm, minimum=0)
    if upper_resistance_ohm == 0 or lower_resistance_ohm == 0:
        raise ValueError("Both divider resistances must be greater than zero.")
    if load_resistance_ohm is not None:
        _finite_number("load_resistance_ohm", load_resistance_ohm, minimum=0)
        if load_resistance_ohm == 0:
            raise ValueError("load_resistance_ohm must be greater than zero.")
    _finite_number(
        "resistor_tolerance_percent", resistor_tolerance_percent, minimum=0
    )
    _finite_number("source_tolerance_percent", source_tolerance_percent, minimum=0)
    if resistor_tolerance_percent >= 100:
        raise ValueError("resistor_tolerance_percent must be less than 100.")
    if source_tolerance_percent > 100:
        raise ValueError("source_tolerance_percent must not exceed 100.")

    effective_lower = lower_resistance_ohm
    if load_resistance_ohm is not None:
        effective_lower = 1 / (
            1 / lower_resistance_ohm + 1 / load_resistance_ohm
        )
    total_resistance = upper_resistance_ohm + effective_lower
    _finite_number("total_resistance_ohm", total_resistance, minimum=0)
    current_a = source_voltage_v / total_resistance
    output_voltage_v = source_voltage_v * effective_lower / total_resistance
    _finite_number("divider_current_a", current_a, minimum=0)
    _finite_number("output_voltage_v", output_voltage_v, minimum=0)
    lower_current_a = output_voltage_v / lower_resistance_ohm
    load_current_a = (
        output_voltage_v / load_resistance_ohm
        if load_resistance_ohm is not None
        else 0
    )

    resistor_tolerance = resistor_tolerance_percent / 100
    source_tolerance = source_tolerance_percent / 100
    corner_outputs = []
    for source_scale in (1 - source_tolerance, 1 + source_tolerance):
        for upper_scale in (1 - resistor_tolerance, 1 + resistor_tolerance):
            for lower_scale in (1 - resistor_tolerance, 1 + resistor_tolerance):
                corner_upper = upper_resistance_ohm * upper_scale
                corner_lower = lower_resistance_ohm * lower_scale
                corner_effective_lower = corner_lower
                if load_resistance_ohm is not None:
                    corner_effective_lower = 1 / (
                        1 / corner_lower + 1 / load_resistance_ohm
                    )
                corner_outputs.append(
                    source_voltage_v
                    * source_scale
                    * corner_effective_lower
                    / (corner_upper + corner_effective_lower)
                )
    return {
        "output_voltage_v": output_voltage_v,
        "divider_current_a": current_a,
        "upper_resistor_power_w": current_a**2 * upper_resistance_ohm,
        "lower_resistor_power_w": lower_current_a**2 * lower_resistance_ohm,
        "load_current_a": load_current_a,
        "worst_case_output_voltage_v": {
            "minimum": min(corner_outputs),
            "maximum": max(corner_outputs),
        },
        "formula": "Vout = Vin * Rlower / (Rupper + Rlower)",
        "assumptions": [
            "DC resistive model; capacitor, source impedance, and transient effects are excluded.",
            "Worst-case range uses only the supplied source and resistor tolerances.",
        ],
    }


def _e24_value_at_least(resistance_ohm: float) -> float:
    decade = 10 ** math.floor(math.log10(resistance_ohm))
    for multiplier in _E24_VALUES:
        candidate = multiplier * decade
        if candidate >= resistance_ohm:
            return candidate
    return 10 * decade


def calculate_led_series_resistor(
    supply_voltage_v: float,
    led_forward_voltage_v: float,
    target_current_a: float,
) -> dict[str, Any]:
    """Calculate an LED series resistor and round up to an E24 value."""
    _finite_number("supply_voltage_v", supply_voltage_v, minimum=0)
    _finite_number("led_forward_voltage_v", led_forward_voltage_v, minimum=0)
    _finite_number("target_current_a", target_current_a, minimum=0)
    if target_current_a == 0:
        raise ValueError("target_current_a must be greater than zero.")
    if supply_voltage_v <= led_forward_voltage_v:
        raise ValueError("supply_voltage_v must exceed led_forward_voltage_v.")

    ideal_resistance = (supply_voltage_v - led_forward_voltage_v) / target_current_a
    _finite_number("ideal_resistance_ohm", ideal_resistance, minimum=0)
    recommended_resistance = _e24_value_at_least(ideal_resistance)
    actual_current = (
        supply_voltage_v - led_forward_voltage_v
    ) / recommended_resistance
    resistor_power = actual_current**2 * recommended_resistance
    _finite_number("estimated_led_current_a", actual_current, minimum=0)
    _finite_number("resistor_power_w", resistor_power, minimum=0)
    return {
        "ideal_resistance_ohm": ideal_resistance,
        "recommended_e24_resistance_ohm": recommended_resistance,
        "estimated_led_current_a": actual_current,
        "resistor_power_w": resistor_power,
        "formula": "R = (Vsupply - Vf) / Itarget",
        "note": "Use an appropriate resistor power rating and verify LED Vf/current from its datasheet.",
    }


def calculate_rc_lowpass(
    resistance_ohm: float,
    capacitance_f: float,
    resistance_tolerance_percent: float = 0,
    capacitance_tolerance_percent: float = 0,
) -> dict[str, Any]:
    """Calculate RC response and worst-case bounds from stated tolerances."""
    _finite_number("resistance_ohm", resistance_ohm, minimum=0)
    _finite_number("capacitance_f", capacitance_f, minimum=0)
    if resistance_ohm == 0 or capacitance_f == 0:
        raise ValueError("resistance_ohm and capacitance_f must be greater than zero.")
    _finite_number(
        "resistance_tolerance_percent", resistance_tolerance_percent, minimum=0
    )
    _finite_number(
        "capacitance_tolerance_percent", capacitance_tolerance_percent, minimum=0
    )
    if resistance_tolerance_percent >= 100 or capacitance_tolerance_percent >= 100:
        raise ValueError("Component tolerances must be less than 100 percent.")

    time_constant_s = resistance_ohm * capacitance_f
    _finite_number("time_constant_s", time_constant_s, minimum=0)
    cutoff_frequency_hz = 1 / (2 * math.pi * time_constant_s)
    _finite_number("cutoff_frequency_hz", cutoff_frequency_hz, minimum=0)
    resistance_tolerance = resistance_tolerance_percent / 100
    capacitance_tolerance = capacitance_tolerance_percent / 100
    minimum_tau = (
        resistance_ohm
        * (1 - resistance_tolerance)
        * capacitance_f
        * (1 - capacitance_tolerance)
    )
    maximum_tau = (
        resistance_ohm
        * (1 + resistance_tolerance)
        * capacitance_f
        * (1 + capacitance_tolerance)
    )
    _finite_number("minimum_time_constant_s", minimum_tau, minimum=0)
    _finite_number("maximum_time_constant_s", maximum_tau, minimum=0)
    return {
        "time_constant_s": time_constant_s,
        "cutoff_frequency_hz": cutoff_frequency_hz,
        "worst_case_cutoff_frequency_hz": {
            "minimum": 1 / (2 * math.pi * maximum_tau),
            "maximum": 1 / (2 * math.pi * minimum_tau),
        },
        "formula": "tau = R * C; fc = 1 / (2 * pi * R * C)",
        "assumptions": [
            "Ideal first-order RC low-pass; source and load impedances are excluded.",
            "Worst-case range uses only the supplied component tolerances.",
        ],
    }
