"""Optional "geopolitics" risk switch (off by default, turned on with --geo).

Idea: BTC behaves worse right after geopolitical shocks. A bot needs a number
for "is there a shock right now" that is free, needs no API key and has a
history to test against. Gold is the classic flight-to-safety asset, and the
same public feed that gives BTC prices also gives tokenised gold (PAXG-USD).

Rule: if gold moved more than 1% (up or down) in the 24 hours before the
window starts, the bot trades at half size for that window.

The signal only uses gold prices from before the window, so it cannot look
ahead. If gold prices cannot be fetched the switch does nothing and the bot
says so.
"""

import bisect

import feed

PRODUCT = "PAXG-USD"
LOOKBACK_HOURS = 24
THRESHOLD = 0.010      # 1% move in gold over the lookback
RISK_SCALE = 0.5       # trade at half size after such a move
MINUTE = 60


class GoldPrices:
    """Gold closes by time, for asking "what was the last price before T"."""

    def __init__(self, candles):
        self.ts = [c[0] for c in candles]
        self.close = [c[4] for c in candles]

    def before(self, ts):
        """Last close of a candle that finished at or before ts (None if no data)."""
        k = bisect.bisect_right(self.ts, ts - MINUTE) - 1
        return self.close[k] if k >= 0 else None

    def change_before(self, ts, hours=LOOKBACK_HOURS):
        """Relative gold move over the `hours` before ts, or None without data."""
        old, new = self.before(ts - hours * 3600), self.before(ts)
        if old is None or new is None or old <= 0:
            return None
        return new / old - 1.0


def is_stress(change):
    return change is not None and abs(change) >= THRESHOLD


def fetch_change(window_start_ts):
    """Gold move over the 24 hours before the window, from the live feed.

    Returns None when the feed cannot be reached or has no data.
    """
    try:
        candles = feed.fetch_coinbase(window_start_ts - (LOOKBACK_HOURS + 2) * 3600,
                                      window_start_ts, product=PRODUCT)
    except Exception:  # noqa: BLE001 - the switch must never stop the bot
        return None
    return GoldPrices(candles).change_before(window_start_ts)


def describe(change):
    if change is None:
        return "no gold prices available -> switch ignored, normal size"
    if is_stress(change):
        return "gold moved %+.2f%% in the %d h before the window -> half size" % (
            100 * change, LOOKBACK_HOURS)
    return "gold moved %+.2f%% in the %d h before the window -> normal size" % (
        100 * change, LOOKBACK_HOURS)
