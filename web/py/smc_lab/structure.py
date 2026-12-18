"""Market-structure primitives: swings, fair value gaps, killzones.

Look-ahead rule: a swing at bar i needs n bars to its right, so it is only
*known* after bar i+n has closed. Callers must respect `confirm_index`.
"""
import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view


def swing_flags(high: np.ndarray, low: np.ndarray, n: int):
    """Boolean arrays marking fractal swing highs / lows (strict on the left side)."""
    N = len(high)
    sh = np.zeros(N, bool)
    sl = np.zeros(N, bool)
    if N < 2 * n + 1:
        return sh, sl
    w_h = sliding_window_view(high, 2 * n + 1)
    w_l = sliding_window_view(low, 2 * n + 1)
    mid_h, mid_l = w_h[:, n], w_l[:, n]
    sh_c = (mid_h > w_h[:, :n].max(1)) & (mid_h >= w_h[:, n + 1:].max(1))
    sl_c = (mid_l < w_l[:, :n].min(1)) & (mid_l <= w_l[:, n + 1:].min(1))
    sh[n:N - n] = sh_c
    sl[n:N - n] = sl_c
    return sh, sl


def bullish_fvg(high: np.ndarray, low: np.ndarray, k: int):
    """3-candle bullish FVG ending at bar k: gap between high[k-2] and low[k].

    Returns (bottom, top) or None.
    """
    if k < 2:
        return None
    bottom, top = high[k - 2], low[k]
    return (bottom, top) if top > bottom else None


def killzone_labels(index: pd.DatetimeIndex, killzones) -> np.ndarray:
    """Label each bar with its killzone name ('' if outside). Index must be NY time."""
    hours = index.hour.to_numpy()
    labels = np.full(len(index), "", dtype=object)
    for name, start, end in killzones:
        labels[(hours >= start) & (hours < end)] = name
    return labels
