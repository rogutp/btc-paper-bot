#!/usr/bin/env python3
"""Back-test: replay many 24-hour windows from the recent past.

    python3 backtest.py              # last 90 days, a new 24-hour window every hour

Each window is replayed exactly as bot.py replays the last 24 hours. A window
"passes" when it meets all three conditions of the task: profitable after
fees, at least 5 trades, no BTC at the end.

The windows overlap (a new one starts every hour), so they are not
independent samples: 90 days give about 2,100 windows but only 90 separate days.
"""

import argparse
import statistics
import sys
import time
from datetime import datetime, timezone

import history
from engine import Market, replay
from strategy import StepBuyer

WINDOW = 24 * 60   # candles per window


def utc(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")


def make_windows(market, step, first_allowed=0):
    """(first, last) candle indexes of every full window, a new one each `step` minutes."""
    out = []
    last = len(market) - 1
    while last - WINDOW + 1 >= first_allowed:
        out.append((last - WINDOW + 1, last))
        last -= step
    out.reverse()
    return out


def evaluate(market, strategy, windows):
    """Replay every window. Returns one Result per window."""
    strategy.prepare(market)
    return [replay(market, strategy, first=first, last=last) for first, last in windows]


def stats(results):
    profits = [r.profit_pct for r in results]
    n = len(results)
    passed = sum(1 for r in results if r.passed)
    up = [r for r in results if r.buy_hold_pct > 0]
    down = [r for r in results if r.buy_hold_pct <= 0]
    ordered = sorted(profits)
    return {
        "windows": n,
        "pass_rate": 100.0 * passed / n,
        "pass_rate_up": 100.0 * sum(1 for r in up if r.passed) / len(up) if up else float("nan"),
        "pass_rate_down": 100.0 * sum(1 for r in down if r.passed) / len(down) if down else float("nan"),
        "up_windows": len(up),
        "down_windows": len(down),
        "mean": statistics.mean(profits),
        "median": statistics.median(profits),
        "worst": ordered[0],
        "p5": ordered[int(0.05 * (n - 1))],
        "best": ordered[-1],
        "trades": statistics.mean(len(r.trades) for r in results),
        "buy_hold_mean": statistics.mean(r.buy_hold_pct for r in results),
    }


def print_stats(title, results, out=sys.stdout):
    s = stats(results)
    out.write("%s\n" % title)
    out.write("  period:            %s -> %s UTC\n" % (
        utc(results[0].window_start_ts), utc(results[-1].window_end_ts)))
    out.write("  windows:           %d (24 h each)\n" % s["windows"])
    out.write("  PASS (all 3 rules): %.1f%%\n" % s["pass_rate"])
    out.write("    when BTC rose over the window:  %.1f%% of %d windows\n" % (s["pass_rate_up"], s["up_windows"]))
    out.write("    when BTC fell over the window:  %.1f%% of %d windows\n" % (s["pass_rate_down"], s["down_windows"]))
    out.write("  profit per window: mean %+.3f%%, median %+.3f%%\n" % (s["mean"], s["median"]))
    out.write("                     worst %+.2f%%, worst 5%% below %+.2f%%, best %+.2f%%\n" % (
        s["worst"], s["p5"], s["best"]))
    out.write("  trades per window: %.1f on average\n" % s["trades"])
    out.write("  buy and hold:      mean %+.3f%% per window\n\n" % s["buy_hold_mean"])
    return s


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--days", type=int, default=90, help="days of history (default 90)")
    parser.add_argument("--step", type=int, default=60, help="minutes between window starts (default 60)")
    parser.add_argument("--recent-days", type=int, default=30,
                        help="size of the newest part reported separately (default 30)")
    args = parser.parse_args(argv)

    strategy = StepBuyer()
    warmup_days = 1 + strategy.warmup_minutes // 1440
    candles = history.update(args.days + warmup_days)
    market = Market(candles)
    windows = make_windows(market, args.step, first_allowed=warmup_days * 1440)

    started = time.time()
    results = evaluate(market, strategy, windows)
    print("Strategy: %s" % strategy.name)
    print("History:  %d one-minute candles, %s -> %s UTC  (%.0f s)\n" % (
        len(market), utc(market.ts[0]), utc(market.ts[-1] + 60), time.time() - started))

    split_ts = market.ts[-1] + 60 - args.recent_days * 86400
    older = [r for r in results if r.window_end_ts <= split_ts]
    recent = [r for r in results if r.window_start_ts >= split_ts]
    print_stats("ALL %d days" % args.days, results)
    if older and recent:
        print_stats("Older part (used for choosing parameters)", older)
        print_stats("Newest %d days (not used for choosing parameters)" % args.recent_days, recent)
    return 0


if __name__ == "__main__":
    sys.exit(main())
