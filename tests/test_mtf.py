"""Multi-timeframe steps, context filters, trade management and trading styles."""
import numpy as np
import pandas as pd
import pytest

from smc_lab import ict, mtf
from smc_lab import indicators as I
from smc_lab.data import synthetic_m1
from smc_lab.engine import run_spec
from smc_lab.spec import SpecError, describe, validate
from smc_lab.strategy import manage_exit
from smc_lab.study import prepare

COLS = ["direction", "fill_time", "exit_time", "entry", "stop", "target", "r"]


@pytest.fixture(scope="module")
def data():
    m1 = synthetic_m1(n_days=220, seed=41)
    bars, _ = prepare(m1, "5min")
    return m1, bars


def _same_prefix(full, part, n):
    a, b = np.asarray(full, float)[:n], np.asarray(part, float)[:n]
    np.testing.assert_array_equal(np.isnan(a), np.isnan(b))
    np.testing.assert_allclose(a[~np.isnan(a)], b[~np.isnan(b)])


def _truncation_equal(bars, m1, spec, min_trades=1, hours=36):
    full = run_spec(bars, spec, m1)
    cut = bars.index[int(len(bars) * 0.6)]
    part = run_spec(bars[bars.index < cut], spec, m1[m1.index < cut])
    margin = cut - pd.Timedelta(hours=hours)
    a = full[full["exit_time"] < margin][COLS].reset_index(drop=True)
    b = part[part["exit_time"] < margin][COLS].reset_index(drop=True)
    assert len(a) >= min_trades, f"only {len(a)} trades to compare"
    pd.testing.assert_frame_equal(a, b)
    return full


# ------------------------------------------------------------------ look-ahead: HTF features and levels
@pytest.mark.parametrize("tf", ["15min", "1h", "4h"])
@pytest.mark.parametrize("mirrored", [False, True])
def test_htf_features_never_use_future(data, tf, mirrored):
    _, bars = data
    F = I.mirror(bars) if mirrored else bars
    cut = int(len(F) * 0.55)
    P = F.iloc[:cut]
    for name in ("fvg_tap", "ob_tap", "ifvg_tap", "breaker_tap", "trend", "bos", "choch", "range_pos",
                 "engulfing", "displacement", "sweep"):
        ind = {"ind": name, "tf": tf}
        _same_prefix(I.evaluate(F, ind, {}), I.evaluate(P, ind, {}), cut)
        ind = {"ind": name, "tf": tf, "within": 6}
        _same_prefix(I.evaluate(F, ind, {}), I.evaluate(P, ind, {}), cut)
    for liq in ({"type": "swing", "tf": tf}, {"type": "equal_levels", "tf": tf}):
        a, ia = ict.liquidity_levels(F, liq)
        b, ib = ict.liquidity_levels(P, liq)
        _same_prefix(a, b, cut)
        np.testing.assert_array_equal(ia[:cut], ib[:cut])
    _same_prefix(mtf.swing_high_levels(F, tf, 3), mtf.swing_high_levels(P, tf, 3), cut)


@pytest.mark.parametrize("kind", ["fvg", "order_block", "ifvg", "breaker"])
@pytest.mark.parametrize("tf", ["1h", "1D"])
def test_htf_zone_context_never_uses_future(data, kind, tf):
    _, bars = data
    cut = int(len(bars) * 0.55)
    a = mtf.zone_touch(bars, kind, tf, 24)
    b = mtf.zone_touch(bars.iloc[:cut], kind, tf, 24)
    np.testing.assert_array_equal(a[:cut], b)
    assert a.any()


def test_htf_values_appear_only_after_the_candle_closed(data):
    _, bars = data
    trend = I.evaluate(bars, {"ind": "trend", "tf": "1h"}, {})
    h = I.htf_bars(bars, "1h")
    own = ict.structure(h)["trend"]
    for t in np.random.default_rng(1).choice(len(bars), 300, replace=False):
        close_t = bars.index[t].tz_localize(None) + pd.Timedelta("5min")
        closed = np.flatnonzero(h.index + pd.Timedelta("1h") <= close_t)
        if len(closed):
            assert trend[t] == own[closed[-1]]
        else:
            assert np.isnan(trend[t])


