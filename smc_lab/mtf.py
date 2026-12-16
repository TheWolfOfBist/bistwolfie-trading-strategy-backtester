"""Multi-timeframe building blocks.

Every step of a strategy can live on its own timeframe: liquidity from the 1h
swings, a 15-minute MSS, a 1h FVG as the entry zone, a weekly order block as
context, all while signals run on the base chart and fills on 1-minute data.

The one rule that keeps this honest: a higher-timeframe (HTF) value is used on
the base chart only after the HTF candle that produced it has CLOSED
(indicators.to_base). Zone touches are the exception: an HTF zone, once its
candle has closed, is checked against every base candle in real time, the way a
trader watches a level drawn from the higher timeframe.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import indicators as I
from .config import PIP
from .structure import swing_flags

TF_MINUTES = {"1min": 1, "5min": 5, "15min": 15, "1h": 60, "4h": 240, "1D": 1440, "1W": 10080}
BASE_TFS = ("1min", "5min", "15min", "1h", "4h")
STEP_TFS = ("5min", "15min", "1h", "4h", "1D", "1W")


def htf(F: pd.DataFrame, tf: str, cache: dict | None = None) -> pd.DataFrame:
    """HTF candles of frame F (works on the mirrored chart too), cached per frame."""
    if cache is None:
        return I.htf_bars(F, tf)
    key = ("htf", id(F), tf)
    if key not in cache:
        cache[key] = I.htf_bars(F, tf)
    return cache[key]


def to_base(values, h: pd.DataFrame, tf: str, F: pd.DataFrame) -> np.ndarray:
    """Values computed on HTF candles -> base candles (value of the last HTF candle closed by each base close)."""
    return I.to_base(pd.Series(np.asarray(values, float), index=h.index), tf, F.index, I.base_step(F))


def swing_high_levels(F: pd.DataFrame, tf: str, n: int, cache=None) -> np.ndarray:
    """Most recent CONFIRMED swing high of the HTF chart, as known at the close of each base candle."""
    h = htf(F, tf, cache)
    H, L = h["high"].to_numpy(float), h["low"].to_numpy(float)
    sh, _ = swing_flags(H, L, n)
    piv = np.flatnonzero(sh)
    lv = np.full(len(h), np.nan)
    pos = np.searchsorted(piv + n, np.arange(len(h)), side="right") - 1   # confirmed n candles later
    ok = pos >= 0
    lv[ok] = H[piv[pos[ok]]]
    return to_base(lv, h, tf, F)


def closed_htf_pos(F: pd.DataFrame, h: pd.DataFrame, tf: str) -> np.ndarray:
    """For each base candle, position of the last HTF candle that closed by its close (-1 if none)."""
    return I.closed_pos(h.index + pd.Timedelta(I._TF[tf]), F.index, I.base_step(F))


# ------------------------------------------------------------------ HTF zones as context
def _zone_list(h: pd.DataFrame, kind: str, min_gap: float, disp_mult: float):
    """Bullish (support) zones created on HTF candles: list of (created_pos, bottom, top)."""
    O, H, L, C = (h[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    a = I.atr(h, 14).to_numpy(float)
    atr = np.concatenate([[np.nan], a[:-1]])
    out, bear = [], []
    for t in range(len(h)):
        if kind in ("ifvg", "breaker"):
            keep = []
            for z in bear:
                if C[t] > z[2]:
                    out.append((t, z[1], z[2]))     # resistance closed through -> support
                else:
                    keep.append(z)
            bear = keep
        if kind in ("fvg", "ifvg") and t >= 2:
            if kind == "fvg" and L[t] - H[t - 2] >= min_gap:
                out.append((t, H[t - 2], L[t]))
            if kind == "ifvg" and L[t - 2] - H[t] >= min_gap:
                bear.append((t, H[t], L[t - 2]))
        if kind in ("order_block", "breaker"):
            body = C[t] - O[t]
            if np.isfinite(atr[t]) and abs(body) >= disp_mult * atr[t]:
                for k in range(t - 1, max(t - 6, -1), -1):
                    if body > 0 and C[k] < O[k]:
                        if kind == "order_block" and C[t] > H[k]:
                            out.append((t, L[k], H[k]))
                        break
                    if body < 0 and C[k] > O[k]:
                        if kind == "breaker" and C[t] < L[k]:
                            bear.append((t, L[k], H[k]))
                        break
    return out


def zone_touch(F: pd.DataFrame, kind: str, tf: str, within_bars: int = 12, min_gap_pips: float = 0.0,
               disp_mult: float = 1.5, max_age: int = 100, cache=None) -> np.ndarray:
    """True on base candles where price traded into a live bullish HTF zone within the last `within_bars` candles.

    A zone goes live once the HTF candle that created it has closed, dies when a base candle closes below its
    bottom, and expires `max_age` HTF candles after creation.
    """
    h = htf(F, tf, cache)
    zones = _zone_list(h, kind, min_gap_pips * PIP, disp_mult)
    N = len(F)
    out = np.zeros(N, bool)
    if not zones:
        return out
    closes = (h.index + pd.Timedelta(I._TF[tf])).as_unit("ns").asi8
    base_close = (I._wall(F.index) + I.base_step(F)).as_unit("ns").asi8
    live_from = np.searchsorted(base_close, closes[[z[0] for z in zones]], side="left")
    exp_pos = np.array([z[0] + max_age for z in zones])
    expire_ns = np.where(exp_pos < len(closes), closes[np.minimum(exp_pos, len(closes) - 1)], np.iinfo(np.int64).max)
    die_at = np.searchsorted(base_close, expire_ns, side="right")
    L, C = F["low"].to_numpy(float), F["close"].to_numpy(float)
    order = np.argsort(live_from, kind="stable")
    active, j, last = [], 0, -10**9
    for t in range(N):
        while j < len(order) and live_from[order[j]] <= t:
            z = order[j]
            active.append((die_at[z], zones[z][1], zones[z][2]))
            j += 1
        if active:
            keep = []
            for d, bot, top in active:
                if t >= d or C[t] < bot:
                    continue
                if L[t] <= top:
                    last = t
                keep.append((d, bot, top))
            active = keep
        out[t] = t - last < within_bars
    return out


# ------------------------------------------------------------------ HTF entry zones inside an ICT sequence
def htf_entry_zone(h_arrays, hp_from: int, hp_to: int, kind: str, min_gap: float):
    """Latest bullish FVG / down-close order-block candle among HTF candles hp_from..hp_to (all closed)."""
    O, H, L, C = h_arrays
    for k in range(hp_to, hp_from - 1, -1):
        if k < 0:
            break
        if kind == "fvg" and k >= 2 and L[k] - H[k - 2] >= min_gap:
            return H[k - 2], L[k]
        if kind == "order_block" and C[k] < O[k]:
            return L[k], H[k]
    return None
