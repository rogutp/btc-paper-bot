"""Checks of the task rules on the strategy. Run: python3 -m unittest discover -s tests -v"""

import math
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import Market, replay  # noqa: E402
from strategy import DipBuyer, rolling_max  # noqa: E402

START = 1_700_000_000


def random_walk(minutes, seed, sigma=0.0008, drift=0.0, price=50_000.0):
    """Synthetic candles. Only for testing the mechanics, not the strategy's merit."""
    rng = random.Random(seed)
    out = []
    for i in range(minutes):
        steps = [price]
        for _ in range(4):
            steps.append(steps[-1] * math.exp(rng.gauss(drift / 4, sigma / 2)))
        out.append((START + 60 * i, steps[0], max(steps), min(steps), steps[-1], 1.0))
        price = steps[-1]
    return out


def run(candles, warmup=0, **params):
    strategy = DipBuyer(**params)
    market = Market(candles)
    strategy.prepare(market)
    return replay(market, strategy, first=warmup)


class TaskRules(unittest.TestCase):
    def test_rolling_max(self):
        self.assertEqual(rolling_max([1, 3, 2, 1, 0, 5], 3), [1, 3, 3, 3, 2, 5])

    def test_quiet_market_still_makes_five_trades_and_ends_flat(self):
        candles = [(START + 60 * i, 100.0, 100.0, 100.0, 100.0, 1.0) for i in range(1440)]
        result = run(candles)
        self.assertEqual(len(result.trades), 5)
        self.assertTrue(all(t.tag == "filler" for t in result.trades))
        self.assertEqual(result.open_btc, 0.0)

    def test_always_at_least_five_trades_and_flat(self):
        for seed in range(60):
            drift = (seed % 5 - 2) * 0.00003          # falling, flat and rising markets
            sigma = 0.0003 + 0.0003 * (seed % 4)      # calm to wild
            result = run(random_walk(1440 + 60, seed, sigma, drift), warmup=60)
            self.assertGreaterEqual(len(result.trades), 5, "seed %d" % seed)
            self.assertEqual(result.open_btc, 0.0, "seed %d" % seed)
            for trade in result.trades:                # long only, inside the window
                self.assertGreater(trade.sell_ts, trade.buy_ts)
                self.assertGreaterEqual(trade.buy_ts, result.window_start_ts)
                self.assertLessEqual(trade.sell_ts, result.window_end_ts)

    def test_never_spends_more_than_the_cash(self):
        for seed in range(20):
            result = run(random_walk(1500, seed), warmup=60)
            for trade in result.trades:
                self.assertLessEqual(trade.size_btc * trade.buy_price, 10_000.0 * 1.5)
            self.assertGreater(result.final_cash, 0)

    def test_no_look_ahead(self):
        """Trades closed before a cut-off are identical when later candles are removed."""
        for seed in (3, 11, 27):
            candles = random_walk(1500, seed, sigma=0.0012)
            full = run(candles, warmup=60)
            window_end = full.window_end_ts
            for cut in (400, 800, 1200):
                strategy = DipBuyer()
                market = Market(candles[:cut])
                strategy.prepare(market)
                part = replay(market, strategy, first=60, window_end_ts=window_end)
                cut_ts = candles[cut - 1][0]
                before = [t for t in full.trades if t.sell_ts < cut_ts]
                self.assertEqual(part.trades[:len(before)], before, "seed %d cut %d" % (seed, cut))


if __name__ == "__main__":
    unittest.main()
