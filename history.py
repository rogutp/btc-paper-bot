"""Local cache of 1-minute candles for back-testing (data/btcusd_1m.csv)."""

import csv
import os
import sys
import time

import feed

DEFAULT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "btcusd_1m.csv")
MINUTE = 60


def read(path=DEFAULT_PATH):
    candles = []
    if os.path.exists(path):
        with open(path, newline="") as handle:
            for row in csv.reader(handle):
                if row and row[0].isdigit():
                    candles.append((int(row[0]),) + tuple(float(x) for x in row[1:6]))
    return candles


def write(candles, path=DEFAULT_PATH):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["ts", "open", "high", "low", "close", "volume"])
        writer.writerows(candles)


def update(days, path=DEFAULT_PATH, source="coinbase", quiet=False):
    """Make sure the cache covers the last `days` days; download what is missing."""
    now = int(time.time())
    now -= now % MINUTE
    wanted_start = now - days * 86400
    by_ts = {c[0]: c for c in read(path)}
    gaps = []
    if by_ts:
        first, last = min(by_ts), max(by_ts)
        if wanted_start < first:
            gaps.append((wanted_start, first))
        if last + MINUTE < now:
            gaps.append((last + MINUTE, now))
    else:
        gaps.append((wanted_start, now))

    for start, end in gaps:
        total = max(end - start, 1)

        def progress(done_ts, start=start, total=total):
            if not quiet:
                sys.stderr.write("\r  downloading %s: %3d%%" % (source, 100 * (done_ts - start) // total))
                sys.stderr.flush()

        for candle in feed.SOURCES[source][1](start, end, progress=progress):
            by_ts[candle[0]] = candle
        if not quiet:
            sys.stderr.write("\n")
    candles = [by_ts[ts] for ts in sorted(by_ts)]
    if gaps:
        write(candles, path)
    return [c for c in candles if c[0] >= wanted_start]


if __name__ == "__main__":
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 90
    candles = update(days)
    print("%d candles cached in %s" % (len(candles), DEFAULT_PATH))
