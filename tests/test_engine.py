"""Checks of the paper account and the replay rules. Run: python3 -m unittest discover -s tests -v"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from engine import FEE_RATE, START_CASH, Buy, Market, SellAll, replay  # noqa: E402
from strategy import Strategy  # noqa: E402


def candles(prices, start=1_700_000_000):
    """One candle per (open, high, low, close) tuple, one minute apart."""
    return [(start + 60 * i, o, h, l, c, 1.0) for i, (o, h, l, c) in enumerate(prices)]


def flat(price, n):
    return [(price, price, price, price)] * n


class Script(Strategy):
    """Returns fixed orders at given candle indexes; optional fixed limit price."""

    def __init__(self, orders, limit=None):
        self.orders, self.limit = orders, limit

    def decide(self, i, account, minutes_left):
        return self.orders.get(i, [])

    def limit_price(self, account):
        return self.limit


class EngineRules(unittest.TestCase):
    def test_no_trades_keeps_cash(self):
        result = replay(Market(candles(flat(100.0, 10))), Strategy())
        self.assertEqual(result.trades, [])
        self.assertEqual(result.final_cash, START_CASH)
        self.assertEqual(result.open_btc, 0.0)

    def test_buy_fills_at_next_open_and_pays_fee(self):
        prices = flat(100.0, 3) + [(101.0, 101.0, 101.0, 101.0)] + flat(101.0, 3)
        result = replay(Market(candles(prices)), Script({2: [Buy(START_CASH, "t")]}))
        trade = result.trades[0]
        self.assertEqual(trade.buy_price, 101.0)           # open of candle 3, not close of candle 2
        self.assertAlmostEqual(trade.size_btc, START_CASH / (101.0 * (1 + FEE_RATE)))
        # bought and sold at the same price: the loss is exactly the two fees
        self.assertAlmostEqual(trade.pnl_usd, -trade.fees_usd)
        self.assertAlmostEqual(trade.fees_usd, 2 * trade.size_btc * 101.0 * FEE_RATE)
        self.assertAlmostEqual(result.final_cash, START_CASH + trade.pnl_usd)

    def test_limit_order_fills_at_its_price(self):
        prices = flat(100.0, 4) + [(100.0, 103.0, 100.0, 102.0)] + flat(102.0, 3)
        result = replay(Market(candles(prices)), Script({1: [Buy(START_CASH, "t")]}, limit=101.0))
        trade = result.trades[0]
        self.assertEqual(trade.reason, "profit target")
        self.assertEqual(trade.sell_price, 101.0)          # the limit price, not the candle high
        self.assertGreater(result.final_cash, START_CASH)

    def test_sell_all_fills_at_next_open(self):
        prices = flat(100.0, 3) + [(100.0, 100.0, 97.0, 97.5), (96.0, 96.0, 96.0, 96.0)] + flat(96.0, 3)
        script = Script({1: [Buy(START_CASH, "t")], 3: [SellAll("loss limit")]})
        trade = replay(Market(candles(prices)), script).trades[0]
        self.assertEqual(trade.reason, "loss limit")
        self.assertEqual(trade.sell_price, 96.0)           # next open, not the close it was decided at

    def test_every_lot_is_one_trade(self):
        prices = flat(100.0, 3) + flat(99.0, 3) + [(99.0, 101.0, 99.0, 100.5)] + flat(100.5, 3)
        script = Script({0: [Buy(1000.0, "a")], 3: [Buy(2000.0, "b")], 4: [Buy(500.0, "c")]}, limit=100.4)
        result = replay(Market(candles(prices)), script)
        self.assertEqual([t.tag for t in result.trades], ["a", "b", "c"])
        self.assertEqual([t.buy_price for t in result.trades], [100.0, 99.0, 99.0])
        self.assertTrue(all(t.sell_price == 100.4 for t in result.trades))
        self.assertAlmostEqual(result.final_cash, START_CASH + sum(t.pnl_usd for t in result.trades))
        self.assertEqual(result.open_btc, 0.0)

    def test_cannot_spend_more_than_the_cash(self):
        script = Script({0: [Buy(8000.0, "a")], 1: [Buy(8000.0, "b")], 2: [Buy(8000.0, "c")]})
        result = replay(Market(candles(flat(100.0, 8))), script)
        self.assertEqual(len(result.trades), 2)            # third buy: no cash left
        spent = sum(t.size_btc * t.buy_price * (1 + FEE_RATE) for t in result.trades)
        self.assertAlmostEqual(spent, START_CASH)

    def test_open_position_is_sold_at_the_last_close(self):
        prices = flat(100.0, 5) + [(100.0, 100.5, 99.5, 100.2)]
        result = replay(Market(candles(prices)), Script({1: [Buy(START_CASH, "t")]}))
        trade = result.trades[0]
        self.assertEqual(trade.reason, "end of window")
        self.assertEqual(trade.sell_price, 100.2)
        self.assertEqual(result.open_btc, 0.0)

    def test_no_buy_on_the_last_candle(self):
        result = replay(Market(candles(flat(100.0, 5))), Script({3: [Buy(START_CASH, "t")]}))
        self.assertEqual(result.trades, [])

    def test_buy_and_hold_pays_both_fees(self):
        result = replay(Market(candles(flat(100.0, 5))), Strategy())
        self.assertAlmostEqual(result.buy_hold_cash, START_CASH * (1 - FEE_RATE) / (1 + FEE_RATE))


if __name__ == "__main__":
    unittest.main()
