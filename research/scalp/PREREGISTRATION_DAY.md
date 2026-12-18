# Day-trading candidates: rules fixed before the first run

Written 18 Dec 2026, after reading the two source papers and before running either rule on our data.
Data: HistData 1-minute bid quotes, Jan 2015 – Nov 2026, New York time.

Pass rule (after costs), as before: bootstrap 95% CI of the mean daily net return above zero, above the 95th
percentile of the random-direction baseline (same entry and exit times, direction drawn at random; 200 runs),
AND a positive mean on 2021+ data. Also reported: results after each paper's publication date (a true
out-of-sample period for the authors' claim).

## D1 Intraday momentum, "noise area" (Zarattini, Aziz & Barbon 2024, base version)
- Market: NAS100 (Nasdaq 100 CFD), cash session 09:30–16:00. Cost 1.5 index points per round trip.
- sigma(t, HH:MM) = mean over the previous 14 sessions of |Close(HH:MM) / Open(09:30) − 1|.
- Upper = max(Open today, Close yesterday 16:00) × (1 + sigma); Lower = min(...) × (1 − sigma).
- Checked only at HH:00 and HH:30 from 10:00 to 15:30, using the last price at that time. Flat: long above
  Upper, short below Lower. Long: close and reverse to short below Lower. Short: mirror.
  All positions closed at 16:00. Fills at the checkpoint price; each round trip pays the cost.
- Deviation from the paper: our data has no volume, so the VWAP trailing stop and volatility sizing are not
  tested; this is the paper's base version (reported: 6.2% a year, Sharpe 0.61, 2007–2024).
- Paper first posted May 2024: results after 2024-06-01 are reported separately.

## D2 Currency-fixing reversal (Krohn, Mueller & Whelan, Journal of Finance 2024, "Europe window")
- Markets: EURUSD, GBPUSD, USDJPY, AUDUSD. Costs per round trip as in round 2 (1.0 / 1.3 / 1.0 / 1.0 pips).
- D2a: long USD from 02:00 to 08:15 New York (European open to the ECB fix).
- D2b: short USD from 11:00 (London 4 pm fix) to 17:00 New York.
- "Long USD" = short EURUSD, GBPUSD, AUDUSD; long USDJPY. One trade per leg per day, market entries.
- Paper sample 1999–2019, so all of our 2020+ data is out-of-sample for the authors' claim.
- Verdict per leg: confirmed if it passes on at least two of the four pairs.

## Addendum (18 Dec 2026, written after seeing D1 on NAS100 and D2 on EURUSD, before any other run)
D1 on NAS100 met two of three criteria (97.5th percentile vs random, positive 2021+) but its CI included zero.
As a replication on the market the paper itself used, D1 is run **unchanged** on the S&P 500 CFD (HistData
SPXUSD), cost 0.5 index points per round trip. This run was added after seeing the NAS100 result and is labelled
as such. D2 continues on GBPUSD, USDJPY, AUDUSD as planned.
