"""Tests for the ICT / SMC / price-action building blocks."""
import numpy as np
import pandas as pd
import pytest

from smc_lab import ict
from smc_lab import indicators as I
from smc_lab.data import resample, synthetic_m1
from smc_lab.engine import run_spec

COLS = ["direction", "fill_time", "exit_time", "entry", "stop", "target", "r"]
LIQ_TYPES = [{"type": "swing"}, {"type": "equal_levels"}, {"type": "prev_day"}, {"type": "prev_week"},
             {"type": "asia"}, {"type": "session", "session": "london"}]


@pytest.fixture(scope="module")
def data():
    m1 = synthetic_m1(n_days=200, seed=31)
    return m1, resample(m1, "5min")


def bars_from(rows, start="2024-03-05 03:00"):
    idx = pd.date_range(start, periods=len(rows), freq="5min", tz="America/New_York")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close"], index=idx)


# ------------------------------------------------------------------ look-ahead
def _same_prefix(full, part, n):
    a, b = np.asarray(full, float)[:n], np.asarray(part, float)[:n]
    np.testing.assert_array_equal(np.isnan(a), np.isnan(b))
    np.testing.assert_allclose(a[~np.isnan(a)], b[~np.isnan(b)])


@pytest.mark.parametrize("mirrored", [False, True])
def test_features_never_use_future_bars(data, mirrored):
    _, bars = data
    F = I.mirror(bars) if mirrored else bars
    cut = int(len(F) * 0.55)
    P = F.iloc[:cut]
    for name in ict.FEATURES:
        ind = {"ind": name, "of": "prev_day"} if name == "sweep" else {"ind": name}
        _same_prefix(I.evaluate(F, ind, {}), I.evaluate(P, ind, {}), cut)
    for liq in LIQ_TYPES:
        a, ia = ict.liquidity_levels(F, liq)
        b, ib = ict.liquidity_levels(P, liq)
        _same_prefix(a, b, cut)
        np.testing.assert_array_equal(ia[:cut], ib[:cut])


SEQS = [({"type": "swing"}, {"type": "mss"}, {"type": "order_block"}),
        ({"type": "asia"}, {"type": "displacement"}, {"type": "ote"}),
        ({"type": "equal_levels"}, {"type": "mss"}, {"type": "fvg", "entry": "edge"}),
        ({"type": "prev_day"}, {"type": "mss"}, {"type": "fvg"})]


def _seq(liq, conf, zone, target=None):
    return {"name": "t", "sessions": ["london", "ny_am"], "target": target or {"type": "rr", "value": 2},
            "entry": {"type": "ict_sequence", "liquidity": liq, "confirmation": conf, "zone": zone}}


@pytest.mark.parametrize("liq,conf,zone", SEQS)
def test_sequences_no_lookahead(data, liq, conf, zone):
    m1, bars = data
    spec = _seq(liq, conf, zone)
    full = run_spec(bars, spec, m1)
    cut = bars.index[int(len(bars) * 0.6)]
    part = run_spec(bars[bars.index < cut], spec, m1[m1.index < cut])
    margin = cut - pd.Timedelta(hours=12)
    a = full[full["exit_time"] < margin][COLS].reset_index(drop=True)
    b = part[part["exit_time"] < margin][COLS].reset_index(drop=True)
    assert len(a) >= 1
    pd.testing.assert_frame_equal(a, b)


def test_liquidity_target_no_lookahead(data):
    m1, bars = data
    spec = _seq({"type": "swing"}, {"type": "mss"}, {"type": "fvg"}, {"type": "liquidity", "level": "prev_day"})
    full = run_spec(bars, spec, m1)
    cut = bars.index[int(len(bars) * 0.6)]
    part = run_spec(bars[bars.index < cut], spec, m1[m1.index < cut])
    margin = cut - pd.Timedelta(hours=12)
    a = full[full["exit_time"] < margin][COLS].reset_index(drop=True)
    b = part[part["exit_time"] < margin][COLS].reset_index(drop=True)
    pd.testing.assert_frame_equal(a, b)


