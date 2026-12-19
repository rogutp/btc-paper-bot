"""Trading strategies.

A strategy answers one question, asked by the engine at the close of a candle
while the account holds no BTC: "do you want to buy now?".
It may only read market data up to the candle it is asked about.
"""

from collections import deque

from engine import Order


class Strategy:
    """Base class. Holds cash and never trades."""

    name = "hold cash"
    warmup_minutes = 0   # history needed before the window, for indicators only

    def prepare(self, market):
        """Called once with all candles before the replay starts."""
        self.market = market

    def entry(self, i, session):
        """Return an engine.Order to buy at the next open, or None.

        `i` is the index of the candle that has just closed; `session` is an
        engine.Session with the number of closed trades, the profit so far and
        the minutes left in the window.
        """
        return None


def rolling_max(values, window):
    """Highest of the last `window` values at each position (including it)."""
    out, queue = [], deque()   # queue holds indexes; their values decrease
    for i, value in enumerate(values):
        while queue and values[queue[-1]] <= value:
            queue.pop()
        queue.append(i)
        if queue[0] <= i - window:
            queue.popleft()
        out.append(values[queue[0]])
    return out


class DipBuyer(Strategy):
    """Buy after a sharp short-term drop, sell on the rebound.

    Buy  when the last close is at least `dip` below the highest close of the
         last `lookback_min` minutes and the last candle closed up (the fall
         has paused).
    Sell at +`take_profit` (limit order), or when a candle closes `stop_loss`
         below the entry, or after `max_hold_min` minutes, or at the end of
         the window - whichever comes first.

    The task needs at least `min_trades` closed trades and a flat account at
    the end. If the signal has not produced enough trades when time is running
    out, the bot makes the missing trades as short, small "filler" trades.
    Signal trades are only opened while there is still time to finish them
    and the fillers that might be needed afterwards.
    """

    name = "buy the dip, sell the rebound"

    # signal
    lookback_min = 30
    dip = 0.005
    require_up_candle = True
    # exits
    take_profit = 0.004
    stop_loss = 0.010
    max_hold_min = 180
    # sizing and pacing
    fraction = 1.0                # share of cash used by a signal trade
    cooldown_min = 5              # wait after a winning exit
    cooldown_after_loss_min = 30  # wait after a losing exit
    # task rules
    min_trades = 5
    filler_fraction = 0.10
    filler_hold_min = 10
    filler_margin_min = 10

    def __init__(self, **overrides):
        for key, value in overrides.items():
            if not hasattr(type(self), key):
                raise TypeError("unknown parameter: %s" % key)
            setattr(self, key, value)

    @property
    def warmup_minutes(self):
        return self.lookback_min

    def prepare(self, market):
        self.market = market
        self.recent_high = rolling_max(market.close, self.lookback_min)
        self.signal_order = Order(self.fraction, self.take_profit, self.stop_loss,
                                  self.max_hold_min, "signal")
        self.filler_order = Order(self.filler_fraction, self.take_profit, self.stop_loss,
                                  self.filler_hold_min, "filler")

    def entry(self, i, session):
        missing = self.min_trades - session.trades
        filler_minutes = self.filler_hold_min + 1

        # Out of time for the required number of trades: make them now.
        if missing > 0 and session.minutes_left <= missing * filler_minutes + self.filler_margin_min:
            return self.filler_order

        # A signal trade needs time for its own worst case plus later fillers.
        needed_after = max(0, missing - 1) * filler_minutes + self.filler_margin_min
        if session.minutes_left < self.max_hold_min + 1 + needed_after:
            return None

        if session.last_exit_index >= 0:
            wait = self.cooldown_after_loss_min if session.last_exit_pnl < 0 else self.cooldown_min
            if i - session.last_exit_index < wait:
                return None

        close = self.market.close[i]
        if close > self.recent_high[i] * (1.0 - self.dip):
            return None
        if self.require_up_candle and close <= self.market.open[i]:
            return None
        return self.signal_order
