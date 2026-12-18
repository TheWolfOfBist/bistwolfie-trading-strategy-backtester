# IFVG strategy ("IFVG Stratejisi ama 2026 sürüm", Ekin Yüzbaşıoğlu, YouTube, 8 Feb 2026)

Rules written 18 Dec 2026 from the video transcript, before any run. The author calls the method discretionary
("an inspiration, not to be used by rote"); this is the closest mechanical reading. Parts that are judged by eye
(internal/external liquidity, displacement quality, "respect" of a level, daily-FVG confluence, news) are left out.

## What the video says (2026 version)
- Context: key levels = previous day / previous week high-low, session high-low; daily FVG confluence.
- Reversal: price takes a key level; on 15m (sometimes 5m) wait for an IFVG; enter from the **second** IFVG, not
  the first; require a close on the right side of the **EMA50**; stop at the candle **body**; target resting
  liquidity or 1:2; at +1R move the stop to entry; trade inside killzones.

## Mechanical version tested (shorts described; longs are the mirror image)
- Markets and costs per round trip: EURUSD 1.0 pip, GBPUSD 1.3 pips, XAUUSD 3 pips ($0.30), NAS100 1.5 points.
- Data: HistData 1-minute bid, Jan 2015 – Nov 2026, New York time. Signal chart 15 minutes; exits on 1-minute data.
- Key levels: previous trading day's high and previous week's high (17:00 NY rollover).
- Sweep: a 15m candle trades above a key level between 02:00 and 11:00 NY (London and NY AM killzones).
  First sweep of the day per side only.
- IFVG: a bullish 15m FVG (low[k] > high[k-2]) formed in the 32 candles (8 h) up to and after the sweep is
  "inverted" the first time a 15m candle closes below its bottom. Only inversions after the sweep count.
- Entry: at the close of the candle that makes the **second** inversion after the sweep, if that close is below
  the 15m EMA50; within 16 candles (4 h) of the sweep and before 12:00 NY. Market order at the next minute's open.
- Stop: above the highest candle **body** (max of open/close) from the sweep candle to the entry candle.
  Skip if the stop is closer than 2 pips/points-equivalent of cost (stop distance < 2 × cost).
- Target 2R; stop to entry once +1R is reached (from the next minute). Close at 16:00 NY. One trade per market per day.

## Judgement (same as the other studies)
Pass after costs: bootstrap 95% CI of mean R above zero, above the 95th percentile of a random-entry baseline
(random time between 02:00 and 12:00 NY, random side, the strategy's own stop distances, same management and
costs; 200 runs), and positive mean R on 2021+ data. Called confirmed if it passes on at least two of the four
markets.

Also reported, not used for the verdict: the "first IFVG" (old) version, to check the author's claim that the
change to the second IFVG + EMA50 was needed.
