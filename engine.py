"""Replay engine and paper account.

The engine walks through 1-minute candles in time order, exactly as a live
bot would see them, and keeps the paper account. Rules it enforces:

* Decisions are made at the close of a candle, from data up to that close.
* A market order decided at a close is filled at the open of the next candle.
* A take-profit is a resting limit order: it fills at its price when a later
  candle trades at or above it.
* Every buy and every sell pays the fee (0.1% of the traded amount).
* Long only: it can only sell BTC it has bought. No leverage.
* At the last candle of the window any open position is sold at the close.
"""

from collections import namedtuple

FEE_RATE = 0.001        # 0.1% on every buy and every sell
START_CASH = 10_000.0   # paper USD
MINUTE = 60

Trade = namedtuple(
    "Trade",
    "buy_ts buy_price sell_ts sell_price size_btc fees_usd pnl_usd tag reason",
)

# What a strategy returns when it wants to buy.
#   fraction       share of the current cash to spend (0..1], fee included
#   take_profit    limit sell this far above the entry price (0.004 = +0.4%)
#   stop_loss      sell at market when a candle closes this far below the entry
#   max_hold_min   sell at market after this many minutes
#   tag            free text shown in the trade list
Order = namedtuple("Order", "fraction take_profit stop_loss max_hold_min tag")


class Session:
    """What the strategy is told about the run so far (updated by the engine)."""

    __slots__ = ("trades", "pnl_usd", "minutes_left", "last_exit_index", "last_exit_pnl")

    def __init__(self):
        self.trades = 0             # closed trades so far
        self.pnl_usd = 0.0          # realised profit or loss so far, after fees
        self.minutes_left = 0       # minutes from this candle close to the end of the window
        self.last_exit_index = -1   # candle index of the last sell (-1: none yet)
        self.last_exit_pnl = 0.0    # profit or loss of the last closed trade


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

    `strategy.entry(i, session)` is called at the close of candle i while the
    account is flat. It may look at market data up to index i only, and
    returns an Order or None.
    """
    ts, open_, high, close = market.ts, market.open, market.high, market.close
    if last is None:
        last = len(ts) - 1
    if window_end_ts is None:
        window_end_ts = ts[last] + MINUTE

    cash = start_cash
    btc = 0.0
    trades = []
    session = Session()

    # open position
    entry_ts = entry_price = buy_fee = 0.0
    take_profit_price = stop_price = 0.0
    deadline_ts = 0
    tag = ""

    pending_buy = None    # Order decided at the previous close
    pending_sell = None   # exit reason decided at the previous close

    for i in range(first, last + 1):
        t = ts[i]

        # 1. Market orders decided at the previous close fill at this open.
        if pending_sell is not None:
            price = open_[i]
            proceeds = btc * price
            fee = proceeds * fee_rate
            cash += proceeds - fee
            trades.append(Trade(entry_ts, entry_price, t, price, btc, buy_fee + fee,
                                proceeds - fee - btc * entry_price - buy_fee, tag, pending_sell))
            btc = 0.0
            pending_sell = None
        elif pending_buy is not None:
            order = pending_buy
            price = open_[i]
            budget = cash * order.fraction
            btc = budget / (price * (1.0 + fee_rate))
            buy_fee = btc * price * fee_rate
            cash -= btc * price + buy_fee
            entry_ts, entry_price, tag = t, price, order.tag
            take_profit_price = price * (1.0 + order.take_profit)
            stop_price = price * (1.0 - order.stop_loss)
            deadline_ts = t + order.max_hold_min * MINUTE
            pending_buy = None

        # 2. Resting take-profit limit order.
        if btc > 0.0 and high[i] >= take_profit_price:
            price = take_profit_price
            proceeds = btc * price
            fee = proceeds * fee_rate
            cash += proceeds - fee
            trades.append(Trade(entry_ts, entry_price, t, price, btc, buy_fee + fee,
                                proceeds - fee - btc * entry_price - buy_fee, tag, "take-profit"))
            btc = 0.0

        # 3. Last candle of the window: sell whatever is open at the close.
        if i == last:
            if btc > 0.0:
                price = close[i]
                proceeds = btc * price
                fee = proceeds * fee_rate
                cash += proceeds - fee
                trades.append(Trade(entry_ts, entry_price, t + MINUTE, price, btc, buy_fee + fee,
                                    proceeds - fee - btc * entry_price - buy_fee, tag, "end of window"))
                btc = 0.0
            break

        # 4. Decisions at the close of this candle.
        if btc > 0.0:
            if close[i] <= stop_price:
                pending_sell = "stop-loss"
            elif t + MINUTE >= deadline_ts:
                pending_sell = "time limit"
        else:
            if len(trades) != session.trades:          # a position was closed on this candle
                session.trades = len(trades)
                session.pnl_usd = cash - start_cash
                session.last_exit_index = i
                session.last_exit_pnl = trades[-1].pnl_usd
            session.minutes_left = (window_end_ts - (t + MINUTE)) // MINUTE
            pending_buy = strategy.entry(i, session)

    # Buy-and-hold over the same candles, paying the same fees.
    held = start_cash / (open_[first] * (1.0 + fee_rate))
    buy_hold_cash = held * close[last] * (1.0 - fee_rate)

    return Result(trades, start_cash, cash, btc, buy_hold_cash,
                  ts[first], window_end_ts, last - first + 1)
