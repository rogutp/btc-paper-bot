# BTC paper-trading bot

Replays the last 24 hours of BTC/USD with 10,000 paper USD and prints every
trade and the result. One command, no API keys, nothing to install.

## Run it

Needs: macOS (or Linux), `git`, `python3`, internet access. On a clean Mac
both tools come with Apple's Command Line Tools (`xcode-select --install`);
the Python 3.9 from there is enough. No Python packages are used.
Tested with Python 3.9, 3.11 and 3.13.

```
git clone https://github.com/rogutp/btc-paper-bot.git
cd btc-paper-bot
python3 bot.py
```

The window is always the 24 hours before the moment you run it. Prices are
1-minute candles from the public Coinbase Exchange API (Binance is the
fallback if Coinbase cannot be reached). It takes a few seconds.

Other commands:

```
python3 bot.py --end 2026-12-18T22:02     # replay the 24 h before a given UTC time
python3 bot.py --target 10                # a bigger profit target (reached less often)
python3 bot.py --geo                      # optional geopolitics switch, see below
python3 backtest.py                       # 90 days of 24-hour windows (first run downloads a few minutes)
python3 backtest.py --sweep               # the same for variants of the strategy
python3 backtest.py --target 0            # no profit target: hold until the end of the window
python3 -m unittest discover -s tests     # 20 checks of the rules
```

## The strategy

The task sets a yes/no bar: after 24 hours be in profit after fees, with at
least 5 trades and no BTC left. So I did not try to earn as much as possible.
I tried to end the day green as often as possible, and to cap the loss when
that does not work.

1. At the start buy 20% of the balance, split into 5 lots, one per minute.
2. Each time the price closes another 0.5% lower, buy 20% more (up to 4 times).
   Buying lower pulls the average cost down, so a smaller bounce is enough.
3. One limit order is always waiting: sell everything at the price where the
   whole account is 2 USD above 10,000 after all fees. When it fills, the day
   is green and the bot stops trading.
4. If the account is 300 USD down at a candle close, sell everything and stop.
5. Anything still open at the end of the window is sold.

There are no indicators and no forecasts. A trade is one buy and the sell that
closes it: each lot is listed as its own trade, so the first step alone gives
the 5 trades. Lots are sold together, at the same limit price.

## Can a profit be guaranteed? No.

A long-only bot that must trade and pays 0.1% on each side loses on a day
when BTC only falls. What can be done is to make such days rare and cheap.
The numbers below are how rare and how cheap.

## How often it passes

`python3 backtest.py --step 15`, run on 2026-12-19 11:03 UTC. Every window is
replayed exactly as `bot.py` replays the last 24 hours. In these 90 days BTC
fell from about 80,300 to 47,200 USD (-41%).

| | windows | pass all 3 rules |
|---|---|---|
| All 90 days (a new window every 15 minutes) | 8,545 | **93.9%** |
| Older 60 days (parameters were chosen here) | 5,665 | 93.2% |
| Newest 30 days (not used for choosing) | 2,785 | 95.1% |
| Windows in which BTC rose | 3,353 | 99.3% |
| Windows in which BTC fell | 5,192 | 90.4% |

The windows overlap, so this is 90 days of evidence, not 8,545 independent
tests. Counting one window per day gives 83 to 86 passes out of 89 to 90 days,
depending on the hour the day starts.

The price of this is plain in the same report:

* a passing window earns 2 USD; a failing one loses up to about 430 USD
  (the loss limit is checked at a candle close and sold at the next open);
* the average result per window is -0.125% (about -12 USD). Over many days
  this bot loses money. It is built for the bar in the task, not as an
  investment strategy.

## How I got there, and what did not work

The commit history shows the steps in order.

1. **Buy the dip, sell the rebound** (first version, commit `ffdc0bc`):
   buy 0.5% below the 30-minute high, sell at +0.4%, stop at -1%, repeat all
   day. On the day I wrote it: +78 USD. On 90 days: **18.8%** of windows
   passed, average -1.6% per window. Fees (0.2% per round trip) and stops in
   a falling market ate everything.
2. **Stop trading once the day is green**: 48% on the older 60 days, 66% on
   the newest 30. Better, because every extra trade is a new chance to lose
   the profit already made.
3. **One buy at the start, sell at the first small profit, no tight stop**:
   about 88%. It fails when the price drops right after the buy.
4. **Buy in steps on the way down**: about 94%. This is the version in the repo.

Checked with `python3 backtest.py --sweep` (pass rate on the older 60 days /
newest 30 days; a new window every hour, so the figures move by about one
point from run to run):

| variant | older | newest |
|---|---|---|
| everything at the start | 87.8% | 89.5% |
| 20% + 4 x 20% every 0.25% | 93.3% | 95.4% |
| 20% + 4 x 20% every 0.5% (used) | 93.5% | 95.7% |
| 20% + 4 x 20% every 1.0% | 90.8% | 96.6% |
| target 1 USD | 94.3% | 96.3% |
| target 2 USD (used) | 93.5% | 95.7% |
| target 5 USD | 90.2% | 93.8% |
| target 10 USD | 85.0% | 90.5% |
| target 20 USD | 75.0% | 84.4% |
| target 50 USD | 60.6% | 67.3% |
| no loss limit (worst window -6.7% / -11.7%) | 93.6% | 97.4% |
| loss limit 300 USD (used; worst -3.3% / -3.5%) | 93.5% | 95.7% |

The step spacing has a flat top between 0.25% and 0.5-1.0%, so the result does
not hang on one lucky number. The target is the real dial: more profit per
day means fewer green days.