# ------------------------------------------------------------------ look-ahead: whole strategies
BASE = {"name": "t", "sessions": ["london", "ny_am"], "target": {"type": "rr", "value": 2}}
SEQ = {"type": "ict_sequence", "liquidity": {"type": "swing"}, "confirmation": {"type": "mss", "within_bars": 36},
       "zone": {"type": "fvg"}}
CASES = {
    "liquidity on 1h swings": {"entry": {**SEQ, "liquidity": {"type": "swing", "tf": "1h"}}},
    "MSS on 15m": {"entry": {**SEQ, "confirmation": {"type": "mss", "tf": "15min", "within_bars": 48}}},
    "FVG on 15m": {"entry": {**SEQ, "confirmation": {"type": "mss", "within_bars": 72}, "zone": {"type": "fvg", "tf": "15min"}}},
    "1h FVG left by the move after a 15m MSS": {"entry": {**SEQ, "liquidity": {"type": "prev_day"},
        "confirmation": {"type": "mss", "tf": "15min", "within_bars": 48}, "zone": {"type": "fvg", "tf": "1h"}},
        "target": {"type": "liquidity", "level": "prev_day", "min_rr": 1.0}},
    "OB on 15m": {"entry": {**SEQ, "zone": {"type": "order_block", "tf": "15min"}}},
    "weekly OB context": {"entry": SEQ, "filters": [{"type": "zone", "zone": "order_block", "tf": "1D", "within_bars": 288}]},
    "4h discount + 1h trend": {"entry": SEQ, "filters": [{"type": "premium_discount", "tf": "4h"},
                                                         {"type": "trend", "tf": "1h"}]},
    "managed": {"entry": SEQ, "management": {"breakeven_at_r": 1.0, "partial": {"at_r": 1.0, "pct": 50},
                                              "trail": {"start_r": 1.5, "distance_r": 1.0},
                                              "max_trades_per_day": 1, "flat_hour": 16}},
    "conditions with 1h FVG tap": {"entry": {"type": "conditions", "long": [
        {"left": {"ind": "fvg_tap", "tf": "1h", "within": 12}, "op": ">", "right": 0},
        {"left": {"ind": "choch"}, "op": ">", "right": 0}]}, "stop": {"type": "swing", "lookback": 12}},
}


@pytest.mark.parametrize("name", list(CASES))
def test_multi_timeframe_strategies_no_lookahead(data, name):
    m1, bars = data
    spec = {**BASE, **CASES[name]}
    if name == "conditions with 1h FVG tap":
        spec["sessions"] = []
    describe(spec)
    _truncation_equal(bars, m1, spec)


@pytest.mark.parametrize("tf", ["1min", "15min", "1h"])
def test_other_signal_timeframes_no_lookahead(data, tf):
    m1, _ = data
    m = m1[m1.index >= m1.index[-1] - pd.Timedelta(days=60)] if tf == "1min" else m1
    bars, m = prepare(m, tf)
    spec = {**BASE, "timeframe": tf, "sessions": [] if tf == "1h" else BASE["sessions"],
            "risk_limits": {"min_risk_pips": 1, "max_risk_pips": 200}, "entry": SEQ}
    _truncation_equal(bars, m, spec, hours=24 if tf != "1h" else 200)


# ------------------------------------------------------------------ management on hand-made prices
def test_breakeven_partial_and_trail():
    # entry 100, stop 90 (R = 10), target 130
    H = np.array([101, 111, 116, 121, 118, 112, 0.0]) + 0
    L = np.array([99, 100, 110, 115, 113, 99, 0.0])
    C = np.array([100, 110, 115, 120, 114, 105, 0.0])
    # breakeven at +1R: price later falls back to 100 -> out at entry
    x, px, why = manage_exit(H, L, C, 100, 90, 130, 0, 5, {"breakeven_at_r": 1.0})
    assert px == pytest.approx(100.0) and why == "breakeven"
    # 50% off at +1R (110), rest stopped at breakeven -> 0.5 R average
    x, px, why = manage_exit(H, L, C, 100, 90, 130, 0, 5, {"breakeven_at_r": 1.0, "partial": {"at_r": 1.0, "pct": 50}})
    assert px == pytest.approx(105.0)
    # trail 1R behind the best high after +1.5R: best 121 -> stop 111, hit on bar 5 (low 99)
    x, px, why = manage_exit(H, L, C, 100, 90, 130, 0, 5, {"trail": {"start_r": 1.5, "distance_r": 1.0}})
    assert (x, px, why) == (5, pytest.approx(111.0), "trail")


