"""Glue between the browser (Pyodide web worker) and the engine. All inputs and outputs are JSON strings."""
from __future__ import annotations

import json
import os

import numpy as np

from . import instruments
from .config import StudyConfig
from .data import resample
from .report import verdict
from .spec import SpecError, describe, validate
from .study import TooFewTrades, prepare, run_study
from .webdata import decode

WEB_CFG = StudyConfig(n_random_sims=200, n_bootstrap=5000, n_monte_carlo=3000)
_STATE = {}   # market -> 1-minute bars (engine units)
_CACHE = {}   # resampled signal charts


def load_data(buf, market: str = "EURUSD") -> str:
    """Decode one market's 1-minute file (real prices) and keep it in engine units."""
    inst = instruments.get(market)
    raw = buf.to_bytes() if hasattr(buf, "to_bytes") else bytes(buf)   # JS Uint8Array or bytes
    m1 = instruments.to_engine(decode(raw), inst)
    _STATE.clear()          # one market in memory at a time (each is ~4 million candles)
    _CACHE.clear()
    _STATE[inst.symbol] = m1
    return json.dumps({"market": inst.symbol, "bars": len(m1),
                       "start": f"{m1.index[0]:%Y-%m-%d}", "end": f"{m1.index[-1]:%Y-%m-%d}"})


def loaded() -> str:
    return json.dumps(sorted(_STATE))


def check(spec_json: str) -> str:
    try:
        spec = validate(json.loads(spec_json))
        return json.dumps({"ok": True, "spec": spec, "rules": describe(spec)})
    except SpecError as e:
        return json.dumps({"ok": False, "errors": e.errors})
    except Exception as e:   # malformed JSON or unexpected structure
        return json.dumps({"ok": False, "errors": [str(e)]})


def _clean(x):
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if isinstance(x, (np.floating, float)):
        return None if not np.isfinite(x) else float(x)
    if isinstance(x, np.integer):
        return int(x)
    return x


def review_facts(res: dict) -> dict:
    """Compact, numbers-only description of a finished study for the AI reviewer (no raw trades)."""
    t = res["trades"]
    by = lambda col: {str(k): {"trades": int(len(g)), "avg_r": round(float(g.mean()), 3)} for k, g in t.groupby(col)["r"]}
    hold_min = (t["exit_time"] - t["fill_time"]).dt.total_seconds() / 60
    grid = res["grid"]
    gfacts = None
    if len(grid):
        gfacts = {"variations": int(len(grid)),
                  "positive_in_sample": int((grid["is_expectancy"] > 0).sum()),
                  "positive_out_of_sample": int((grid["oos_expectancy"] > 0).sum()),
                  "best_in_sample": {k: (v if isinstance(v, (str, int)) else round(float(v), 3))
                                     for k, v in (res["best_params"] or {}).items()}}
    yearly = t.groupby(t["fill_time"].dt.year)["r"].sum().round(2)
    s, b = res["summary"], res["bootstrap"]
    return _clean({
        "rules": res["rules"], "spec": res["spec"],
        "data": {"from": res["start"], "to": res["end"], "signal_candles": res["bars"], "in_sample_until": res["in_sample_end"]},
        "headline": {k: round(v, 3) if isinstance(v, float) else v for k, v in s.items()},
        "confidence_95": [round(b["ci_low"], 3), round(b["ci_high"], 3)], "p_value": round(b["p_value"], 3),
        "random_entries": {"percentile_of_strategy": round(res["random_percentile"], 1),
                           "random_mean_r": round(float(np.mean(res["random_means"])), 3),
                           "random_95th_pct_r": round(res["random_p95"], 3)},
        "in_vs_out_of_sample": {k: {"trades": v.get("trades", 0), "avg_r": round(v.get("expectancy_r", 0.0), 3)}
                                for k, v in res["split_stats"].items()},
        "parameter_variations": gfacts,
        "net_r_by_year": {str(k): float(v) for k, v in yearly.items()},
        "by_side": by("side"), "by_session": by("killzone"), "by_exit": by("exit_reason"),
        "median_hold_minutes": round(float(hold_min.median()), 1),
        "prop_challenge_pass_rate": round(res["monte_carlo"]["prop_pass_prob"], 3),
    })


def run(spec_json: str, progress=None) -> str:
    spec = json.loads(spec_json)
    sym = instruments.get(spec.get("market", "EURUSD")).symbol
    if sym not in _STATE:
        raise RuntimeError(f"{sym} market data not loaded")
    bars, m1 = prepare(_STATE[sym], validate(spec)["timeframe"], _CACHE)
    try:
        res = run_study(bars, spec, out_dir="/tmp/reports", cfg=WEB_CFG,
                        m1=m1, progress=progress, compact_grid=True)
    except TooFewTrades as e:
        return json.dumps({"error": "too_few_trades", "trades": e.n, "funnel": e.funnel})
    kind, text = verdict(res)
    with open(res["report_path"], encoding="utf-8") as f:
        report = f.read()
    out = {"verdict": kind, "verdict_text": text, "summary": res["summary"], "bootstrap": res["bootstrap"],
           "random_percentile": res["random_percentile"], "random_mean": float(np.mean(res["random_means"])),
           "oos": res["split_stats"]["out_of_sample"], "prop_pass": res["monte_carlo"]["prop_pass_prob"],
           "name": res["label"], "market": sym, "facts": review_facts(res), "report_html": report, "report_name": os.path.basename(res["report_path"])}
    return json.dumps(_clean(out))
