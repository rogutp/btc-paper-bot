"""Checks of the optional geopolitics switch. Run: python3 -m unittest discover -s tests -v"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import geo  # noqa: E402

START = 1_700_000_000
DAY = 24 * 3600


def gold(prices_by_hour):
    """One candle per hour: (hours after START, close)."""
    return geo.GoldPrices([(START + 3600 * h, p, p, p, p, 1.0) for h, p in prices_by_hour])


class GeoSwitch(unittest.TestCase):
    def test_change_over_the_24_hours_before(self):
        prices = gold([(0, 4000.0), (12, 4010.0), (24, 4060.0)])
        self.assertAlmostEqual(prices.change_before(START + DAY + 60), 4060.0 / 4000.0 - 1.0)

    def test_uses_only_prices_from_before_the_window(self):
        # a candle that starts exactly at the window start is not finished yet: not used
        prices = gold([(-1, 4000.0), (23, 4000.0), (24, 5000.0), (30, 6000.0)])
        self.assertAlmostEqual(prices.change_before(START + DAY), 0.0)

    def test_no_data_means_no_signal(self):
        self.assertIsNone(gold([]).change_before(START))
        self.assertIsNone(gold([(30, 4000.0)]).change_before(START + DAY))
        self.assertFalse(geo.is_stress(None))
        self.assertIn("ignored", geo.describe(None))

    def test_threshold_works_in_both_directions(self):
        self.assertTrue(geo.is_stress(0.012))
        self.assertTrue(geo.is_stress(-0.012))
        self.assertFalse(geo.is_stress(0.004))
        self.assertIn("half size", geo.describe(-0.02))
        self.assertIn("normal size", geo.describe(0.001))


if __name__ == "__main__":
    unittest.main()
