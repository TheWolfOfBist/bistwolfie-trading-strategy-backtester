"""Runs the full research pipeline for one strategy spec and writes the report."""
from __future__ import annotations

import json
import os
import re
import time

import numpy as np
import pandas as pd

from .config import StudyConfig
from .engine import funnel_text, run_spec, session_labels, to_params


class TooFewTrades(ValueError):
    def __init__(self, n, funnel):
        super().__init__(f"Only {n} trades in the whole period, too few to judge. Where setups were lost:\n{funnel}")
        self.n, self.funnel = n, funnel
from .report import build_report, results_json
from .spec import describe, validate
from .stats import bootstrap_ci, prop_monte_carlo, random_baseline, summary, walk_forward_grid


SCALP_YEARS = 3   # 1-minute signal charts use the most recent years only (keeps the browser run to a few minutes)


def prepare(m1: pd.DataFrame, timeframe: str, cache: dict | None = None):
    """(signal bars, 1-minute bars) for a strategy's signal timeframe."""
    key = ("prep", id(m1), timeframe)
    if cache is not None and key in cache:
        return cache[key]
    if timeframe == "1min":
        start = m1.index[-1] - pd.DateOffset(years=SCALP_YEARS)
        m = m1[m1.index >= start]
        out = (m, m)
    else:
        # 4h candles start at 17:00 New York like the trading day (17, 21, 1, 5, 9, 13)
        bars = m1.resample(timeframe, label="left", closed="left", offset="1h" if timeframe == "4h" else None).agg(
            {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
        out = (bars, m1)
    if cache is not None:
        cache[key] = out
    return out


def split_date(index, default: str) -> str:
    """In-sample end: the fixed date when the data covers it with room to spare, else 60% of the data."""
    if index[0] < pd.Timestamp(default, tz=index.tz) - pd.DateOffset(years=3):
        return default
    cut = index[0] + (index[-1] - index[0]) * 0.6
    return f"{cut:%Y-%m-%d}"


def default_grid(spec, compact=False) -> dict:
    """Robustness grid: nearby variations of the strategy's own key numbers.

    compact=True keeps it small (used in the browser, where Python runs slower)."""
    if "robustness_grid" in spec:
        return spec["robustness_grid"]
    g = {}
    if spec["entry"]["type"] == "ict_sequence":
        if not compact:
            g["entry.swing_n"] = [2, 3, 5]
        g["entry.zone.entry"] = ["ce", "edge"]
    else:
        st = spec["stop"]
        if st["type"] == "atr":
            g["stop.mult"] = sorted({max(round(st["mult"] * f * 4) / 4, 0.25) for f in (2 / 3, 1.0, 1.5)})
        elif st["type"] == "pips":
            g["stop.value"] = sorted({max(round(st["value"] * f), 1) for f in (2 / 3, 1.0, 1.5)})
    tg = spec["target"]
    if tg["type"] == "rr":
        g["target.value"] = [1.5, 2.0, 3.0]
    return g


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:60] or "strategy"


def run_study(bars: pd.DataFrame, spec: dict, out_dir="reports", cfg: StudyConfig = StudyConfig(),
              m1: pd.DataFrame | None = None, label_suffix="", progress=None, write_files=True, compact_grid=False):
    spec = validate(spec)
    os.makedirs(out_dir, exist_ok=True)
    t0 = time.time()

    def log(m):
        msg = f"[{time.time() - t0:6.1f}s] {m}"
        print(msg)
        if progress:
            progress(m)

    run_fn = lambda sp: run_spec(bars, sp, m1)
    log(f"execution on {'1-minute' if m1 is not None else cfg.timeframe} data; {len(bars):,} bars "
        f"from {bars.index[0]:%Y-%m-%d} to {bars.index[-1]:%Y-%m-%d}")
    log(f"scanning {len(bars):,} {spec['timeframe']} candles of {spec['market']} for setups")
    stats = {}
    trades = run_spec(bars, spec, m1, stats)
    if trades.empty or len(trades) < 10:
        raise TooFewTrades(len(trades), funnel_text(stats))
    r = trades["r"].to_numpy()
    s = summary(r)
    log(f"main test: {s['trades']} trades, expectancy {s['expectancy_r']:+.3f}R, win rate {s['win_rate']:.1%}")
    if progress:   # equity curve for the live view, at most ~300 points
        eq = np.cumsum(r)
        step = max(len(eq) // 300, 1)
        progress("EQUITY " + json.dumps([round(float(x), 2) for x in eq[::step]] + [round(float(eq[-1]), 2)]))
    log(f"bootstrap: resampling the {len(r)} trades {cfg.n_bootstrap:,} times")

    b = bootstrap_ci(r, n=cfg.n_bootstrap, seed=cfg.seed)
    log(f"bootstrap 95% CI [{b['ci_low']:+.3f}, {b['ci_high']:+.3f}], p = {b['p_value']:.3f}")

    p = to_params(spec)
    log(f"random entries: {cfg.n_random_sims} simulations with the same risk, sessions and costs")
    rand = random_baseline(bars, trades, session_labels(bars.index, spec), p,
                           n_sims=cfg.n_random_sims, seed=cfg.seed, m1=m1, mgmt=spec["management"])
    log(f"random baseline: mean {rand.mean():+.3f}R, 95th pct {np.quantile(rand, .95):+.3f}R")

    in_sample_end = split_date(bars.index, cfg.in_sample_end)
    grid_spec = default_grid(spec, compact=compact_grid)
    n_var = int(np.prod([len(v) for v in grid_spec.values()])) if grid_spec else 0
    log(f"walk-forward: {n_var} nearby variations, chosen on data up to {in_sample_end} only")
    grid, best = walk_forward_grid(bars, spec, grid_spec, in_sample_end, run_fn)
    if best:
        log(f"walk-forward best IS {best['is_expectancy']:+.3f}R -> OOS {best['oos_expectancy']:+.3f}R")

    years = max((bars.index[-1] - bars.index[0]).days / 365.25, 1e-9)
    per_year = max(int(round(len(r) / years)), 10)
    log(f"prop challenge: {cfg.n_monte_carlo:,} simulated years at {cfg.risk_per_trade_pct}% risk per trade")
    mc = prop_monte_carlo(r, cfg.risk_per_trade_pct, cfg.prop_target_pct, cfg.prop_max_loss_pct,
                          n=cfg.n_monte_carlo, horizon=per_year, seed=cfg.seed)
    log(f"prop challenge pass probability {mc['prop_pass_prob']:.1%}")

    split_ts = pd.Timestamp(in_sample_end, tz=bars.index.tz) + pd.Timedelta(days=1)
    split_stats = {k: summary(trades.loc[m, "r"].to_numpy()) for k, m in
                   (("in_sample", trades["fill_time"] < split_ts), ("out_of_sample", trades["fill_time"] >= split_ts))}

    res = dict(label=spec["name"] + label_suffix, spec=spec, rules=describe(spec),
               start=f"{bars.index[0]:%Y-%m-%d}", end=f"{bars.index[-1]:%Y-%m-%d}",
               bars=len(bars), timeframe=spec["timeframe"], trades=trades, summary=s, split_stats=split_stats,
               bootstrap=b, random_means=rand, random_p95=float(np.quantile(rand, .95)),
               random_percentile=float((rand < s["expectancy_r"]).mean() * 100),
               grid=grid, grid_keys=list(grid_spec), best_params=best, in_sample_end=in_sample_end,
               monte_carlo=mc, prop=dict(risk=cfg.risk_per_trade_pct, target=cfg.prop_target_pct,
                                         max_loss=cfg.prop_max_loss_pct, horizon=per_year))
    if write_files:
        slug = slugify(res["label"])
        res["report_path"] = os.path.join(out_dir, f"{slug}_report.html")
        build_report(res, bars, res["report_path"])
        results_json(res, os.path.join(out_dir, f"{slug}_results.json"))
        trades.to_csv(os.path.join(out_dir, f"{slug}_trades.csv"), index=False)
        log(f"report written to {res['report_path']}")
    return res


def load_spec(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)
