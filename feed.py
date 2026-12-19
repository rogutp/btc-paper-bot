"""Public BTC price feeds. No API keys, standard library only.

A candle is a tuple: (ts, open, high, low, close, volume)
`ts` is the start of the minute as Unix seconds (UTC).

Primary source: Coinbase Exchange BTC-USD.
Fallback:       Binance BTCUSDT (used only if Coinbase cannot be reached).
"""

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

USER_AGENT = "btc-paper-bot/1.0 (public market data; no auth)"
MINUTE = 60


def _get_json(url, retries=5, timeout=20):
    """GET a JSON document. Retries on rate limits and temporary errors."""
    last_error = None
    for attempt in range(retries):
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            last_error = error
            # 4xx other than "too many requests" will not get better by retrying.
            if error.code not in (429, 500, 502, 503, 504):
                raise
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            last_error = error
        time.sleep(1.5 * (attempt + 1))
    raise RuntimeError("could not fetch %s: %s" % (url, last_error))


def _iso(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_coinbase(start_ts, end_ts, product="BTC-USD", pause=0.12, progress=None):
    """1-minute candles with start time in [start_ts, end_ts). Oldest first.

    Coinbase returns at most 300 candles per request, newest first, as
    [time, low, high, open, close, volume]. Minutes without any trade are
    simply missing from the response.
    """
    base = "https://api.exchange.coinbase.com/products/%s/candles" % product
    by_ts = {}
    chunk = 300 * MINUTE
    cursor = start_ts
    while cursor < end_ts:
        chunk_end = min(cursor + chunk, end_ts)
        query = urllib.parse.urlencode(
            {"granularity": MINUTE, "start": _iso(cursor), "end": _iso(chunk_end)}
        )
        for row in _get_json(base + "?" + query):
            ts, low, high, open_, close, volume = row[:6]
            ts = int(ts)
            if start_ts <= ts < end_ts:
                by_ts[ts] = (ts, float(open_), float(high), float(low), float(close), float(volume))
        if progress:
            progress(chunk_end)
        cursor = chunk_end
        time.sleep(pause)
    return [by_ts[ts] for ts in sorted(by_ts)]


def fetch_binance(start_ts, end_ts, symbol="BTCUSDT", pause=0.12, progress=None):
    """Same contract as fetch_coinbase, from Binance spot klines."""
    base = "https://api.binance.com/api/v3/klines"
    by_ts = {}
    cursor = start_ts
    while cursor < end_ts:
        query = urllib.parse.urlencode(
            {
                "symbol": symbol,
                "interval": "1m",
                "startTime": cursor * 1000,
                "endTime": end_ts * 1000 - 1,
                "limit": 1000,
            }
        )
        rows = _get_json(base + "?" + query)
        if not rows:
            break
        for row in rows:
            ts = int(row[0]) // 1000
            if start_ts <= ts < end_ts:
                by_ts[ts] = (ts, float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5]))
        cursor = int(rows[-1][0]) // 1000 + MINUTE
        if progress:
            progress(cursor)
        time.sleep(pause)
    return [by_ts[ts] for ts in sorted(by_ts)]


SOURCES = {
    "coinbase": ("Coinbase Exchange BTC-USD", fetch_coinbase),
    "binance": ("Binance BTCUSDT", fetch_binance),
}


def fetch_candles(start_ts, end_ts, source="auto", progress=None):
    """Return (source_label, candles). With source="auto" try Coinbase, then Binance."""
    order = ["coinbase", "binance"] if source == "auto" else [source]
    errors = []
    for name in order:
        label, fetch = SOURCES[name]
        try:
            candles = fetch(start_ts, end_ts, progress=progress)
        except Exception as error:  # noqa: BLE001 - any failure moves on to the next source
            errors.append("%s: %s" % (label, error))
            continue
        if candles:
            return label, candles
        errors.append("%s: no candles returned" % label)
    raise RuntimeError("no price feed available (" + "; ".join(errors) + ")")
