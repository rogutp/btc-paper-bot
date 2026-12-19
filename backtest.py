#!/usr/bin/env python3
"""Back-test: replay many 24-hour windows from the recent past.

    python3 backtest.py              # last 90 days, a new 24-hour window every hour
    python3 backtest.py --sweep      # the same for variants of the strategy (takes a minute)
    python3 backtest.py --geo        # with the optional geopolitics switch (see geo.py)
    python3 backtest.py --target 10  # another profit target; --target 0 = no target, hold to the end

Each window is replayed exactly as bot.py replays the last 24 hours. A window
"passes" when it meets all three conditions of the task: profitable after
fees, at least 5 trades, no BTC at the end.

The windows overlap (a new one starts every hour), so they are not
independent samples: 90 days give about 2,100 windows but only 90 separate days.
"""

import argparse
import statistics
import sys
from datetime import datetime, timezone

import geo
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


def evaluate(market, strategy, windows, gold=None):
    """Replay every window. Returns one Result per window.

    With `gold` (geo.GoldPrices) the geopolitics switch is on: a window that
    starts after a large move in gold is traded at half size.
    """
    strategy.prepare(market)
    if gold is None:
        return [replay(market, strategy, first=first, last=last) for first, last in windows]
    careful = StepBuyer(risk_scale=geo.RISK_SCALE, target_usd=strategy.target_usd)
    careful.prepare(market)
    results = []
    for first, last in windows:
        stress = geo.is_stress(gold.change_before(market.ts[first]))
        result = replay(market, careful if stress else strategy, first=first, last=last)
        result.geo_stress = stress
        results.append(result)
    return results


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


# Variants compared by --sweep: (group, label, strategy parameters).
VARIANTS = [
    ("How the position is built (target 2 USD, loss limit 300 USD)", [
        ("all at once at the start (100%)", dict(first_fraction=1.0, steps=0)),
        ("50% at the start + 50% at -1.0%", dict(first_fraction=0.5, steps=1, step=0.010, step_fraction=0.5)),
        ("20% + 4 x 20% every 0.25%", dict(step=0.0025)),
        ("20% + 4 x 20% every 0.5%   <- used", dict()),
        ("20% + 4 x 20% every 1.0%", dict(step=0.010)),
        ("20% + 4 x 20% every 2.0%", dict(step=0.020)),
        ("10% + 9 x 10% every 0.5%", dict(first_fraction=0.1, steps=9, step_fraction=0.1)),
        ("20% + 8 x 10% every 0.25%", dict(steps=8, step=0.0025, step_fraction=0.1)),
    ]),
    ("Profit target (account profit at which everything is sold)", [
        ("1 USD", dict(target_usd=1.0)),
        ("2 USD   <- used", dict()),
        ("5 USD", dict(target_usd=5.0)),
        ("10 USD", dict(target_usd=10.0)),
        ("20 USD", dict(target_usd=20.0)),
        ("50 USD", dict(target_usd=50.0)),
    ]),
    ("Loss limit (account loss at which everything is sold)", [
        ("none", dict(max_loss_usd=None)),
        ("500 USD", dict(max_loss_usd=500.0)),
        ("300 USD   <- used", dict()),
        ("200 USD", dict(max_loss_usd=200.0)),
        ("100 USD", dict(max_loss_usd=100.0)),
    ]),
]


def sweep(market, older, recent, out=sys.stdout):
    """Pass rate of each variant on the older windows and on the newest ones."""
    row = "  %-36s %7s %9s %9s   %7s %9s %9s\n"
    for group, variants in VARIANTS:
        out.write("%s\n" % group)
        out.write(row % ("", "PASS", "mean", "worst", "PASS", "mean", "worst"))
        out.write(row % ("", "older", "profit", "window", "newest", "profit", "window"))
        for label, params in variants:
            cells = []
            for windows in (older, recent):
                s = stats(evaluate(market, StepBuyer(**params), windows))
                cells += ["%.1f%%" % s["pass_rate"], "%+.3f%%" % s["mean"], "%+.2f%%" % s["worst"]]
            out.write(row % ((label,) + tuple(cells)))
            out.flush()
        out.write("\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--days", type=int, default=90, help="days of history (default 90)")
    parser.add_argument("--step", type=int, default=60, help="minutes between window starts (default 60)")
    parser.add_argument("--recent-days", type=int, default=30,
                        help="size of the newest part reported separately (default 30)")
    parser.add_argument("--sweep", action="store_true",
                        help="compare variants of the strategy instead of the detailed report")
    parser.add_argument("--target", type=float, metavar="USD",
                        help="profit target in USD (default %.0f); 0 = no target, "
                             "hold until the end of the window" % StepBuyer.target_usd)
    parser.add_argument("--geo", action="store_true",
                        help="turn on the optional geopolitics switch (downloads gold prices too)")
    args = parser.parse_args(argv)

    params = {}
    if args.target is not None:
        params["target_usd"] = args.target if args.target > 0 else None
    strategy = StepBuyer(**params)
    warmup_days = 1 + strategy.warmup_minutes // 1440
    candles = history.update(args.days + warmup_days)
    market = Market(candles)
    windows = make_windows(market, args.step, first_allowed=warmup_days * 1440)

    split_ts = market.ts[-1] + 60 - args.recent_days * 86400
    print("Strategy: %s" % strategy.name)
    print("Target:   %s" % ("+%.2f USD" % strategy.target_usd if strategy.target_usd is not None
                            else "none (hold until the end of the window)"))
    print("History:  %d one-minute candles, %s -> %s UTC" % (
        len(market), utc(market.ts[0]), utc(market.ts[-1] + 60)))
    print("Windows:  %d of 24 hours, a new one every %d minutes\n" % (len(windows), args.step))

    if args.sweep:
        older_w = [w for w in windows if market.ts[w[1]] + 60 <= split_ts]
        recent_w = [w for w in windows if market.ts[w[0]] >= split_ts]
        print("older  = %d windows ending before %s UTC (parameters were chosen on these)" % (
            len(older_w), utc(split_ts)))
        print("newest = %d windows after it (not used for choosing)\n" % len(recent_w))
        sweep(market, older_w, recent_w)
        return 0

    gold = None
    if args.geo:
        gold = geo.GoldPrices(history.update(args.days + warmup_days + 2, path=history.GOLD_PATH,
                                             product=geo.PRODUCT))
    results = evaluate(market, strategy, windows, gold=gold)
    older = [r for r in results if r.window_end_ts <= split_ts]
    recent = [r for r in results if r.window_start_ts >= split_ts]
    if args.geo:
        stress = [r for r in results if r.geo_stress]
        calm = [r for r in results if not r.geo_stress]
        print("Geopolitics switch ON: half size when gold moved more than %.1f%% in the %d h "
              "before the window\n" % (100 * geo.THRESHOLD, geo.LOOKBACK_HOURS))
        if stress and calm:
            print_stats("Windows after a large gold move (traded at half size)", stress)
            print_stats("Windows after a quiet day in gold (normal size)", calm)
    print_stats("ALL %d days" % args.days, results)
    if older and recent:
        print_stats("Older part (used for choosing parameters)", older)
        print_stats("Newest %d days (not used for choosing parameters)" % args.recent_days, recent)
    return 0


if __name__ == "__main__":
    sys.exit(main())
