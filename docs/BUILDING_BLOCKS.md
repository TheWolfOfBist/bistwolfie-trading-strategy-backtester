# Building blocks

Every strategy is a JSON file made from the blocks below. Rules are written for the **long** side. Shorts are
produced by running the same rules on the chart turned upside down, so "sell-side liquidity below" becomes
"buy-side liquidity above", a bullish FVG becomes a bearish FVG, and a bullish order block becomes a bearish one.

All times are New York local time (DST-aware). The trading day and week roll over at 17:00 NY.
Every block uses only candles that have **closed**. Swing points are used only after the `swing_n` candles that
confirm them have closed. Higher-timeframe values come from the last completed higher-timeframe candle.

## 1. Strategy skeleton

```json
{
  "name": "My strategy",
  "market": "EURUSD",                  // EURUSD | XAUUSD (gold) | NAS100 (Nasdaq 100)
  "style": "day",                      // scalp | day | swing  (sets the defaults below)
  "timeframe": "5min",                 // signal chart: 1min | 5min | 15min | 1h | 4h
  "direction": "both",                 // long | short | both
  "sessions": ["london", "ny_am"],     // [] = all hours
  "entry":  { ... },                   // ict_sequence or conditions (below)
  "filters": [ ... ],                  // optional
  "stop":   { ... },                   // conditions entries only
  "target": { ... },
  "costs":  {"cost_pips": 1.0},                            // optional: defaults depend on the market
  "risk_limits": {"min_risk_pips": 3, "max_risk_pips": 30}, // optional: defaults depend on the market
  "management": {"entry_window_bars": 12, "max_hold_bars": 96}     // see section 5
}
```

**Trading styles.** `style` picks sensible defaults; anything written explicitly overrides them.
All bar counts (`within_bars`, `entry_window_bars`, `max_hold_bars`) are candles of the signal chart.

| style | signal chart | order expiry | time stop | stop-size limits | data used |
|---|---|---|---|---|---|
| `scalp` | 1min | 15 candles (15 min) | 60 candles (1 h) | market default × 0.5 | last 3 years |
| `day` | 5min | 12 candles (1 h) | 96 candles (8 h) | market default | 2015 → today |
| `swing` | 1h | 12 candles (12 h) | 120 candles (5 days) | market default × 5 | 2015 → today |

**Every step can use its own timeframe** with `"tf"`: `5min` `15min` `1h` `4h` `1D` `1W` (never lower than the
signal chart). A higher-timeframe value is used only after its candle has closed.

**Markets and units.** Every value named `..._pips` is in the market's own unit:

| market | 1 unit | default cost | default stop size limits |
|---|---|---|---|
| `EURUSD` | 1 pip = 0.0001 | 1.0 | 3 – 30 |
| `XAUUSD` | 1 pip = $0.10 (gold) | 3.0 | 10 – 150 |
| `NAS100` | 1 point = 1.0 index point | 1.5 | 5 – 80 |

So "10 pip stop" on gold means $1.00, on Nasdaq "20 point stop" means `{"type": "pips", "value": 20}`.
Leave out `costs` and `risk_limits` unless the user gives them; the market's defaults then apply.

**Sessions:** `asia` 20–24, `london` 02–05, `ny_am` 07–10, `ny_lunch` 12–13, `ny_pm` 13–16,
`silver_bullet_london` 03–04, `silver_bullet_am` 10–11, `silver_bullet_pm` 14–15,
or custom `{"name": "x", "start": 8, "end": 11}`.
For `ict_sequence` the **sweep** must happen inside a session. For `conditions` the **signal candle** must.

## 2. Entry style A: `ict_sequence` (liquidity → confirmation → zone)

```json
"entry": {
  "type": "ict_sequence",
  "swing_n": 3,
  "liquidity":    {"type": "asia"},
  "confirmation": {"type": "mss", "within_bars": 24},
  "zone":         {"type": "fvg", "entry": "ce", "min_fvg_pips": 1.0},
  "stop_buffer_pips": 1.0
}
```

**Step 1: liquidity** (a level below price that gets traded through)

| type | level |
|---|---|
| `swing` | most recent confirmed swing low (`swing_n` candles each side) |
| `equal_levels` | two consecutive swing lows within `tolerance_pips` (default 2): equal lows |
| `prev_day` | previous trading day's low (PDL) |
| `prev_week` | previous trading week's low (PWL) |
| `asia` | low of the last completed Asia session (20:00–24:00) |
| `session` | low of the last completed `session`: `asia`, `london`, `ny_am` or `ny_pm` |

