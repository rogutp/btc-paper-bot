"""Trading strategies.

A strategy answers one question, asked by the engine at the close of a candle
while the account holds no BTC: "do you want to buy now?".
It may only read market data up to the candle it is asked about.
"""


class Strategy:
    """Base class. Holds cash and never trades."""

    name = "hold cash"
    warmup_minutes = 0   # history needed before the window, for indicators only

    def prepare(self, market):
        """Called once with all candles before the replay starts."""
        self.market = market

    def entry(self, i, trades_done, pnl_usd, minutes_left):
        """Return an engine.Order to buy at the next open, or None."""
        return None
