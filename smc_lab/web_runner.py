"""Glue between the browser (Pyodide web worker) and the engine. All inputs and outputs are JSON strings."""
from __future__ import annotations

import json
import os

import numpy as np

from .config import StudyConfig
from .data import resample
from .report import verdict
from .spec import SpecError, describe, validate
from .study import run_study
from .webdata import decode

WEB_CFG = StudyConfig(n_random_sims=200, n_bootstrap=5000, n_monte_carlo=3000)
_STATE = {}


def load_data(buf) -> str:
    raw = buf.to_bytes() if hasattr(buf, "to_bytes") else bytes(buf)   # JS Uint8Array or bytes
    m1 = decode(raw)
    _STATE["m1"], _STATE["bars"] = m1, resample(m1, "5min")
    return json.dumps({"bars": len(m1), "start": f"{m1.index[0]:%Y-%m-%d}", "end": f"{m1.index[-1]:%Y-%m-%d}"})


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
    if "bars" not in _STATE:
        raise RuntimeError("market data not loaded")
    res = run_study(_STATE["bars"], json.loads(spec_json), out_dir="/tmp/reports", cfg=WEB_CFG,
                    m1=_STATE["m1"], progress=progress, compact_grid=True)
    kind, text = verdict(res)
    with open(res["report_path"], encoding="utf-8") as f:
        report = f.read()
    out = {"verdict": kind, "verdict_text": text, "summary": res["summary"], "bootstrap": res["bootstrap"],
           "random_percentile": res["random_percentile"], "random_mean": float(np.mean(res["random_means"])),
           "oos": res["split_stats"]["out_of_sample"], "prop_pass": res["monte_carlo"]["prop_pass_prob"],
           "name": res["label"], "report_html": report, "report_name": os.path.basename(res["report_path"])}
    return json.dumps(_clean(out))
