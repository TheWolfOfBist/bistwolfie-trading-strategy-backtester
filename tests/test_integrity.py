"""Integrity tests: the backtest must not peek into the future, must treat
longs and shorts identically, and must find no edge in pure noise."""
import numpy as np
import pandas as pd
import pytest

from smc_lab.config import Params
from smc_lab.data import resample, synthetic_m1
from smc_lab.strategy import run_strategy
from smc_lab.structure import bullish_fvg, swing_flags

P = Params()
COLS = ["direction", "sweep_time", "mss_time", "fill_time", "exit_time", "entry", "stop", "target", "r"]


@pytest.fixture(scope="module")
def data():
    m1 = synthetic_m1(n_days=260, seed=11)
    return m1, resample(m1, "5min")


def test_no_lookahead_truncation(data):
    """Trades that are finished before a cut-off must be identical whether or
    not the data after the cut-off exists."""
    m1, bars = data
    full = run_strategy(bars, P, m1)
    cut = bars.index[len(bars) // 2]
    part = run_strategy(bars[bars.index < cut], P, m1[m1.index < cut])
    margin = cut - pd.Timedelta(hours=12)
    a = full[full["exit_time"] < margin][COLS].reset_index(drop=True)
    b = part[part["exit_time"] < margin][COLS].reset_index(drop=True)
    assert len(a) > 50
    pd.testing.assert_frame_equal(a, b)


def test_future_shock_does_not_change_past(data):
    """Inject a huge price spike in the future; earlier trades must not move."""
    m1, bars = data
    base = run_strategy(bars, P, m1)
    k = int(len(bars) * 0.7)
    b2, m2 = bars.copy(), m1.copy()
    b2.iloc[k:, :] += 0.05
    m2.loc[m2.index >= bars.index[k], :] += 0.05
    shocked = run_strategy(b2, P, m2)
    limit = bars.index[k] - pd.Timedelta(hours=12)
    a = base[base["exit_time"] < limit][COLS].reset_index(drop=True)
    b = shocked[shocked["exit_time"] < limit][COLS].reset_index(drop=True)
    pd.testing.assert_frame_equal(a, b)


def test_long_short_symmetry(data):
    """Flipping the chart upside down must turn every long into a short."""
    m1, bars = data
    flip = lambda df: pd.DataFrame({"open": 2.2 - df["open"], "high": 2.2 - df["low"],
                                    "low": 2.2 - df["high"], "close": 2.2 - df["close"]}, index=df.index)
    t = run_strategy(bars, P, m1)
    tf = run_strategy(flip(bars), P, flip(m1))
    assert len(t) == len(tf)
    np.testing.assert_array_equal(t["direction"].to_numpy(), -tf["direction"].to_numpy())
    np.testing.assert_allclose(t["r"].to_numpy(), tf["r"].to_numpy(), atol=1e-9)


def test_no_edge_in_random_walk():
    """On pure noise, gross expectancy must be statistically indistinguishable from zero."""
    m1 = synthetic_m1(n_days=1300, seed=3)
    t = run_strategy(resample(m1, "5min"), P, m1)
    g = (t["gross_pips"] / t["risk_pips"]).to_numpy()
    se = g.std(ddof=1) / np.sqrt(len(g))
    assert abs(g.mean()) < 3 * se, f"gross {g.mean():.3f}R vs se {se:.3f}"


def test_swing_and_fvg_primitives():
    h = np.array([1, 2, 3, 5, 3, 2, 1], float)
    l = h - 0.5
    sh, sl = swing_flags(h, l, 3)
    assert sh.tolist() == [False, False, False, True, False, False, False]
    assert bullish_fvg(np.array([1.0, 1.5, 2.5]), np.array([0.5, 1.0, 1.2]), 2) == (1.0, 1.2)
    assert bullish_fvg(np.array([1.0, 1.5, 2.5]), np.array([0.5, 1.0, 0.9]), 2) is None


def test_costs_are_charged(data):
    m1, bars = data
    t0 = run_strategy(bars, P.with_(cost_pips=0.0), m1)
    t1 = run_strategy(bars, P.with_(cost_pips=1.0), m1)
    np.testing.assert_allclose(t0["r"] - t1["r"], 1.0 / t0["risk_pips"], rtol=1e-9)
