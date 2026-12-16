"""Tests for the strategy-spec engine (the part the AI will drive)."""
import json

import numpy as np
import pandas as pd
import pytest

from smc_lab import indicators as I
from smc_lab.config import Params
from smc_lab.data import resample, synthetic_m1
from smc_lab.engine import run_spec
from smc_lab.spec import SpecError, describe, validate
from smc_lab.strategy import run_strategy

COLS = ["direction", "fill_time", "exit_time", "entry", "stop", "target", "r"]


def load(name):
    with open(f"strategies/{name}.json") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def data():
    m1 = synthetic_m1(n_days=300, seed=21)
    return m1, resample(m1, "5min")


def test_spec_reproduces_original_smc_engine(data):
    m1, bars = data
    a = run_strategy(bars, Params(), m1)[COLS].reset_index(drop=True)
    b = run_spec(bars, load("smc_baseline"), m1)[COLS].reset_index(drop=True)
    pd.testing.assert_frame_equal(a, b)


@pytest.mark.parametrize("name", ["smc_daily_bias", "ob_trend_continuation", "asia_sweep_ote", "turtle_soup_pdl", "silver_bullet"])
def test_no_lookahead_any_spec(data, name):
    """Truncating the future must not change any finished trade (covers HTF candles and indicators)."""
    m1, bars = data
    spec = load(name)
    full = run_spec(bars, spec, m1)
    cut = bars.index[int(len(bars) * 0.6)]
    part = run_spec(bars[bars.index < cut], spec, m1[m1.index < cut])
    margin = cut - pd.Timedelta(hours=12)
    a = full[full["exit_time"] < margin][COLS].reset_index(drop=True)
    b = part[part["exit_time"] < margin][COLS].reset_index(drop=True)
    assert len(a) >= 3
    pd.testing.assert_frame_equal(a, b)


def test_htf_values_only_from_closed_candles(data):
    _, bars = data
    vals = I.evaluate(bars, {"ind": "close", "tf": "1h"}, {})
    h1 = I.htf_bars(bars, "1h")
    for t in np.random.default_rng(0).choice(len(bars), 200, replace=False):
        if np.isnan(vals[t]):
            continue
        bar_close = bars.index[t].tz_localize(None) + pd.Timedelta("5min")
        closed = h1[h1.index + pd.Timedelta("1h") <= bar_close]
        assert vals[t] == closed["close"].iloc[-1]


def test_conditions_strategy_has_no_edge_on_noise():
    m1 = synthetic_m1(n_days=1300, seed=8)
    spec = {"name": "noise check", "entry": {"type": "conditions", "long": [
        {"left": {"ind": "ema", "period": 20}, "op": "crosses_above", "right": {"ind": "ema", "period": 50}}]},
        "stop": {"type": "atr", "period": 14, "mult": 2.0}, "target": {"type": "rr", "value": 1.5}}
    t = run_spec(resample(m1, "5min"), spec, m1)
    g = (t["gross_pips"] / t["risk_pips"]).to_numpy()
    se = g.std(ddof=1) / np.sqrt(len(g))
    assert len(g) > 300 and abs(g.mean()) < 3 * se


def test_mirrored_short_rules_match_explicit_short_rules(data):
    m1, bars = data
    long_only = {"name": "x", "direction": "short", "entry": {"type": "conditions", "long": [
        {"left": {"ind": "rsi", "period": 14}, "op": "crosses_above", "right": 30}]},
        "stop": {"type": "pips", "value": 8}, "target": {"type": "rr", "value": 2}}
    explicit = json.loads(json.dumps(long_only))
    explicit["entry"]["short"] = [{"left": {"ind": "rsi", "period": 14}, "op": "crosses_below", "right": 70}]
    a, b = run_spec(bars, long_only, m1), run_spec(bars, explicit, m1)
    assert len(a) > 20
    np.testing.assert_allclose(a["r"].to_numpy(), b["r"].to_numpy(), atol=1e-6)


def test_validation_reports_every_problem():
    bad = {"entry": {"type": "conditions", "long": [{"left": {"ind": "macd"}, "op": "=>", "right": 1}]},
           "stop": {"type": "atr"}, "sessions": ["tokyo"], "filters": [{"type": "moon_phase"}]}
    with pytest.raises(SpecError) as e:
        validate(bad)
    msg = " ".join(e.value.errors)
    for word in ("macd", "op", "stop", "tokyo", "filters"):
        assert word in msg


def test_describe_is_plain_english():
    lines = describe(load("smc_daily_bias"))
    assert any("1D bias" in x for x in lines)
