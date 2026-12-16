# ICT / SMC / Price Action Strategies Backtester

**Live app:** [trading-strategies-backtester-mert-altunbay.netlify.app](https://trading-strategies-backtester-mert-altunbay.netlify.app)

A research engine that turns discretionary ICT, Smart Money Concepts and price-action setups into explicit rules
and asks one question: **does the setup beat random entries after costs?**

ICT and SMC are among the most popular retail trading methods, but they are mostly taught with hand-picked chart
screenshots. This project tests them on 12 years of 1-minute EURUSD data with the checks a quantitative
researcher would use: confidence intervals, a random-entry baseline, walk-forward validation and Monte Carlo
drawdown analysis.

## What it can test

Strategies are plain JSON files built from tested blocks ([full reference](docs/BUILDING_BLOCKS.md)):

| Group | Blocks |
|---|---|
| Liquidity | swing highs/lows, equal highs/lows, previous day / week high-low, Asia range, session highs/lows, sweeps (turtle soup) |
| Market structure | BOS, CHoCH / MSS, trend state, premium / discount (dealing range) |
| PD arrays | fair value gaps, inversion FVGs, order blocks, breaker blocks, OTE (62–79%) |
| Price action | engulfing, pin bar, inside bar, displacement candles |
| Time | London, NY AM / lunch / PM, Asia, Silver Bullet windows, weekdays |
| Context | higher-timeframe bias (previous daily/4h candle or EMA), midnight open |
| Risk | structure, swing, ATR or fixed stops; R-multiple, pip, ATR or opposite-liquidity targets |

Two ways to combine them:

- **`ict_sequence`**: liquidity sweep → confirmation (MSS or displacement) → limit order in the entry zone
  (FVG, order block or OTE), stop beyond the sweep.
- **`conditions`**: enter at a candle close when all rules are true, e.g. *bullish structure + order-block tap +
  price in discount*.

Rules are written once for longs. Shorts run the same rules on the price chart turned upside down, so the two sides
can never drift apart (a test checks this).

## How a strategy is judged

| Question | Method |
|---|---|
| Is expectancy really above zero? | Bootstrap 95% confidence interval and one-sided p-value on per-trade R |
| Does the *setup* matter, or just the risk/reward? | **Random-timing baseline**: 300 simulations with the same number of trades, sessions, side mix, stop and target distances, costs and execution model, but random entry times |
| Are the parameters curve-fitted? | **Walk-forward split**: nearby parameter variations are ranked on 2015–2020 only and judged on 2021 onwards |
| Is it stable? | Year-by-year results, session and side breakdown |
| Is it tradable? | Monte Carlo of one-year trade sequences: drawdown distribution and probability of passing a typical prop-firm challenge (+8% before −10%) |

Each run produces an interactive HTML report with these charts, example trades drawn on the chart and the rules
in plain English.

## Results so far

### 1. Liquidity sweep → MSS → FVG (EURUSD, Jan 2015 – Nov 2026)

Rules ([`strategies/smc_baseline.json`](strategies/smc_baseline.json), fixed before the first run on real data):
in the London (02–05 NY) or New York AM (07–10 NY) session, price trades through the most recent swing low;
within 2 hours a candle closes above the most recent swing high; a buy limit is placed at the 50% level of the
latest fair value gap; stop 1 pip beyond the sweep, target 2R, 1 pip cost per trade. Shorts are the mirror image.

| Metric | Value |
|---|---|
| Trades | 1,981 |
| Win rate | 35.4% |
| Expectancy after costs | **−0.105R** (95% CI −0.165 to −0.045) |
| Random-timing baseline | −0.107R on average; the strategy sits at the **55th percentile** |
| Profitable years | 2 of 12 |
| Prop challenge pass rate (1% risk) | 28.6% |

Random entries with the same risk, targets and costs lose the same amount, so the sweep → MSS → FVG timing adds
no measurable information. None of the nine parameter variations shown in the report (swing size × target, 50% FVG
entry) was positive in-sample or out-of-sample.

### 2. Pre-registered hypothesis: adding a daily bias

*Recorded before running it:* trading the same setup only in the direction of the previous completed daily candle
(17:00 NY rollover) turns expectancy positive after costs
([`strategies/smc_daily_bias.json`](strategies/smc_daily_bias.json)).

| Metric | Baseline | + Daily bias |
|---|---|---|
| Trades | 1,981 | 1,128 |
| Expectancy after costs | −0.105R | **−0.100R** (95% CI −0.178 to −0.021) |
| Percentile vs random-timing baseline | 55th | 57th |
| Profitable years | 2 of 12 | 1 of 12 |
| Prop challenge pass rate | 28.6% | 29.6% |

**Hypothesis rejected.** The filter removes 43% of trades, but the remaining ones are no better than random entries.

**Overfitting caught in the act:** on 2015–2020 data, the six variations with 5-candle swings looked break-even or
profitable (best: +0.088R with 3R targets). On 2021+ data all six were negative, as were all 18 variations.
Choosing parameters on in-sample results alone would have produced a "profitable" strategy that does not exist.

These results apply to these formalisations on EURUSD. They do not show that discretionary ICT trading cannot work;
they show that these mechanical versions do not beat chance.

## Why the results can be trusted

- **No look-ahead.** Swing points are used only after their confirming candles close; higher-timeframe values come
  from completed candles only. Tests cut the data at a point in time and check that every
  earlier signal and trade stays identical, for every building block; the core model is also tested with a large
  price shock injected in the future.
- **1-minute execution.** Signals come from 5-minute candles, but fills, stops and targets are resolved on 1-minute
  data. Resolving them on 5-minute candles alone biased results by about 0.06R per trade in our random-walk check.
- **Conservative tie-breaks.** If a stop and a target fall inside the same minute, the stop counts first. Targets are
  not counted on the fill candle. Limit orders are cancelled if price reaches the target before filling. One position
  at a time.
- **Null-model validation.** On synthetic random-walk data with realistic London/NY volatility, gross expectancy is
  statistically zero: −0.025R ± 0.017R over 5,780 trades for the baseline model. Tests repeat this check for
  several other strategy types.
- **The AI layer never writes code.** In the web app, a chat model only fills in the JSON specification.
  `validate()` lists every problem in one message and `describe()` turns the spec into plain English for the user to
  confirm. The tested engine does the rest.

## Web app: the whole engine runs in the browser

The site has no backtest server. The Python engine runs **inside the visitor's browser** with
[Pyodide](https://pyodide.org) (Python compiled to WebAssembly), in a web worker so the page never freezes:

```
browser ── chat ──► Netlify function (/api/chat) ──► Gemini API      key stays on the server
   │
   └─ web worker: Pyodide + numpy + pandas + this repo's smc_lab package
        ├─ downloads 12 years of EURUSD 1-minute candles (~8–12 MB, lossless custom format, cached)
        ├─ validates the AI's strategy spec and describes it in plain English
        └─ runs the full study and renders the report locally
```

- [`web/`](web): static front end (`index.html`, `app.js`, `worker.js`).
- [`netlify/functions/chat.mts`](netlify/functions/chat.mts): a small proxy that holds the Gemini API key.
- [`smc_lab/assistant.py`](smc_lab/assistant.py): the system prompt (generated from the building-block reference)
  and the repair loop. Invalid specs go back to the model with the validator's error list, at most twice.
- [`smc_lab/webdata.py`](smc_lab/webdata.py): packs 1-minute bars as gzip-compressed integer differences in pipettes,
  about 2 bytes per value, decoded with numpy in a fraction of a second.
- [`tools/build_web.py`](tools/build_web.py) and [`.github/workflows/site.yml`](.github/workflows/site.yml): GitHub Actions
  runs the tests, downloads the data, packs it, copies the engine and publishes the result to the `site` branch, which
  Netlify serves. The data refreshes monthly.

Hosting cost: zero (Netlify free tier, Gemini API free tier). Compute happens on the visitor's machine.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m pytest                                        # 36 integrity tests
python run.py demo                                      # baseline pipeline on random-walk data (~20 s)
python run.py download                                  # EURUSD 1-minute data from HistData.com (2015 → last full month)
python run.py describe strategies/silver_bullet.json    # rules in plain English
python run.py test strategies/silver_bullet.json        # full study → reports/<name>_report.html
python run.py test strategies/*.json                    # every example strategy
```

## Project layout

```
smc_lab/
  spec.py        strategy JSON format: validation, defaults, plain-English description
  engine.py      runs a strategy spec
  ict.py         ICT / SMC / price-action blocks: liquidity, structure, PD arrays, patterns, sweep sequences
  indicators.py  higher-timeframe candles (17:00 NY rollover), EMA/SMA/RSI/ATR
  strategy.py    1-minute execution engine (limit and market orders, first-touch exits)
  stats.py       bootstrap, random baseline, walk-forward grid, prop-firm Monte Carlo
  report.py      interactive HTML report
  study.py       research pipeline
  data.py        download, timezone conversion (EST → New York with DST), resampling, synthetic data
  assistant.py   chat layer: system prompt from the block reference, spec extraction, validation-error repair loop
  webdata.py     compact lossless 1-minute data format for the browser
  web_runner.py  JSON interface used by the browser worker
docs/            building-block reference
strategies/      example strategies
tests/           look-ahead, symmetry, cost, null-model, definition and web-format tests
run.py           command line entry point
web/             browser front end (Pyodide worker, chat UI)
netlify/         serverless chat proxy for the Gemini API
tools/           build step for the web app
```

## Limitations

- EURUSD only for now. HistData quotes are bid-only, so spread is modelled as a flat cost per trade.
- Spot FX has no centralised volume, so order-flow concepts (delta, footprint, volume profile) are out of scope.
- ICT concepts are defined in more than one way by different traders. Each block documents the exact definition
  used, and alternatives can be tested by changing the specification.

Not investment advice.
