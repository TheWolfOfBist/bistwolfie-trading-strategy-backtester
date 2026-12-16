"""Three markets share one engine: prices are scaled so 1 pip/point = 0.0001 (smc_lab/instruments.py)."""
import numpy as np
import pandas as pd
import pytest

from smc_lab import instruments
from smc_lab.data import resample, synthetic_m1
from smc_lab.engine import run_spec
from smc_lab.spec import SpecError, describe, validate
from smc_lab.webdata import decode, encode

SEQ = {"name": "t", "sessions": ["london", "ny_am"],
       "entry": {"type": "ict_sequence", "liquidity": {"type": "prev_day"}, "confirmation": {"type": "mss", "within_bars": 24},
                 "zone": {"type": "fvg", "entry": "ce"}},
       "target": {"type": "rr", "value": 2.0}}


@pytest.fixture(scope="module")
def m1():
    return synthetic_m1(n_days=80, seed=11)


def test_aliases_and_units():
    assert instruments.get("gold").symbol == "XAUUSD"
    assert instruments.get("nq").symbol == "NAS100"
    assert instruments.get("XAUUSD").scale == pytest.approx(0.001)
    assert instruments.get("NAS100").grid == 10
    with pytest.raises(KeyError):
        instruments.get("BTCUSD")


def test_market_defaults_follow_market():
    g = validate({**SEQ, "market": "XAUUSD"})
    assert g["costs"]["cost_pips"] == 3.0 and g["risk_limits"]["max_risk_pips"] == 150.0
    n = validate({**SEQ, "market": "nasdaq", "costs": {"cost_pips": 2.5}})
    assert n["market"] == "NAS100" and n["costs"]["cost_pips"] == 2.5
    assert validate(SEQ)["market"] == "EURUSD"
    assert "points" in " ".join(describe(n))
    with pytest.raises(SpecError):
        validate({**SEQ, "market": "BTCUSD"})


def test_scaling_gives_identical_trades(m1):
    """Gold priced 1000x EURUSD with a 1000x pip must produce exactly the same R results."""
    gold = instruments.get("XAUUSD")
    real_gold = m1 * 1000          # a 'gold' series whose pip moves match EURUSD pips
    eng = instruments.to_engine(real_gold, gold)
    spec_e = {**SEQ, "market": "EURUSD", "costs": {"cost_pips": 1.0}, "risk_limits": {"min_risk_pips": 3, "max_risk_pips": 30}}
    spec_g = {**spec_e, "market": "XAUUSD"}
    spec_e["entry"] = {**SEQ["entry"], "liquidity": {"type": "swing"}}
    spec_g = {**spec_e, "market": "XAUUSD"}
    a = run_spec(resample(m1, "5min"), validate(spec_e), m1)
    b = run_spec(resample(eng, "5min"), validate(spec_g), eng)
    assert len(a) > 5 and len(a) == len(b)
    np.testing.assert_allclose(a["r"].to_numpy(), b["r"].to_numpy(), atol=1e-9)


@pytest.mark.parametrize("sym,base", [("EURUSD", 1.1), ("XAUUSD", 2000.0), ("NAS100", 15000.0)])
def test_webdata_roundtrip_per_market(m1, sym, base):
    inst = instruments.get(sym)
    real = (m1.iloc[:5000] - 1.10) / 0.0001 * inst.pip + base
    real = (real * inst.grid).round() / inst.grid
    out = decode(encode(real, scale=inst.grid))
    assert (out.index == real.index).all()
    np.testing.assert_allclose(out.to_numpy(), real.to_numpy(), atol=1e-9, rtol=0)


def test_webdata_rounds_off_grid_index_prices(m1):
    real = (m1.iloc[:2000] - 1.0) * 1e5 + 15000.033   # prices with 3 decimals
    with pytest.raises(ValueError):
        encode(real, scale=10)
    out = decode(encode(real, scale=10, max_err=0.05))
    assert (out - real).abs().to_numpy().max() <= 0.05 + 1e-9