Each level can be swept only once. `swing` and `equal_levels` accept `"tf"` (e.g. `{"type": "swing", "tf": "1h"}`
= the last 1-hour swing low); the others already have fixed times.

**Step 2: confirmation**, within `within_bars` candles of the sweep. `mss` accepts `"tf"`: `{"type": "mss", "tf": "15min"}`
= a close above the last confirmed **15-minute** swing high.

| type | rule |
|---|---|
| `mss` | a candle **closes** above the most recent confirmed swing high (a fresher lower high replaces it while waiting) |
| `displacement` | a bullish candle with body ≥ `atr_mult` × ATR(14) (default 1.5) closes above the sweep candle's high |

**Step 3: entry zone** (formed between the sweep and the confirmation; a limit order is placed there)

| type | zone | `entry: "ce"` | `entry: "edge"` |
|---|---|---|---|
| `fvg` | latest bullish fair value gap: low[k] > high[k−2] by ≥ `min_fvg_pips` | 50% of the gap | top of the gap (first touch) |
| `order_block` | last down-close candle before the confirmation (wick high to wick low) | 50% (mean threshold) | candle high |
| `ote` | 62–79% retracement of the leg from the sweep extreme to the highest high | 70.5% | 62% |

`fvg` and `order_block` accept `"tf"`: `{"type": "fvg", "tf": "1h"}` = the latest bullish **1-hour** FVG among 1-hour
candles that closed between the sweep and the confirmation (so the confirmation window must be long enough for
them to form; e.g. `within_bars` 36+ on a 5-minute chart).

**Stop:** `stop_buffer_pips` beyond the sweep extreme.
**Target:** `{"type": "rr", "value": 2}` or opposite liquidity
`{"type": "liquidity", "level": "prev_day", "min_rr": 1.5}` (any liquidity type; for longs this is the matching
*high*). The trade is skipped when the liquidity target is closer than `min_rr`.

The limit order expires after `entry_window_bars` candles, and is cancelled if price reaches the target first.

## 3. Entry style B: `conditions` (enter at a candle close when all rules are true)

```json
"entry": {"type": "conditions",
          "long": [{"left": {"ind": "trend"}, "op": ">", "right": 0},
                   {"left": {"ind": "ob_tap"}, "op": ">", "right": 0},
                   {"left": {"ind": "range_pos"}, "op": "<", "right": 0.5}]}
```

Operators: `>` `<` `>=` `<=` `crosses_above` `crosses_below`. Each side is a number or an indicator.
Events are 1 on the candle where they happen and 0 otherwise, so they are written as `> 0`.

**ICT / SMC events and states**

| ind | meaning |
|---|---|
| `fvg_tap` | price trades back into an unfilled bullish FVG (first touch; removed if a candle closes below it) |
| `ifvg_tap` | price trades back into a bearish FVG that was closed through to the upside (inversion FVG) |
| `ob_tap` | price trades back into a bullish order block: the last down-close candle before a displacement candle (body ≥ 1.5 ATR) that closes above its high |
| `breaker_tap` | price trades back into a bearish order block that was closed through to the upside |
| `bos` | candle closes above the last confirmed swing high (bullish break of structure) |
| `choch` | a bullish BOS that flips the trend from bearish to bullish (change of character / MSS) |
| `trend` | +1 after the last bullish BOS, −1 after a close below the last swing low |
| `range_pos` | close position in the dealing range (last swing low = 0, high = 1); `< 0.5` is discount |
| `sweep` | candle trades below a liquidity level and closes back above it (turtle soup); `"of"` takes any liquidity type, e.g. `{"ind": "sweep", "of": "prev_day"}` |

Zones expire after 288 candles. Optional parameters: `min_gap_pips`, `atr_mult`, `max_age`, `swing_n`.

