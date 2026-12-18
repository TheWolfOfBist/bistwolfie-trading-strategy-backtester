# Do popular forex scalp strategies survive costs?

A pre-registered test of five intraday/scalp strategies on 12 years of 1-minute data (HistData, Jan 2015 – Nov
2026). The rules, costs and pass criteria were written down in [`PREREGISTRATION.md`](PREREGISTRATION.md) before
the data was loaded, and were not changed afterwards.

**Pass rule** (after costs): bootstrap 95% CI of the mean above zero, above the 95th percentile of a random-entry
baseline with the same windows and distances, and a positive mean on 2021+ data (out-of-sample).

## Round 1: EURUSD and gold

Net result per trade, in pips (gold: $0.10). Costs: EURUSD 1.0 pip, gold 3 pips.

| Strategy | EURUSD | XAUUSD | vs random (EUR / gold) | 2021+ (EUR / gold) |
|---|---|---|---|---|
| S1a London-morning momentum, traded 08:00–11:00 NY | −0.51 | +0.63 | 79th / 87th | −0.94 / +0.35 |
| S1b day momentum into the 11:00 fix | −1.00 | −4.05 | 51st / 14th | −1.15 / −3.98 |
| S2 London breakout of the Asian range | −0.87 | −1.51 | 65th / 83rd | −1.34 / −2.52 |
| S3 London false-breakout fade | −0.92 | −3.02 | 65th / 27th | −0.86 / −3.72 |
| S4 Asian-session mean reversion (Bollinger + RSI) | −0.65 | −2.47 | **100th / 94th** | −0.75 / −3.22 |

Nothing passed. The two most promising (S1a, S4) went to a confirmation round on pairs not used before.

## Round 2: confirmation on GBPUSD, USDJPY, AUDUSD (rules unchanged)

Costs: GBPUSD 1.3 pips, USDJPY 1.0, AUDUSD 1.0.

| Strategy | | GBPUSD | USDJPY | AUDUSD |
|---|---|---|---|---|
| S1a | net pips | −0.90 | +0.71 (CI −0.58 to +1.99) | −0.76 |
| | vs random | 73rd | 99.5th | 70th |
| | 2021+ | −1.01 | +1.20 | −0.58 |
| S4 | **gross** pips (before costs) | **+0.65** | **+0.35** | **+0.64** |
| | net pips | −0.65 | −0.65 | −0.37 |
| | vs random | **100th** | **100th** | **100th** |
| | 2021+ | −0.69 | −0.21 | −0.35 |

Neither strategy is confirmed (the bar was a pass on two of three pairs).

## What it means

- **No tested scalp strategy is profitable after realistic retail costs** on any of five markets.
- **Asian-session mean reversion is a real effect, but a small one.** Before costs it earns +0.35 to +0.65 pips per
  trade and beats every one of 200 random-entry simulations on all four currency pairs, including three it was never
  tuned on. It breaks even only if a round trip costs less than about 0.35–0.65 pips, which is below typical retail
  costs, and Asian-hour spreads are usually wider than average. This matches the academic literature: short-horizon
  predictability in FX exists, but is smaller than the cost of trading it.
- **London-morning momentum (S1a)** looked promising on gold and USDJPY but did not hold up on the other pairs; it
  is not distinguishable from noise.

Reproduce: `python research/scalp/research.py EURUSD` (needs `data/eurusd_1m.parquet`, see `run.py download`), or
run the "scalp research (round 2)" workflow for other pairs. Not investment advice.
