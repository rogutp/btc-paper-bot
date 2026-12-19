"""Trading strategies.

A strategy is asked two things by the engine:

* at the close of every candle: "any orders?"  -> decide()
* while it holds BTC: "at what price do you sell everything?" -> limit_price()

It may only read market data up to the candle it is asked about.
"""

from engine import Buy, SellAll


class Strategy:
    """Base class. Holds cash and never trades."""

    name = "hold cash"
    warmup_minutes = 0   # history needed before the window (none: no indicators)

    def prepare(self, market):
        """Called once with all candles before the replay starts."""
        self.market = market

    def decide(self, i, account, minutes_left):
        """Orders to fill at the next open: a list of engine.Buy / engine.SellAll.

        `i` is the index of the candle that has just closed.
        """
        return []

    def limit_price(self, account):
        """Price of the resting "sell everything" order, or None for no order."""
        return None


class StepBuyer(Strategy):
    """Buy in steps as the price falls, sell everything at a small profit, then stop.

    1. Start: buy `first_fraction` of the balance in `first_lots` equal lots,
       one per minute.
    2. Each time the price closes another `step` below the first buy price,
       buy one more lot of `step_fraction` of the balance (at most `steps` times).
       Buying lower pulls the average cost down, so a smaller rebound is
       enough to get back above it.
    3. Keep one limit order: sell everything at the price where the whole
       account is `target_usd` above its starting balance, fees included.
       When it fills, the day is green and the bot stops trading.
    4. Loss limit: if the account is `max_loss_usd` below its starting balance
       at a candle close, sell everything and stop for the day.
    5. Whatever is still open at the end of the window is sold.

    Every lot is one trade, so the first step alone gives the 5 trades the
    task asks for. There are no indicators and no price forecasts.
    """

    name = "buy in steps on the way down, sell all at a small profit, stop"

    first_fraction = 0.20    # share of the starting balance bought at the start
    first_lots = 5           # ... split into this many lots, one per minute
    steps = 4                # further buys on the way down
    step = 0.005             # one more buy for every 0.5% below the first buy price
    step_fraction = 0.20     # share of the starting balance per further buy
    target_usd = 2.0         # sell everything when the account is this much up (None: no target)
    max_loss_usd = 300.0     # sell everything when the account is this much down (None: off)
    risk_scale = 1.0         # multiplies every lot size (1.0 = normal, 0.5 = half risk)

    def __init__(self, **overrides):
        for key, value in overrides.items():
            if not hasattr(type(self), key):
                raise TypeError("unknown parameter: %s" % key)
            setattr(self, key, value)

    def decide(self, i, account, minutes_left):
        if account.trades and not account.lots:
            return []                                    # sold everything earlier: done for the day

        bought = len(account.lots)
        if bought < self.first_lots:                     # still building the first position
            usd = account.start_cash * self.first_fraction * self.risk_scale / self.first_lots
            return [Buy(usd, "start %d/%d" % (bought + 1, self.first_lots))]

        close = self.market.close[i]
        if self.max_loss_usd is not None and \
                account.value_if_sold(close) <= account.start_cash - self.max_loss_usd:
            return [SellAll("loss limit")]

        orders = []
        first_price = account.lots[0].buy_price
        steps_done = bought - self.first_lots
        while steps_done < self.steps and close <= first_price * (1.0 - self.step * (steps_done + 1)):
            steps_done += 1
            usd = account.start_cash * self.step_fraction * self.risk_scale
            orders.append(Buy(usd, "step %d/%d, -%.1f%%" % (steps_done, self.steps,
                                                           100 * self.step * steps_done)))
        return orders

    def limit_price(self, account):
        if len(account.lots) < self.first_lots:
            return None                                  # first position not complete yet
        if self.target_usd is None:
            return None                                  # no target: hold until the end
        return account.price_for_profit(self.target_usd)