Without any target (`python3 backtest.py --target 0`, hold until the end of
the window) the pass rate is about 50% and the average result is -0.34% per
window: on a day like my own run below it makes +5%, on most days it loses.

Tried and dropped because they changed nothing I could measure: step size
tied to recent volatility, buying a step only after an up candle, uneven step
spacing, bigger lots at lower prices, a smaller target late in the window.

## Why it should keep working, and when it will not

The pass rate rests on one property of the market: within 24 hours BTC
usually comes back a little after it falls. With all four steps bought (price
2% below the first buy) the average cost is about 1% below the first buy, so
the day turns green when the price climbs back to roughly 0.8% below where
the bot started. This held in a quarter in which BTC lost 41%, including the
newest 30 days that were not used to choose anything. In windows where BTC
rose the bot passed 99.3% of the time.

It fails on one-way falls (a fall of about 4% from the start hits the loss
limit): 6 windows in 100 in this period. If your rerun lands on such a day,
the bot will show a loss of up to about 430 USD and the "profitable" check
will fail. Example of such a day: `python3 bot.py --end 2026-12-18T22:02`.

## Optional: geopolitics switch (`--geo`)

My starting idea was that BTC behaves worse right after geopolitical shocks.
To use it in a bot I needed a free number for "shock right now" that has a
history to test against.

* News volume from the GDELT API: every call was answered with "limit
  requests", from two different networks. Not usable.
* Gold as the flight-to-safety asset: tokenised gold (PAXG-USD) comes from
  the same Coinbase feed. Used.

Rule: if gold moved more than 1% (either way) in the 24 hours before the
window, trade that window at half size. Result of
`python3 backtest.py --geo --step 15`:

| | windows | pass |
|---|---|---|
| after a large gold move | 2,769 | 90.8% |
| after a quiet day in gold | 5,776 | 95.3% |
| all, switch on | 8,545 | 93.8% (average result -0.095%) |
| all, switch off | 8,545 | 93.9% (average result -0.125%) |

So the signal does mark the harder days, but the switch makes the losses
smaller, not rarer. The task counts green days, so it is off by default.

## Fair-play rules in the code

* Decisions are made at a candle close and filled at the next candle's open.
* The limit order fills at its own price, and only from the candle after a buy.
* 0.1% fee on every buy and every sell; long only; no leverage.
* A test removes the later candles and checks that earlier trades do not change.
* Buy-and-hold in the report pays the same fees.

## Output of my own run

```
BTC paper-trading bot - replay of the last 24 hours
Run at:    2026-12-19 11:03 UTC
Window:    2026-12-18 11:03 UTC -> 2026-12-19 11:03 UTC
Feed:      Coinbase Exchange BTC-USD, 1-minute candles (1440 candles)
Strategy:  buy in steps on the way down, sell all at a small profit, stop
           target +2.00 USD for the day, loss limit -300 USD
Start:     10,000.00 USD, fee 0.1% on every buy and every sell

Trades (times in UTC)
  #  buy time      buy price  sell time    sell price    size BTC  fees USD    P/L USD  exit
--------------------------------------------------------------------------------------------
  1  12-18 11:04   44,557.88  12-18 14:30   44,297.25    0.008968      0.80      -3.13  profit target [start 1/5]
  2  12-18 11:05   44,608.06  12-18 14:30   44,297.25    0.008958      0.80      -3.58  profit target [start 2/5]
  3  12-18 11:06   44,586.03  12-18 14:30   44,297.25    0.008962      0.80      -3.38  profit target [start 3/5]
  4  12-18 11:07   44,641.02  12-18 14:30   44,297.25    0.008951      0.80      -3.87  profit target [start 4/5]
  5  12-18 11:08   44,646.91  12-18 14:30   44,297.25    0.008950      0.80      -3.93  profit target [start 5/5]
  6  12-18 12:55   44,296.72  12-18 14:30   44,297.25    0.045105      4.00      -3.97  profit target [step 1/4, -0.5%]
  7  12-18 13:14   44,018.90  12-18 14:30   44,297.25    0.045390      4.01      +8.63  profit target [step 2/4, -1.0%]
  8  12-18 13:18   43,874.31  12-18 14:30   44,297.25    0.045539      4.02     +15.25  profit target [step 3/4, -1.5%]

Totals
  Trades:         8 (2 with a profit, 6 with a loss)
  Fees paid:      16.00 USD
  Final balance:  10,002.00 USD
  Profit:         +2.00 USD (+0.020%)
  Buy and hold:   +564.30 USD (+5.643%) over the same window, fees included
  BTC held at the end: 0.00000000

Checks
  [PASS] profitable after fees
  [PASS] at least 5 trades
  [PASS] flat at the end (0 BTC)
```

Buy-and-hold made far more on that day because BTC jumped 5.6%. The bot is
not built to catch that. It is built to be green on the days when BTC does
not help.

## AI tools used

Claude (Anthropic, model Claude Fable 5.2, in the Claude app with a cloud
workspace). Claude wrote all the code, ran the tests and back-tests and
drafted this README. My part: the order of work (a working skeleton first,
then tuning, then add-ons), the geopolitics idea and the decisions on the way.

## Files

| file | what it does |
|---|---|
| `bot.py` | the one command: fetch the last 24 h, replay, print the report |
| `strategy.py` | the trading rules (about 40 lines of logic) |
| `engine.py` | paper account and the replay loop, fees, order fills |
| `feed.py` | public price feeds (Coinbase, Binance), standard library only |
| `backtest.py`, `history.py` | 90-day test and its local price cache |
| `geo.py` | the optional gold switch |
| `tests/` | checks of the engine, the task rules and the switch |
