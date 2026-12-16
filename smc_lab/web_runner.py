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
from .study import run_study
from .webdata import decode

WEB_CFG = StudyConfig(n_random_sims=200, n_bootstrap=5000, n_monte_carlo=3000)
_STATE = {}


def load_data(buf, market: str = "EURUSD") -> str:
    """Decode one market's 1-minute file (real prices) and keep it in engine units."""
    inst = instruments.get(market)
    raw = buf.to_bytes() if hasattr(buf, "to_bytes") else bytes(buf)   # JS Uint8Array or bytes
    m1 = instruments.to_engine(decode(raw), inst)
    _STATE[inst.symbol] = (resample(m1, "5min"), m1)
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


def run(spec_json: str, progress=None) -> str:
    spec = json.loads(spec_json)
    sym = instruments.get(spec.get("market", "EURUSD")).symbol
    if sym not in _STATE:
        raise RuntimeError(f"{sym} market data not loaded")
    bars, m1 = _STATE[sym]
    res = run_study(bars, spec, out_dir="/tmp/reports", cfg=WEB_CFG,
                    m1=m1, progress=progress, compact_grid=True)
    kind, text = verdict(res)
    with open(res["report_path"], encoding="utf-8") as f:
        report = f.read()
    out = {"verdict": kind, "verdict_text": text, "summary": res["summary"], "bootstrap": res["bootstrap"],
           "random_percentile": res["random_percentile"], "random_mean": float(np.mean(res["random_means"])),
           "oos": res["split_stats"]["out_of_sample"], "prop_pass": res["monte_carlo"]["prop_pass_prob"],
           "name": res["label"], "market": sym, "report_html": report, "report_name": os.path.basename(res["report_path"])}
    return json.dumps(_clean(out))
