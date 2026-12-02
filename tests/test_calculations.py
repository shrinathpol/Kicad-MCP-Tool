import math
import unittest

from kicad_mcp.calculations import (
    calculate_led_series_resistor,
    calculate_ohms_law,
    calculate_rc_lowpass,
    calculate_voltage_divider,
)


class CircuitCalculationTests(unittest.TestCase):
    def test_ohms_law_derives_current_and_power(self):
        result = calculate_ohms_law(voltage_v=5, resistance_ohm=1000)

        self.assertAlmostEqual(result["current_a"], 0.005)
        self.assertAlmostEqual(result["power_w"], 0.025)

    def test_loaded_divider_includes_load_and_worst_case_tolerances(self):
        result = calculate_voltage_divider(
            source_voltage_v=12,
            upper_resistance_ohm=10_000,
            lower_resistance_ohm=10_000,
            load_resistance_ohm=10_000,
            resistor_tolerance_percent=5,
            source_tolerance_percent=10,
        )

        self.assertAlmostEqual(result["output_voltage_v"], 4)
        self.assertAlmostEqual(result["load_current_a"], 0.0004)
        bounds = result["worst_case_output_voltage_v"]
        self.assertLess(bounds["minimum"], result["output_voltage_v"])
        self.assertGreater(bounds["maximum"], result["output_voltage_v"])

    def test_led_resistor_uses_next_e24_value_and_reports_power(self):
        result = calculate_led_series_resistor(
            supply_voltage_v=5,
            led_forward_voltage_v=2,
            target_current_a=0.02,
        )

        self.assertAlmostEqual(result["ideal_resistance_ohm"], 150)
        self.assertAlmostEqual(result["recommended_e24_resistance_ohm"], 150)
        self.assertAlmostEqual(result["resistor_power_w"], 0.06)

    def test_rc_calculation_includes_component_tolerance_bounds(self):
        result = calculate_rc_lowpass(
            resistance_ohm=10_000,
            capacitance_f=100e-9,
            resistance_tolerance_percent=5,
            capacitance_tolerance_percent=10,
        )

        self.assertAlmostEqual(result["time_constant_s"], 0.001)
        self.assertAlmostEqual(result["cutoff_frequency_hz"], 1 / (2 * math.pi * 0.001))
        bounds = result["worst_case_cutoff_frequency_hz"]
        self.assertLess(bounds["minimum"], result["cutoff_frequency_hz"])
        self.assertGreater(bounds["maximum"], result["cutoff_frequency_hz"])

    def test_calculators_reject_undefined_or_nonphysical_inputs(self):
        with self.assertRaises(ValueError):
            calculate_ohms_law(voltage_v=5)
        with self.assertRaises(ValueError):
            calculate_ohms_law(voltage_v=5, current_a=0)
        with self.assertRaises(ValueError):
            calculate_voltage_divider(5, 1000, 1000, resistor_tolerance_percent=100)
        with self.assertRaises(ValueError):
            calculate_led_series_resistor(3, 3, 0.02)
        with self.assertRaises(ValueError):
            calculate_rc_lowpass(1000, float("inf"))


if __name__ == "__main__":
    unittest.main()
