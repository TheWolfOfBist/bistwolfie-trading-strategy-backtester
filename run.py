"""SMC Edge Lab — command line entry point.

    python run.py download                          # EURUSD 1-minute data (2015 -> last full month)
    python run.py test strategies/smc_baseline.json # full study of one strategy on real data -> reports/
    python run.py test strategies/*.json            # several strategies, one report each
    python run.py describe strategies/x.json        # plain-English summary of a strategy file
    python run.py demo [strategy.json]              # same pipeline on random-walk data (sanity check)
"""
import argparse
import os
from datetime import datetime

import pandas as pd

from smc_lab.config import StudyConfig
from smc_lab.data import clean, download_histdata, load_raw_m1, resample, synthetic_m1
from smc_lab.spec import SpecError, describe
from smc_lab.study import load_spec, run_study

BARS_PATH = "data/eurusd_5m.parquet"
M1_PATH = "data/eurusd_1m.parquet"


def load_real():
    if not (os.path.exists(BARS_PATH) and os.path.exists(M1_PATH)):
        raise SystemExit("No data yet. Run: python run.py download")
    return pd.read_parquet(BARS_PATH), pd.read_parquet(M1_PATH)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["download", "test", "describe", "demo", "backtest"])
    ap.add_argument("specs", nargs="*", help="strategy JSON files")
    ap.add_argument("--start-year", type=int, default=2015)
    ap.add_argument("--end-year", type=int, default=datetime.now().year)
    a = ap.parse_args()
    cfg = StudyConfig()

    if a.command == "download":
        print(f"Downloading EURUSD M1 {a.start_year}-{a.end_year} from HistData.com ...")
        download_histdata(range(a.start_year, a.end_year + 1))
        m1 = clean(load_raw_m1())
        bars = resample(m1, cfg.timeframe)
        os.makedirs("data", exist_ok=True)
        m1.to_parquet(M1_PATH)
        bars.to_parquet(BARS_PATH)
        print(f"Saved {len(bars):,} {cfg.timeframe} bars to {BARS_PATH} "
              f"({bars.index[0]:%Y-%m-%d} -> {bars.index[-1]:%Y-%m-%d})")
        return

    specs = a.specs or ["strategies/smc_baseline.json"]
    try:
        loaded = [(p, load_spec(p)) for p in specs]
        for p, s in loaded:
            describe(s)          # validates
    except SpecError as e:
        raise SystemExit("Invalid strategy file:\n  - " + "\n  - ".join(e.errors))

    if a.command == "describe":
        for p, s in loaded:
            print(f"\n{p}:\n  - " + "\n  - ".join(describe(s)))
        return

    if a.command in ("test", "backtest"):
        bars, m1 = load_real()
        suffix = ""
    else:
        m1 = synthetic_m1(n_days=10 * 260, start="2015-01-01", seed=7)
        bars = resample(m1, cfg.timeframe)
        suffix = " (random-walk demo)"
    for p, s in loaded:
        print(f"\n=== {s.get('name', p)}{suffix} ===")
        run_study(bars, s, cfg=cfg, m1=m1, label_suffix=suffix)


if __name__ == "__main__":
    main()
