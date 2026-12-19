"""Checks of the task rules on the strategy. Run: python3 -m unittest discover -s tests -v"""

import math
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import START_CASH, Market, replay  # noqa: E402
from strategy import StepBuyer  # noqa: E402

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


def path(closes):
    """Candles that open at the previous close and move straight to the next one."""
    out, previous = [], closes[0]
    for i, close in enumerate(closes):
        out.append((START + 60 * i, previous, max(previous, close), min(previous, close), close, 1.0))
        previous = close
    return out


def run(candles, **params):
    strategy = StepBuyer(**params)
    market = Market(candles)
    strategy.prepare(market)
    return replay(market, strategy)


class TaskRules(unittest.TestCase):
    def test_quiet_market_makes_five_trades_and_ends_flat(self):
        result = run(path([100.0] * 1440))
        self.assertEqual(len(result.trades), 5)
        self.assertEqual(result.open_btc, 0.0)
        self.assertTrue(all(t.reason == "end of window" for t in result.trades))
        self.assertLess(result.final_cash, START_CASH)      # only fees were lost

    def test_rising_market_takes_the_target_and_stops(self):
        result = run(path([100.0 + 0.01 * i for i in range(1440)]))
        self.assertEqual(len(result.trades), 5)
        self.assertTrue(all(t.reason == "profit target" for t in result.trades))
        self.assertAlmostEqual(result.profit, StepBuyer.target_usd, places=6)
        self.assertEqual(len({t.sell_ts for t in result.trades}), 1)   # no trading after the target

    def test_buys_lower_then_sells_everything_at_the_target(self):
        closes = [100.0] * 10 + [99.4] * 10 + [98.9] * 10 + [99.0 + 0.02 * i for i in range(100)]
        result = run(path(closes))
        self.assertEqual(len(result.trades), 7)             # 5 at the start + 2 steps
        self.assertEqual([t.tag[:4] for t in result.trades], ["star"] * 5 + ["step"] * 2)
        self.assertAlmostEqual(result.profit, StepBuyer.target_usd, places=6)
        self.assertLess(result.trades[0].sell_price, 100.0)  # out below the first buy price

    def test_loss_limit_sells_and_stops(self):
        closes = [100.0] * 10 + [100.0 - 0.05 * i for i in range(200)] + [90.0] * 100
        result = run(path(closes))
        self.assertTrue(all(t.reason == "loss limit" for t in result.trades))
        self.assertLess(result.profit, -StepBuyer.max_loss_usd)
        self.assertGreater(result.profit, -StepBuyer.max_loss_usd - 30)
        self.assertEqual(len({t.sell_ts for t in result.trades}), 1)   # no trading after the stop

    def test_always_at_least_five_trades_and_flat(self):
        for seed in range(80):
            drift = (seed % 5 - 2) * 0.00003          # falling, flat and rising markets
            sigma = 0.0003 + 0.0003 * (seed % 4)      # calm to wild
            result = run(random_walk(1440, seed, sigma, drift))
            self.assertGreaterEqual(len(result.trades), 5, "seed %d" % seed)
            self.assertEqual(result.open_btc, 0.0, "seed %d" % seed)
            self.assertAlmostEqual(result.final_cash,
                                   START_CASH + sum(t.pnl_usd for t in result.trades), places=6)
            for trade in result.trades:                # long only, inside the window
                self.assertGreater(trade.sell_ts, trade.buy_ts)
                self.assertGreaterEqual(trade.buy_ts, result.window_start_ts)
                self.assertLessEqual(trade.sell_ts, result.window_end_ts)

    def test_never_spends_more_than_the_cash(self):
        for seed in range(20):
            result = run(random_walk(1440, seed, sigma=0.002, drift=-0.00005), max_loss_usd=None)
            spent = sum(t.size_btc * t.buy_price * 1.001 for t in result.trades)
            self.assertLessEqual(spent, START_CASH + 1e-6)

    def test_no_look_ahead(self):
        """Trades closed before a cut-off are identical when later candles are removed."""
        for seed in (3, 11, 27, 41):
            candles = random_walk(1440, seed, sigma=0.0012)
            full = run(candles)
            for cut in (300, 700, 1100):
                strategy = StepBuyer()
                market = Market(candles[:cut])
                strategy.prepare(market)
                part = replay(market, strategy, window_end_ts=full.window_end_ts)
                cut_ts = candles[cut - 1][0]
                before = [t for t in full.trades if t.sell_ts < cut_ts]
                self.assertEqual(part.trades[:len(before)], before, "seed %d cut %d" % (seed, cut))


if __name__ == "__main__":
    unittest.main()