Every event and state above accepts `"tf"` (computed on that timeframe's candles, known once the candle closes) and
`"within": N` (true if it happened on any of the last N signal candles). Example: "a 1-hour FVG was tapped in the
last 12 candles and a 5-minute CHoCH prints now":
`[{"left": {"ind": "fvg_tap", "tf": "1h", "within": 12}, "op": ">", "right": 0}, {"left": {"ind": "choch"}, "op": ">", "right": 0}]`

**Price action**

| ind | meaning |
|---|---|
| `engulfing` | bullish candle whose body engulfs the previous bearish body |
| `pin_bar` | lower wick ≥ 2× body and ≥ 60% of the range, close in the top 40% |
| `inside_bar` | high and low inside the previous candle |
| `displacement` | bullish candle with body ≥ 1.5× ATR(14) |

**Price levels** (use them in comparisons, e.g. `close crosses_above midnight_open`)

`close` `open` `high` `low`, `prev_day_high` `prev_day_low`, `prev_week_high` `prev_week_low`,
`asia_high` `asia_low`, `midnight_open`, `highest`/`lowest` of the previous `period` candles,
and as optional trend filters `ema`, `sma`, `rsi`, `atr` with a `period`.
`close` `open` `high` `low` `highest` `lowest` `ema` `sma` `rsi` `atr` also accept a higher timeframe:
`"tf": "15min" | "1h" | "4h" | "1D" | "1W"` (value of the last completed candle of that timeframe).

**Stops for conditions entries:** `{"type": "swing", "lookback": 10}` (below the lowest low of the last N candles),
`{"type": "atr", "period": 14, "mult": 1.5}`, `{"type": "pips", "value": 10}`.
**Targets:** `rr`, `pips`, `atr`.

## 4. Filters

| filter | example |
|---|---|
| higher-timeframe bias | `{"type": "htf_bias", "tf": "1D", "method": "prev_candle"}` (or `"method": "ema", "period": 20`); trades only in the bias direction |
| weekdays | `{"type": "weekdays", "days": [1, 2, 3]}` (0 = Monday) |
| higher-timeframe PD array | `{"type": "zone", "zone": "order_block", "tf": "1W", "within_bars": 288}`: price has traded into a live bullish weekly order block within the last 288 candles (shorts: bearish). `zone`: `fvg`, `order_block`, `ifvg`, `breaker`. A zone goes live when its candle closes and dies when price closes below it or after `max_age` (default 100) candles of its timeframe |
| premium / discount | `{"type": "premium_discount", "tf": "4h", "side": "discount"}`: longs only below 50% of the 4-hour dealing range (shorts: above) |
| structure trend | `{"type": "trend", "tf": "1h"}`: 1-hour structure bullish for longs, bearish for shorts |

Filters are checked at the signal candle (for `ict_sequence`, the confirmation candle).

## 5. Trade management

```json
"management": {
  "entry_window_bars": 12,                       // limit order expiry
  "max_hold_bars": 96,                           // time stop
  "breakeven_at_r": 1.0,                         // stop to entry once +1R is reached
  "partial": {"at_r": 1.0, "pct": 50},           // close 50% at +1R
  "trail": {"start_r": 1.5, "distance_r": 1.0},  // after +1.5R trail the stop 1R behind the best price
  "max_trades_per_day": 2,
  "flat_hour": 16                                // close any open trade at 16:00 New York
}
```

All optional. Results stay in R of the original risk. Stops are always checked first inside a minute, and a moved
stop (breakeven, trailing) only counts from the next minute, so management can never look better than it is.
The random-entry baseline uses exactly the same management.
## 6. Worked example: one sentence, every step on its own timeframe

"Gold, day trade: when price is inside a weekly bullish order block, after the previous day's low is swept in
London or NY AM, wait for a 15-minute MSS and enter at the 1-hour FVG; stop below the sweep, target the previous
day's high, breakeven at 1R, at most one trade a day":

```json
{"name": "Weekly OB + PDL sweep + 15m MSS + 1h FVG", "market": "XAUUSD", "style": "day",
 "sessions": ["london", "ny_am"],
 "entry": {"type": "ict_sequence",
           "liquidity": {"type": "prev_day"},
           "confirmation": {"type": "mss", "tf": "15min", "within_bars": 48},
           "zone": {"type": "fvg", "tf": "1h", "entry": "ce"}},
 "target": {"type": "liquidity", "level": "prev_day", "min_rr": 1.5},
 "filters": [{"type": "zone", "zone": "order_block", "tf": "1W", "within_bars": 288}],
 "management": {"breakeven_at_r": 1.0, "max_trades_per_day": 1}}
```

## 7. Examples

See [`strategies/`](../strategies): the baseline sweep → MSS → FVG model, its daily-bias variant, Silver Bullet,
Asia-range sweep into OTE, previous-day-low turtle soup, and order-block continuation.
