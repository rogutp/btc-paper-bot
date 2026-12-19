"""Replay engine and paper account.

The engine walks through 1-minute candles in time order, exactly as a live
bot would see them, and keeps the paper account. Rules it enforces:

* Decisions are made at the close of a candle, from data up to that close.
* A market order decided at a close is filled at the open of the next candle.
* A position can be built from several buys ("lots"). Every lot is one trade:
  it has its own buy and it is closed by a sell.
* The strategy may keep one resting limit order: "sell everything at price P".
  It fills at P when a candle trades at or above P. After a buy the order
  starts working from the next candle (the candle's high may have come before
  the bot could place the order - so that candle is not used).
* Every buy and every sell pays the fee (0.1% of the traded amount).
* Long only: it can only sell BTC it has bought. No leverage: it can only
  spend cash it has.
* At the last candle of the window everything still open is sold at the close.
"""

from collections import namedtuple

FEE_RATE = 0.001        # 0.1% on every buy and every sell
START_CASH = 10_000.0   # paper USD
MINUTE = 60

# A closed trade: one buy and the sell that closed it.
Trade = namedtuple(
    "Trade",
    "buy_ts buy_price sell_ts sell_price size_btc fees_usd pnl_usd tag reason",
)

# An open lot. cost_usd is what left the account: BTC value plus the buy fee.
Lot = namedtuple("Lot", "buy_ts buy_price btc cost_usd fee_usd tag")

# Orders a strategy can return. Both are filled at the open of the next candle.
Buy = namedtuple("Buy", "usd tag")          # spend this many USD, fee included
SellAll = namedtuple("SellAll", "reason")   # sell every open lot


class Account:
    """Paper account: cash, open lots and closed trades."""

    def __init__(self, start_cash=START_CASH, fee_rate=FEE_RATE):
        self.start_cash = start_cash
        self.fee_rate = fee_rate
        self.cash = start_cash
        self.lots = []
        self.trades = []

    @property
    def btc(self):
        return sum(lot.btc for lot in self.lots)

    def value_if_sold(self, price):
        """Account value in USD if everything were sold at `price`, sell fee paid."""
        return self.cash + self.btc * price * (1.0 - self.fee_rate)

    def price_for_profit(self, profit_usd):
        """Price at which selling everything leaves start_cash + profit_usd."""
        return (self.start_cash + profit_usd - self.cash) / (self.btc * (1.0 - self.fee_rate))

    def buy(self, ts, price, usd, tag=""):
        usd = min(usd, self.cash)                 # no leverage
        if usd <= 0.0:
            return
        btc = usd / (price * (1.0 + self.fee_rate))
        self.cash -= usd
        self.lots.append(Lot(ts, price, btc, usd, usd - btc * price, tag))

    def sell_all(self, ts, price, reason):
        for lot in self.lots:
            proceeds = lot.btc * price
            fee = proceeds * self.fee_rate
            self.cash += proceeds - fee
            self.trades.append(Trade(lot.buy_ts, lot.buy_price, ts, price, lot.btc,
                                     lot.fee_usd + fee, proceeds - fee - lot.cost_usd,
                                     lot.tag, reason))
        self.lots = []


class Market:
    """Candles split into columns, oldest first."""

    def __init__(self, candles):
        self.ts = [c[0] for c in candles]
        self.open = [c[1] for c in candles]
        self.high = [c[2] for c in candles]
        self.low = [c[3] for c in candles]
        self.close = [c[4] for c in candles]
        self.volume = [c[5] for c in candles]

    def __len__(self):
        return len(self.ts)


class Result:
    def __init__(self, trades, start_cash, final_cash, open_btc, buy_hold_cash,
                 window_start_ts, window_end_ts, candles_used):
        self.trades = trades
        self.start_cash = start_cash
        self.final_cash = final_cash
        self.open_btc = open_btc
        self.buy_hold_cash = buy_hold_cash
        self.window_start_ts = window_start_ts
        self.window_end_ts = window_end_ts
        self.candles_used = candles_used

    @property
    def profit(self):
        return self.final_cash - self.start_cash

    @property
    def profit_pct(self):
        return 100.0 * self.profit / self.start_cash

    @property
    def buy_hold_pct(self):
        return 100.0 * (self.buy_hold_cash - self.start_cash) / self.start_cash

    def checks(self, min_trades=5):
        """The three conditions of the task, as (label, passed) pairs."""
        return [
            ("profitable after fees", self.final_cash > self.start_cash),
            ("at least %d trades" % min_trades, len(self.trades) >= min_trades),
            ("flat at the end (0 BTC)", self.open_btc == 0.0),
        ]

    @property
    def passed(self):
        return all(ok for _, ok in self.checks())


def replay(market, strategy, first=0, last=None, start_cash=START_CASH, fee_rate=FEE_RATE,
           window_end_ts=None):
    """Trade candles first..last (inclusive) and return a Result.

    At the close of every candle i the engine calls
        strategy.decide(i, account, minutes_left)  -> list of Buy / SellAll
    The strategy may look at market data up to index i only.

    After the orders are filled at the next open the engine asks
        strategy.limit_price(account)              -> price or None
    for the resting "sell everything" limit order. It gets the account only,
    no market data, so the limit cannot depend on the candle it may fill in.
    """
    ts, open_, high, close = market.ts, market.open, market.high, market.close
    if last is None:
        last = len(ts) - 1
    if window_end_ts is None:
        window_end_ts = ts[last] + MINUTE

    account = Account(start_cash, fee_rate)
    orders = []   # decided at the previous close

    for i in range(first, last + 1):
        t = ts[i]

        # 1. Market orders decided at the previous close fill at this open.
        lots_before = len(account.lots)
        for order in orders:
            if isinstance(order, SellAll):
                account.sell_all(t, open_[i], order.reason)
            elif i < last:                      # a buy on the last candle would be pointless
                account.buy(t, open_[i], order.usd, order.tag)
        orders = []
        bought_now = len(account.lots) > lots_before

        # 2. Resting limit order: sell everything at the strategy's price.
        if account.lots and not bought_now:
            limit = strategy.limit_price(account)
            if limit is not None and high[i] >= limit:
                account.sell_all(t, limit, "profit target")

        # 3. Last candle of the window: sell whatever is open at the close.
        if i == last:
            if account.lots:
                account.sell_all(t + MINUTE, close[i], "end of window")
            break

        # 4. Decisions at the close of this candle.
        minutes_left = (window_end_ts - (t + MINUTE)) // MINUTE
        orders = strategy.decide(i, account, minutes_left) or []

    # Buy-and-hold over the same candles, paying the same fees.
    held = start_cash / (open_[first] * (1.0 + fee_rate))
    buy_hold_cash = held * close[last] * (1.0 - fee_rate)

    return Result(account.trades, start_cash, account.cash, account.btc, buy_hold_cash,
                  ts[first], window_end_ts, last - first + 1)
