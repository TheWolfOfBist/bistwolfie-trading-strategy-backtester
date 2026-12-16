"""SMC Edge Lab — command line entry point.

    python run.py download [--market XAUUSD]        # 1-minute data, 2015 -> last full month (default: all markets)
    python run.py test strategies/smc_baseline.json # full study of one strategy on real data -> reports/
    python run.py test strategies/*.json            # several strategies, one report each
    python run.py describe strategies/x.json        # plain-English summary of a strategy file
    python run.py demo [strategy.json]              # same pipeline on random-walk data (sanity check)
"""
import argparse
import os
from datetime import datetime

import pandas as pd

from smc_lab import instruments
from smc_lab.config import StudyConfig
from smc_lab.data import clean, download_histdata, load_raw_m1, resample, synthetic_m1
from smc_lab.spec import SpecError, describe
from smc_lab.study import load_spec, run_study

def m1_path(sym):
    return f"data/{sym.lower()}_1m.parquet"


def load_real(sym="EURUSD", timeframe="5min"):
    """1-minute and signal bars in engine units (1 pip = 0.0001, see smc_lab/instruments.py)."""
    inst = instruments.get(sym)
    if not os.path.exists(m1_path(inst.symbol)):
        raise SystemExit(f"No {inst.symbol} data yet. Run: python run.py download --market {inst.symbol}")
    m1 = instruments.to_engine(pd.read_parquet(m1_path(inst.symbol)), inst)
    return resample(m1, timeframe), m1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["download", "test", "describe", "demo", "backtest"])
    ap.add_argument("specs", nargs="*", help="strategy JSON files")
    ap.add_argument("--market", default="all", help="EURUSD, XAUUSD, NAS100 or all")
    ap.add_argument("--start-year", type=int, default=2015)
    ap.add_argument("--end-year", type=int, default=datetime.now().year)
    a = ap.parse_args()
    cfg = StudyConfig()

    if a.command == "download":
        markets = list(instruments.INSTRUMENTS) if a.market == "all" else [instruments.get(a.market).symbol]
        os.makedirs("data", exist_ok=True)
        for sym in markets:
            inst = instruments.get(sym)
            print(f"Downloading {sym} M1 {a.start_year}-{a.end_year} from HistData.com ...")
            download_histdata(range(a.start_year, a.end_year + 1), pair=inst.histdata)
            try:
                m1 = clean(load_raw_m1(pair=inst.histdata))
            except FileNotFoundError as e:   # one market failing must not block the others
                print(f"  {sym}: SKIPPED ({e})")
                continue
            m1.to_parquet(m1_path(sym))
            print(f"Saved {len(m1):,} {sym} 1-minute bars to {m1_path(sym)} "
                  f"({m1.index[0]:%Y-%m-%d} -> {m1.index[-1]:%Y-%m-%d})")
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

    cache = {}
    for p, s in loaded:
        if a.command in ("test", "backtest"):
            sym = instruments.get(s.get("market", "EURUSD")).symbol
            cache.setdefault(sym, load_real(sym, cfg.timeframe))
            (bars, m1), suffix = cache[sym], ""
        else:
            # random walk in engine units: the same synthetic data serves every market
            if "demo" not in cache:
                m = synthetic_m1(n_days=10 * 260, start="2015-01-01", seed=7)
                cache["demo"] = (resample(m, cfg.timeframe), m)
            (bars, m1), suffix = cache["demo"], " (random-walk demo)"
        print(f"\n=== {s.get('name', p)}{suffix} ===")
        run_study(bars, s, cfg=cfg, m1=m1, label_suffix=suffix)


if __name__ == "__main__":
    main()
