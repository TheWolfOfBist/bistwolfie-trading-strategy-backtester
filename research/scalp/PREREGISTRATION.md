# Scalp strategy shortlist: rules fixed before the first run

Written 18 Dec 2026, before any of these rules touched the data. Times are New York (data: HistData 1-minute bid,
2015-01 to 2026-11). In-sample 2015-2020, out-of-sample 2021 onwards. Costs per round trip: EURUSD 1.0 pip,
XAUUSD 3 pips ($0.30). Stops are checked before targets inside a minute. Market entries fill at the next
minute's open; stop entries fill at the level (or the open if price gapped through it).

A strategy passes only if, after costs: the bootstrap 95% CI of the mean is above zero, it beats the 95th
percentile of its random baseline, AND the out-of-sample mean is positive.

## S1 Intraday momentum (academic evidence: Gao et al. 2018; Elaut et al. 2018; Baltussen et al. 2021)
- S1a: sign of the 03:00 -> 08:00 return (London morning). Enter at 08:00 in that direction, exit at 11:00.
- S1b: sign of the 17:00 (previous day) -> 10:30 return. Enter at 10:30 in that direction, exit at 11:00
  (the half hour before the 11:00 NY / 16:00 London WM/R fix).
- No stop, no target. Baseline: same windows with a random direction.

## S2 London breakout of the Asian range
- Asian range: high/low of 19:00 (previous day) to 01:59. Skip the day if the range is < 10 or > 60 pips
  (EURUSD; gold: < 30 or > 300 pips of $0.10).
- 02:00-05:00: the first touch of the range high (low) opens a long (short) at that level.
- Stop at the other side of the range, target 1R, close everything at 11:00. One trade per day.

## S3 London false breakout (fade)
- Same Asian range and filter. 02:00-05:00: price trades above the high, then a 1-minute candle CLOSES back
  below the high -> short at the next open. Stop 1 pip ($0.10 gold) above the highest price since the break,
  target the middle of the Asian range, close at 11:00. Mirror for lows. One trade per day.

## S4 Asian-session mean reversion
- 5-minute candles, 19:00-23:55. Signal when a 5-minute close is below the lower Bollinger band (20, 2.0)
  AND RSI(14) < 30 (mirror for shorts). Enter at the next minute's open.
- Target: the 20-period middle band at signal time. Stop: 1.5 x the entry-to-target distance on the other side.
  Time stop 60 minutes. One position at a time.

## Baselines for S2-S4
Random entry times inside the same session window, random direction, the same stop and target distances
(drawn from the strategy's own trades), the same costs and execution: 200 simulations.

---

# Round 2: confirmation on untouched markets (written 18 Dec 2026, before loading any of this data)

Round 1 (EURUSD, XAUUSD): no strategy passed. The two most promising were S1a (gold: +0.63 pips net, 8/12
profitable years, CI includes zero) and S4 (EURUSD: +0.36 pips gross, 100th percentile vs random, below costs).

Round 2 runs S1a and S4 **exactly as written above, unchanged**, on three pairs not used so far:

| market | pip | round-trip cost |
|---|---|---|
| GBPUSD | 0.0001 | 1.3 pips |
| USDJPY | 0.01 | 1.0 pip |
| AUDUSD | 0.0001 | 1.0 pip |

Same pass rule. Same in-sample / out-of-sample split (2021-01-01). A strategy is called confirmed only if it passes
on at least two of the three pairs. Also reported, but not used for the verdict: the gross (pre-cost) edge and the
cost at which it would break even.
