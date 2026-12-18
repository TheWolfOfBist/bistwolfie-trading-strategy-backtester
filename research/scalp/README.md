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

## Day-trading follow-up (pre-registered in [`PREREGISTRATION_DAY.md`](PREREGISTRATION_DAY.md))

Two published strategies, tested with the same rules after costs. Net return per day in basis points.

| Strategy | Market | Net bp/day (95% CI) | vs random direction | 2021+ | After publication | Sharpe |
|---|---|---|---|---|---|---|
| D1 noise-area momentum (Zarattini et al. 2024) | NAS100 | +1.33 (−1.19 to +3.86) | 97.5th | +3.55 | +1.68 | 0.30 |
| D1, replication on the paper's own market | S&P 500 | −0.13 (−2.48 to +2.22) | 73rd | +0.42 | −0.22 | −0.03 |
| D2a long USD into the ECB fix (Krohn et al. 2024) | EURUSD / GBPUSD / USDJPY / AUDUSD | +0.10 / −0.17 / +0.10 / −0.92 | 98.5 / 93.5 / 97.5 / 79th | all negative | all negative | ≤ 0.06 |
| D2b short USD after the London fix | same four pairs | −0.40 / −0.50 / −1.97 / −1.64 | 81 / 86 / 1.5 / 36th | all negative | all negative | < 0 |

Nothing passed. The fixing reversal has disappeared since the paper's 1999–2019 sample: every pair is negative after
2020. The intraday-momentum rule came closest on the Nasdaq (positive after 2021 and after publication, beating
97.5% of random-direction runs) but its confidence interval includes zero and it did not replicate on the S&P 500,
the market the paper used. Its base version (no VWAP stop, no volatility sizing) is the only one our data allows.

## A YouTube strategy: "IFVG Stratejisi ama 2026 sürüm" (pre-registered in [`PREREGISTRATION_IFVG.md`](PREREGISTRATION_IFVG.md))

Key-level sweep (previous day / week high-low) in the London or NY AM killzone, then on 15m an entry from the
**second** inverted FVG with an EMA50 confirmation, stop at the candle body, 2R target, breakeven at +1R. The
author's older version (first IFVG, no EMA) is shown for comparison. Average R per trade after costs.

| Market | Trades | Avg R (95% CI) | vs random | 2021+ | Old version avg R |
|---|---|---|---|---|---|
| EURUSD | 827 | −0.030 (−0.108 to +0.051) | 77.5th | −0.042 | −0.085 |
| GBPUSD | 818 | +0.019 (−0.059 to +0.101) | 97.5th | −0.040 | −0.136 |
| XAUUSD | 602 | −0.081 (−0.164 to +0.003) | 40.5th | −0.059 | −0.119 |
| NAS100 | 559 | −0.052 (−0.151 to +0.047) | 66.5th | −0.003 | −0.078 |

Not confirmed on any market. The author's 2026 changes do help: on every market the second-IFVG + EMA50 version
loses less than the old one (which he says "no longer works", and our data agrees). But after costs it is about
break-even at best; GBPUSD was positive before 2021 and negative after.
