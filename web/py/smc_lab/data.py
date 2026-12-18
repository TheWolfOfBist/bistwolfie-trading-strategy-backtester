"""Data acquisition and preparation.

Source: HistData.com free 1-minute bars (bid) for EURUSD, XAUUSD and NSXUSD (Nasdaq 100). Timestamps are EST
*without* daylight saving (fixed UTC-5); we convert them to real New York
time so ICT killzones line up correctly across DST changes.
"""
from __future__ import annotations

import glob
import io
import os
import zipfile
from datetime import datetime

import numpy as np
import pandas as pd

RAW_DIR = "data/raw"


def download_histdata(years, pair="eurusd", out_dir=RAW_DIR):
    """Download yearly (or monthly, for the current year) M1 zip files."""
    from histdata import download_hist_data
    from histdata.api import Platform, TimeFrame

    os.makedirs(out_dir, exist_ok=True)
    now = datetime.now()
    for y in years:
        if y < now.year:
            jobs = [(y, None)]
        else:
            jobs = [(y, m) for m in range(1, now.month)]  # completed months only
        for year, month in jobs:
            tag = f"{year}" + (f"{month:02d}" if month else "")
            if glob.glob(os.path.join(out_dir, f"*{pair.upper()}*{tag}*.zip")):
                print(f"  {tag}: already downloaded")
                continue
            print(f"  {tag}: downloading ...")
            try:
                download_hist_data(year=str(year), month=month, pair=pair,
                                   time_frame=TimeFrame.ONE_MINUTE,
                                   platform=Platform.GENERIC_ASCII,
                                   output_directory=out_dir, verbose=False)
            except Exception as e:  # keep going; a missing month is reported, not fatal
                print(f"  {tag}: FAILED ({e})")


def _read_histdata_csv(raw: bytes) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(raw), sep=";", header=None,
                     names=["ts", "open", "high", "low", "close", "volume"])
    idx = pd.to_datetime(df["ts"], format="%Y%m%d %H%M%S")
    df.index = idx.dt.tz_localize("Etc/GMT+5").dt.tz_convert("America/New_York")
    return df[["open", "high", "low", "close"]]


def load_raw_m1(raw_dir=RAW_DIR, pair="eurusd") -> pd.DataFrame:
    frames = []
    for z in sorted(glob.glob(os.path.join(raw_dir, f"*{pair.upper()}*.zip"))):
        with zipfile.ZipFile(z) as zf:
            for name in zf.namelist():
                if name.lower().endswith(".csv"):
                    frames.append(_read_histdata_csv(zf.read(name)))
    if not frames:
        raise FileNotFoundError(f"No {pair.upper()} HistData zip files in {raw_dir}. Run: python run.py download")
    m1 = pd.concat(frames).sort_index()
    return m1[~m1.index.duplicated(keep="first")]


def resample(m1: pd.DataFrame, tf="5min") -> pd.DataFrame:
    out = m1.resample(tf, label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"})
    return out.dropna()


def clean(bars: pd.DataFrame) -> pd.DataFrame:
    """Basic sanity filters: drop inverted/zero bars and absurd spikes."""
    b = bars[(bars["high"] >= bars["low"]) & (bars["low"] > 0)].copy()
    rng = (b["high"] - b["low"])
    med = rng.rolling(2000, min_periods=50).median()
    spike = rng > (med * 40).fillna(np.inf)
    return b[~spike]


def synthetic_m1(n_days=500, seed=0, start="2019-01-01") -> pd.DataFrame:
    """Random-walk EURUSD-like 1-minute bars with realistic intraday volatility.

    There is by construction NO exploitable pattern in this data, so any
    honest backtest must show ~zero edge before costs (negative after costs)
    and no difference versus random entries. This is our sanity check against
    bugs and look-ahead bias.
    """
    rng = np.random.default_rng(seed)
    days = pd.bdate_range(start, periods=n_days, tz="America/New_York")
    per_day = 24 * 60
    idx = days.repeat(per_day) + pd.to_timedelta(np.tile(np.arange(per_day), n_days), unit="min")
    hours = (idx.hour + idx.minute / 60).to_numpy()
    # volatility seasonality: quiet Asia, active London & New York
    vol = 0.6 + 0.9 * np.exp(-((hours - 3.5) ** 2) / 4) + 1.1 * np.exp(-((hours - 9) ** 2) / 4)
    sub = 4  # ticks per minute, for realistic minute OHLC
    sigma = 0.00012 * vol  # ~1.2 pip per minute std in active hours
    shocks = (rng.standard_normal((len(idx), sub)).astype(np.float32) * (sigma[:, None] / np.sqrt(sub)).astype(np.float32))
    path = 1.10 + np.cumsum(shocks.ravel(), dtype=np.float64).reshape(len(idx), sub)
    open_ = np.concatenate([[1.10], path[:-1, -1]])
    return pd.DataFrame({"open": open_, "high": np.maximum(open_, path.max(1)),
                         "low": np.minimum(open_, path.min(1)), "close": path[:, -1]}, index=idx)
