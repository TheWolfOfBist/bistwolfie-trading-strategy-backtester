"""Tests for the browser data format and the Pyodide glue layer."""
import json

import numpy as np
import pandas as pd

from smc_lab import web_runner, webdata
from smc_lab.assistant import extract_spec, respond, system_prompt
from smc_lab.data import synthetic_m1


def _quotes(days=30):
    m1 = synthetic_m1(n_days=days, seed=2)
    m1 = (m1 * 1e5).round() / 1e5
    m1["high"] = m1[["open", "high", "close"]].max(axis=1)
    m1["low"] = m1[["open", "low", "close"]].min(axis=1)
    return m1


def test_webdata_roundtrip_is_lossless():
    m1 = _quotes()
    back = webdata.decode(webdata.encode(m1))
    assert (back.index == m1.index).all()
    np.testing.assert_array_equal(back.to_numpy(), m1.to_numpy())


def test_webdata_handles_weekend_gaps_and_large_moves():
    m1 = _quotes(10)
    m1 = m1[m1.index.dayofweek < 5].copy()
    m1.iloc[500, :] += 0.05            # 500-pip jump forces int32 columns
    m1["high"] = m1[["open", "high", "close"]].max(axis=1)
    m1["low"] = m1[["open", "low", "close"]].min(axis=1)
    back = webdata.decode(webdata.encode(m1))
    np.testing.assert_allclose(back.to_numpy(), m1.to_numpy(), atol=1e-9)


def test_web_runner_check_and_run():
    buf = webdata.encode(_quotes(300))
    info = json.loads(web_runner.load_data(buf))
    assert info["bars"] > 0
    bad = json.loads(web_runner.check(json.dumps({"entry": {"type": "ict_sequence", "zone": {"type": "x"}}})))
    assert not bad["ok"] and bad["errors"]
    with open("strategies/smc_baseline.json") as f:
        good = json.loads(web_runner.check(f.read()))
    assert good["ok"] and good["rules"]
    out = json.loads(web_runner.run(json.dumps(good["spec"])))
    assert out["summary"]["trades"] > 0 and out["report_html"].startswith("<!DOCTYPE html>")


def test_assistant_repairs_invalid_spec_once():
    replies = iter(['```strategy\n{"entry":{"type":"ict_sequence","zone":{"type":"breaker"}}}\n```',
                    'ok\n```strategy\n{"entry":{"type":"ict_sequence","zone":{"type":"order_block"}}}\n```'])
    seen = []
    turn = respond(lambda h: (seen.append(h[-1]["content"]), next(replies))[1], [{"role": "user", "content": "x"}])
    assert turn.spec["entry"]["zone"]["type"] == "order_block"
    assert seen[1].startswith("VALIDATION ERRORS")


def test_prompt_contains_every_block():
    p = system_prompt()
    for word in ("fvg_tap", "ob_tap", "breaker_tap", "ict_sequence", "prev_week", "silver_bullet_am", "range_pos"):
        assert word in p
    assert extract_spec("no block here")[1] is None
