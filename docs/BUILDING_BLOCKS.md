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
  "direction": "both",                 // long | short | both
  "sessions": ["london", "ny_am"],     // [] = all hours
  "entry":  { ... },                   // ict_sequence or conditions (below)
  "filters": [ ... ],                  // optional
  "stop":   { ... },                   // conditions entries only
  "target": { ... },
  "costs":  {"cost_pips": 1.0},                            // optional: defaults depend on the market
  "risk_limits": {"min_risk_pips": 3, "max_risk_pips": 30}, // optional: defaults depend on the market
  "management": {"entry_window_bars": 12, "max_hold_bars": 96}
}
```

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

Each level can be swept only once.

**Step 2: confirmation**, within `within_bars` 5-minute candles of the sweep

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

Zones expire after 288 candles (one day). Optional parameters: `min_gap_pips`, `atr_mult`, `max_age`, `swing_n`.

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
`"tf": "15min" | "1h" | "4h" | "1D"` (value of the last completed candle of that timeframe).

**Stops for conditions entries:** `{"type": "swing", "lookback": 10}` (below the lowest low of the last N candles),
`{"type": "atr", "period": 14, "mult": 1.5}`, `{"type": "pips", "value": 10}`.
**Targets:** `rr`, `pips`, `atr`.

## 4. Filters

| filter | example |
|---|---|
| higher-timeframe bias | `{"type": "htf_bias", "tf": "1D", "method": "prev_candle"}` (or `"method": "ema", "period": 20`); trades only in the bias direction |
| weekdays | `{"type": "weekdays", "days": [1, 2, 3]}` (0 = Monday) |

## 5. Examples

See [`strategies/`](../strategies): the baseline sweep → MSS → FVG model, its daily-bias variant, Silver Bullet,
Asia-range sweep into OTE, previous-day-low turtle soup, and order-block continuation.
