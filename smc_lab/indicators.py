"""Indicators, all computed so that the value at bar t uses only data up to the CLOSE of bar t.

Higher-timeframe (HTF) values are taken from the last HTF candle that had
fully closed by the close of bar t. The forex trading day rolls over at
17:00 New York time, so daily candles are built on that boundary.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

_TF = {"1min": "1min", "5min": "5min", "15min": "15min", "1h": "1h", "4h": "4h", "1D": "1D", "1W": "7D"}
_ANCHOR = pd.Timedelta(hours=7)   # 17:00 NY + 7h = midnight -> daily/4h candles start at 17:00 NY


def mirror(df: pd.DataFrame) -> pd.DataFrame:
    """Price chart turned upside down: every long rule becomes the matching short rule."""
    return pd.DataFrame({"open": -df["open"], "high": -df["low"], "low": -df["high"], "close": -df["close"]},
                        index=df.index)


def _wall(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """New York wall-clock time without tz info (so 17:00 stays 17:00 across DST)."""
    return index.tz_localize(None) if index.tz is not None else index


def htf_bars(df: pd.DataFrame, tf: str) -> pd.DataFrame:
    """Higher-timeframe candles indexed by their wall-clock START time."""
    wall = _wall(df.index)
    if tf == "1W":   # trading week: Sunday 17:00 NY -> Friday close
        day = (wall + _ANCHOR).floor("1D")
        key = day - pd.to_timedelta(day.weekday, unit="D") - _ANCHOR
    elif tf in ("1D", "4h"):
        key = (wall + _ANCHOR).floor(_TF[tf]) - _ANCHOR
    else:
        key = wall.floor(_TF[tf])
    g = df.groupby(key)
    return pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(),
                         "low": g["low"].min(), "close": g["close"].last()})


def closed_pos(closes: pd.DatetimeIndex, base_index: pd.DatetimeIndex, base_step: pd.Timedelta) -> np.ndarray:
    """For each base bar, the position of the last period whose (wall-clock) close is <= the bar's close; -1 if none."""
    base_close = _wall(base_index) + base_step
    return np.searchsorted(closes.as_unit("ns").asi8, base_close.as_unit("ns").asi8, side="right") - 1


def to_base(htf_series: pd.Series, tf: str, base_index: pd.DatetimeIndex, base_step: pd.Timedelta) -> np.ndarray:
    """Map HTF values onto base bars: value of the last HTF candle that closed at or before each base bar's close."""
    closes = htf_series.index + pd.Timedelta(_TF[tf])          # wall-clock close of each HTF candle
    pos = closed_pos(closes, base_index, base_step)
    out = np.full(len(base_index), np.nan)
    ok = pos >= 0
    out[ok] = htf_series.to_numpy(float)[pos[ok]]
    return out


def base_step(df: pd.DataFrame) -> pd.Timedelta:
    return pd.Series(df.index[:500]).diff().min() if len(df) > 1 else pd.Timedelta("5min")


def ema(x: pd.Series, n: int) -> pd.Series:
    return x.ewm(span=n, adjust=False, min_periods=n).mean()


def rsi(close: pd.Series, n: int) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def atr(df: pd.DataFrame, n: int) -> pd.Series:
    pc = df["close"].shift()
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def _compute(df: pd.DataFrame, ind: dict) -> pd.Series:
    k = ind["ind"]
    if k in {"open", "high", "low", "close"}:
        return df[k]
    if k == "ema":
        return ema(df["close"], ind["period"])
    if k == "sma":
        return df["close"].rolling(ind["period"]).mean()
    if k == "rsi":
        return rsi(df["close"], ind["period"])
    if k == "atr":
        return atr(df, ind["period"])
    if k == "highest":   # previous N bars, excluding the current one
        return df["high"].shift(1).rolling(ind["period"]).max()
    if k == "lowest":
        return df["low"].shift(1).rolling(ind["period"]).min()
    raise KeyError(k)


def evaluate(df: pd.DataFrame, ind, cache: dict) -> np.ndarray:
    """Return the indicator as a numpy array aligned to df (base timeframe)."""
    if not isinstance(ind, dict):
        return np.full(len(df), float(ind))
    from . import ict
    if ind["ind"] in ict.FEATURES:
        return ict.feature(df, ind, cache)
    key = (id(df), tuple(sorted((k, str(v)) for k, v in ind.items())))
    if key in cache:
        return cache[key]
    step = base_step(df)
    if ind["ind"] in {"prev_day_high", "prev_day_low"}:
        d = htf_bars(df, "1D")
        out = to_base(d["high" if ind["ind"] == "prev_day_high" else "low"], "1D", df.index, step)
    elif ind.get("tf"):
        h = htf_bars(df, ind["tf"])
        out = to_base(_compute(h, ind), ind["tf"], df.index, step)
    else:
        out = _compute(df, ind).to_numpy(float)
    cache[key] = out
    return out


def htf_bias(df: pd.DataFrame, tf="1D", method="prev_candle", period=20) -> np.ndarray:
    """+1 bullish, -1 bearish, 0 unknown, using only closed HTF candles."""
    h = htf_bars(df, tf)
    if method == "prev_candle":
        sig = np.sign(h["close"] - h["open"])
    else:
        sig = np.sign(h["close"] - ema(h["close"], period))
    step = base_step(df)
    out = to_base(pd.Series(sig.to_numpy(), index=h.index), tf, df.index, step)
    return np.nan_to_num(out, nan=0.0)