def test_stop_move_takes_effect_next_bar_only():
    H = np.array([100.5, 125.0, 0.0])
    L = np.array([99.5, 95.0, 0.0])         # bar 1 reaches +2.5R AND trades below the original entry
    C = np.array([100.0, 101.0, 0.0])
    x, px, why = manage_exit(H, L, C, 100, 90, 140, 0, 1, {"breakeven_at_r": 1.0})
    assert why == "time" and px == 101.0   # no breakeven exit on the same bar that triggered it


def test_flat_hour_and_daily_limit(data):
    m1, bars = data
    spec = {**BASE, "entry": SEQ, "management": {"flat_hour": 12, "max_trades_per_day": 1}}
    t = run_spec(bars, spec, m1)
    assert len(t) > 3
    ex = t["exit_time"].dt.tz_localize(None)
    fill = t["fill_time"].dt.tz_localize(None)
    same_day = ex.dt.normalize() == fill.dt.normalize()
    assert ((ex.dt.hour < 12) | ~same_day | (fill.dt.hour >= 12)).all()
    day = (fill + pd.Timedelta(hours=7)).dt.normalize()
    assert day.value_counts().max() == 1


# ------------------------------------------------------------------ styles and validation
def test_styles_set_defaults_user_values_win():
    sw = validate({**BASE, "entry": SEQ, "style": "swing", "market": "XAUUSD"})
    assert sw["timeframe"] == "1h" and sw["risk_limits"]["max_risk_pips"] == 750
    sc = validate({**BASE, "entry": SEQ, "style": "scalp", "management": {"max_hold_bars": 30}})
    assert sc["timeframe"] == "1min" and sc["management"]["max_hold_bars"] == 30 and sc["management"]["entry_window_bars"] == 15
    assert "swing trading on 1-hour candles" in describe({**BASE, "entry": SEQ, "style": "swing"})[0]


def test_validation_catches_mtf_mistakes():
    bad = {**BASE, "timeframe": "1h", "entry": {**SEQ, "zone": {"type": "fvg", "tf": "15min"},
                                                "liquidity": {"type": "prev_day", "tf": "4h"}},
           "filters": [{"type": "zone", "zone": "rejection_block", "tf": "1W"}],
           "management": {"partial": {"at_r": 1, "pct": 150}}}
    with pytest.raises(SpecError) as e:
        validate(bad)
    msg = " | ".join(e.value.errors)
    for frag in ("entry.zone.tf", "entry.liquidity.tf", "filters[0].zone", "partial.pct"):
        assert frag in msg


def test_describe_mentions_every_step_timeframe():
    txt = " ".join(describe({**BASE, **CASES["weekly OB context"],
                             "entry": {**SEQ, "confirmation": {"type": "mss", "tf": "15min"}, "zone": {"type": "fvg", "tf": "1h"}}}))
    assert "15-minute chart" in txt and "1-hour chart" in txt and "daily order block" in txt


def test_funnel_explains_where_setups_are_lost(data):
    from smc_lab.engine import funnel_text
    m1, bars = data
    st = {}
    run_spec(bars, {**BASE, "entry": SEQ, "filters": [{"type": "zone", "zone": "order_block", "tf": "1W"}]}, m1, st)
    assert st["sweeps"] >= st["confirmed"] >= st["zone_found"] >= st["risk_ok"] >= st["target_ok"] >= st["passed_filters"] >= st["filled"]
    assert "liquidity sweeps" in funnel_text(st)