def test_sequence_long_short_symmetry(data):
    m1, bars = data
    flip = lambda df: pd.DataFrame({"open": 2.2 - df["open"], "high": 2.2 - df["low"],
                                    "low": 2.2 - df["high"], "close": 2.2 - df["close"]}, index=df.index)
    spec = _seq({"type": "asia"}, {"type": "mss"}, {"type": "order_block"})
    a, b = run_spec(bars, spec, m1), run_spec(flip(bars), spec, flip(m1))
    assert len(a) == len(b) > 5
    np.testing.assert_array_equal(a["direction"].to_numpy(), -b["direction"].to_numpy())
    np.testing.assert_allclose(a["r"].to_numpy(), b["r"].to_numpy(), atol=1e-9)


# ------------------------------------------------------------------ definitions on hand-made candles
def test_engulfing_pin_inside():
    b = bars_from([[1.1010, 1.1012, 1.0998, 1.1000],    # bearish
                   [1.0999, 1.1015, 1.0997, 1.1013],    # bullish engulfing
                   [1.1010, 1.1012, 1.1004, 1.1006],    # inside bar
                   [1.1005, 1.1007, 1.0985, 1.1006]])   # bullish pin bar (long lower wick)
    p = ict.patterns(b)
    assert p["engulfing"].tolist() == [0, 1, 0, 0]
    assert p["inside_bar"].tolist() == [0, 0, 1, 0]
    assert p["pin_bar"].tolist() == [0, 0, 0, 1]


def test_fvg_created_then_tapped_once():
    b = bars_from([[1.1000, 1.1005, 1.0995, 1.1004],
                   [1.1004, 1.1030, 1.1003, 1.1028],    # displacement
                   [1.1028, 1.1040, 1.1020, 1.1038],    # gap: low 1.1020 > high[0] 1.1005
                   [1.1038, 1.1042, 1.1025, 1.1030],    # no touch yet
                   [1.1030, 1.1031, 1.1015, 1.1022],    # taps (low <= 1.1020)
                   [1.1022, 1.1023, 1.1010, 1.1018]])   # second touch ignored
    z = ict.zones(b, min_gap_pips=1.0)
    assert z["fvg_tap"].tolist() == [0, 0, 0, 0, 1, 0]
    assert z["fvg_level"][4] == pytest.approx(1.1020)


def test_turtle_soup_sweep_of_previous_day_low():
    day1 = [[1.1000, 1.1010, 1.0990, 1.1005]] * 288     # previous day: low 1.0990
    day2 = [[1.1000, 1.1002, 1.0995, 1.1000]] * 10 + [[1.1000, 1.1001, 1.0980, 1.0998]] \
        + [[1.0998, 1.1000, 1.0995, 1.0999]] * 5        # sweeps 1.0990 and closes back above
    b = bars_from(day1 + day2, start="2024-03-04 17:00")
    s = ict.sweep_events(b, {"type": "prev_day"})
    assert s.sum() == 1 and s[288 + 10] == 1


def test_structure_bos_and_choch():
    up, dn = [], []
    p = 1.1000
    for k in range(60):                    # zig-zag down, then a strong rally
        p += (-0.0004 if (k // 4) % 2 == 0 else 0.0002) if k < 40 else 0.0006
        up.append([p, p + 0.0002, p - 0.0002, p])
    st = ict.structure(bars_from(up), swing_n=2)
    assert st["choch"].sum() >= 1 and st["trend"][-1] == 1
    first_choch = np.flatnonzero(st["choch"])[0]
    assert st["bos"][first_choch] == 1 and first_choch >= 40


# ------------------------------------------------------------------ null model
@pytest.mark.parametrize("spec", [
    _seq({"type": "swing"}, {"type": "displacement"}, {"type": "order_block"}),
    {"name": "fvg tap", "entry": {"type": "conditions", "long": [{"left": {"ind": "fvg_tap"}, "op": ">", "right": 0}]},
     "stop": {"type": "swing", "lookback": 12}, "target": {"type": "rr", "value": 2}},
])
def test_no_edge_on_noise(spec):
    m1 = synthetic_m1(n_days=1300, seed=12)
    t = run_spec(resample(m1, "5min"), spec, m1)
    g = (t["gross_pips"] / t["risk_pips"]).to_numpy()
    se = g.std(ddof=1) / np.sqrt(len(g))
    assert len(g) > 300 and abs(g.mean()) < 3 * se, f"gross {g.mean():.3f}R, se {se:.3f}, n={len(g)}"
