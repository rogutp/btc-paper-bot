#!/usr/bin/env python3
"""BTC paper-trading bot: replays the last 24 hours and prints the result.

    python3 bot.py

No arguments are needed. The window is always the 24 hours before the moment
the command runs. Prices are 1-minute BTC-USD candles from a public feed.
"""

import argparse
import csv
import sys
import time
from datetime import datetime, timezone

import feed
import geo
from engine import FEE_RATE, START_CASH, Market, replay
from strategy import StepBuyer

WINDOW_HOURS = 24
MINUTE = 60


def utc(ts, fmt="%Y-%m-%d %H:%M"):
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime(fmt)


def parse_time(text):
    """'2026-12-19T10:30' (UTC) -> Unix seconds."""
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.timestamp())


def load_csv(path):
    """Candles from a CSV file with columns ts,open,high,low,close,volume."""
    candles = []
    with open(path, newline="") as handle:
        for row in csv.reader(handle):
            if not row or not row[0].isdigit():
                continue
            candles.append((int(row[0]),) + tuple(float(x) for x in row[1:6]))
    return candles


def default_strategy(risk_scale=1.0, target_usd=None):
    params = {"risk_scale": risk_scale}
    if target_usd is not None:
        params["target_usd"] = target_usd if target_usd > 0 else None
    return StepBuyer(**params)


def run(end_ts, strategy, source="auto", candles_file=None):
    """Fetch the window ending at end_ts, replay it, return (result, feed label)."""
    start_ts = end_ts - WINDOW_HOURS * 3600
    fetch_from = start_ts - strategy.warmup_minutes * MINUTE
    if candles_file:
        label = "file " + candles_file
        candles = [c for c in load_csv(candles_file) if fetch_from <= c[0] < end_ts]
    else:
        label, candles = feed.fetch_candles(fetch_from, end_ts, source=source)
    first = next((i for i, c in enumerate(candles) if c[0] >= start_ts), None)
    if first is None or len(candles) - first < 60:
        raise SystemExit("Not enough candles for the window from " + label)
    market = Market(candles)
    strategy.prepare(market)
    return replay(market, strategy, first=first), label


def print_report(result, label, run_ts, strategy, out=sys.stdout, geo_note=None):
    w = out.write
    w("BTC paper-trading bot - replay of the last %d hours\n" % WINDOW_HOURS)
    w("Run at:    %s UTC\n" % utc(run_ts))
    w("Window:    %s UTC -> %s UTC\n" % (utc(result.window_start_ts), utc(result.window_end_ts)))
    w("Feed:      %s, 1-minute candles (%d candles)\n" % (label, result.candles_used))
    w("Strategy:  %s\n" % strategy.name)
    w("           target %s, loss limit %s\n" % (
        "+%.2f USD for the day" % strategy.target_usd if strategy.target_usd is not None
        else "none (hold until the end)",
        "-%.0f USD" % strategy.max_loss_usd if strategy.max_loss_usd is not None else "off"))
    if geo_note:
        w("Geo:       %s\n" % geo_note)
    w("Start:     %s USD, fee %.1f%% on every buy and every sell\n\n" % (
        format(result.start_cash, ",.2f"), FEE_RATE * 100))

    w("Trades (times in UTC)\n")
    header = "%3s  %-11s %11s  %-11s %11s  %10s %9s %10s  %s\n" % (
        "#", "buy time", "buy price", "sell time", "sell price", "size BTC", "fees USD", "P/L USD", "exit")
    w(header)
    w("-" * (len(header) - 1) + "\n")
    if not result.trades:
        w("  (no trades)\n")
    for n, t in enumerate(result.trades, 1):
        w("%3d  %-11s %11s  %-11s %11s  %10.6f %9.2f %+10.2f  %s%s\n" % (
            n, utc(t.buy_ts, "%m-%d %H:%M"), format(t.buy_price, ",.2f"),
            utc(t.sell_ts, "%m-%d %H:%M"), format(t.sell_price, ",.2f"),
            t.size_btc, t.fees_usd, t.pnl_usd, t.reason,
            " [%s]" % t.tag if t.tag else ""))

    wins = sum(1 for t in result.trades if t.pnl_usd > 0)
    w("\nTotals\n")
    w("  Trades:         %d (%d with a profit, %d with a loss)\n" % (
        len(result.trades), wins, len(result.trades) - wins))
    w("  Fees paid:      %s USD\n" % format(sum(t.fees_usd for t in result.trades), ",.2f"))
    w("  Final balance:  %s USD\n" % format(result.final_cash, ",.2f"))
    w("  Profit:         %+.2f USD (%+.3f%%)\n" % (result.profit, result.profit_pct))
    w("  Buy and hold:   %+.2f USD (%+.3f%%) over the same window, fees included\n" % (
        result.buy_hold_cash - result.start_cash, result.buy_hold_pct))
    w("  BTC held at the end: %.8f\n" % result.open_btc)

    w("\nChecks\n")
    for text, ok in result.checks():
        w("  [%s] %s\n" % ("PASS" if ok else "FAIL", text))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--end", help="replay the 24 hours before this UTC time "
                        "(default: now), e.g. 2026-12-19T10:30")
    parser.add_argument("--source", default="auto", choices=["auto", "coinbase", "binance"],
                        help="price feed (default: Coinbase, then Binance)")
    parser.add_argument("--candles-file", help="read candles from a CSV file instead of the network")
    parser.add_argument("--target", type=float, metavar="USD",
                        help="profit target for the day in USD (default %.0f); a bigger target "
                             "is reached less often; 0 = no target" % StepBuyer.target_usd)
    parser.add_argument("--geo", action="store_true",
                        help="optional geopolitics switch: half size after a large move in gold (see geo.py)")
    args = parser.parse_args(argv)

    run_ts = int(time.time())
    end_ts = parse_time(args.end) if args.end else run_ts
    end_ts -= end_ts % MINUTE

    geo_note, risk_scale = None, 1.0
    if args.geo:
        change = geo.fetch_change(end_ts - WINDOW_HOURS * 3600)
        geo_note = geo.describe(change)
        if geo.is_stress(change):
            risk_scale = geo.RISK_SCALE

    strategy = default_strategy(risk_scale, args.target)
    result, label = run(end_ts, strategy, source=args.source, candles_file=args.candles_file)
    print_report(result, label, run_ts, strategy, geo_note=geo_note)
    return 0


if __name__ == "__main__":
    sys.exit(main())
