"""Statistics that separate a real edge from luck.

  * summary()            : standard performance metrics in R-multiples
  * bootstrap_ci()       : confidence interval + p-value for expectancy
  * random_baseline()    : same trades, random timing -> does the SETUP add value?
  * walk_forward_grid()  : choose params in-sample, judge them out-of-sample
  * prop_monte_carlo()   : drawdown distribution & prop-firm pass probability
"""
from __future__ import annotations

import copy
import itertools

import numpy as np
import pandas as pd

from .config import PIP, Params
from .strategy import ExecFeed, exit_trade


def summary(r: np.ndarray) -> dict:
    r = np.asarray(r, float)
    if len(r) == 0:
        return {"trades": 0}
    eq = np.cumsum(r)
    dd = eq - np.maximum.accumulate(np.concatenate([[0], eq]))[1:]
    wins, losses = r[r > 0], r[r <= 0]
    return {
        "trades": int(len(r)),
        "win_rate": float((r > 0).mean()),
        "expectancy_r": float(r.mean()),
        "total_r": float(r.sum()),
        "profit_factor": float(wins.sum() / -losses.sum()) if losses.sum() < 0 else float("inf"),
        "avg_win_r": float(wins.mean()) if len(wins) else 0.0,
        "avg_loss_r": float(losses.mean()) if len(losses) else 0.0,
        "max_drawdown_r": float(dd.min()),
        "max_losing_streak": int(_max_streak(r <= 0)),
        "sharpe_per_trade": float(r.mean() / r.std(ddof=1)) if len(r) > 1 else 0.0,
    }


def _max_streak(mask):
    best = cur = 0
    for m in mask:
        cur = cur + 1 if m else 0
        best = max(best, cur)
    return best


def bootstrap_ci(r, n=10_000, seed=0, alpha=0.05):
    rng = np.random.default_rng(seed)
    r = np.asarray(r, float)
    means = rng.choice(r, size=(n, len(r)), replace=True).mean(axis=1)
    return {
        "ci_low": float(np.quantile(means, alpha / 2)),
        "ci_high": float(np.quantile(means, 1 - alpha / 2)),
        "p_value": float((means <= 0).mean()),   # one-sided: P(true expectancy <= 0)
        "t_stat": float(r.mean() / (r.std(ddof=1) / np.sqrt(len(r)))),
    }


def random_baseline(bars: pd.DataFrame, trades: pd.DataFrame, labels: np.ndarray, p: Params,
                    n_sims=300, seed=0, m1=None, mgmt=None):
    """Keep everything about the trades (count, side mix, session, stop and
    target distance, costs, execution model) but replace the strategy's timing
    with random timing.

    If the strategy is not clearly better than this distribution, its entry
    logic adds nothing beyond the risk/reward it uses.
    """
    rng = np.random.default_rng(seed)
    feed = ExecFeed(bars, m1)
    zones = trades["killzone"].to_numpy()
    pools = {z: np.flatnonzero(labels == z) for z in set(zones)}
    pools = {z: v[v < len(bars) - 2] for z, v in pools.items()}
    risks = trades["risk_pips"].to_numpy()
    rewards = trades["reward_pips"].to_numpy()
    dirs = trades["direction"].to_numpy()
    out = np.empty(n_sims)
    for s in range(n_sims):
        rs = np.empty(len(trades))
        rdirs = rng.permutation(dirs)
        picks = {z: rng.choice(v, size=(zones == z).sum()) for z, v in pools.items()}
        counters = dict.fromkeys(pools, 0)
        for j in range(len(trades)):
            z = zones[j]
            t = picks[z][counters[z]]
            counters[z] += 1
            H, L, C = feed.views[rdirs[j]]
            start = feed.sig_to_exec[t + 1]          # market order at the close of signal bar t
            entry = C[start - 1]
            _, px, _ = exit_trade(feed, H, L, C, entry, entry - risks[j] * PIP, entry + rewards[j] * PIP,
                                  start, p.max_hold_bars * feed.k, mgmt)
            rs[j] = ((px - entry) / PIP - p.cost_pips) / risks[j]
        out[s] = rs.mean()
    return out


def set_path(spec: dict, path: str, value):
    out = copy.deepcopy(spec)
    node = out
    *head, last = path.split(".")
    for k in head:
        node = node[k]
    node[last] = value
    return out


def walk_forward_grid(bars: pd.DataFrame, spec: dict, grid: dict, split: str, run_fn, min_trades=30):
    """Run every combination in `grid` (dotted spec paths), rank on in-sample only."""
    split_ts = pd.Timestamp(split, tz=bars.index.tz) + pd.Timedelta(days=1)
    rows, keys = [], list(grid)
    for combo in itertools.product(*(grid[k] for k in keys)):
        sp = spec
        for k, v in zip(keys, combo):
            sp = set_path(sp, k, v)
        t = run_fn(sp)
        if t.empty:
            continue
        is_r = t.loc[t["fill_time"] < split_ts, "r"].to_numpy()
        oos_r = t.loc[t["fill_time"] >= split_ts, "r"].to_numpy()
        rows.append({**dict(zip(keys, combo)),
                     "is_trades": len(is_r), "is_expectancy": is_r.mean() if len(is_r) else np.nan,
                     "oos_trades": len(oos_r), "oos_expectancy": oos_r.mean() if len(oos_r) else np.nan})
    df = pd.DataFrame(rows)
    eligible = df[df["is_trades"] >= min_trades] if len(df) else df
    best = eligible.sort_values("is_expectancy", ascending=False).iloc[0].to_dict() if len(eligible) else None
    return df, best


def prop_monte_carlo(r, risk_pct=1.0, target_pct=8.0, max_loss_pct=10.0, n=5000, horizon=None, seed=0):
    """Resample the trade sequence many times and ask:
    how deep can drawdowns get, and how often would a prop challenge be passed?"""
    rng = np.random.default_rng(seed)
    r = np.asarray(r, float)
    horizon = horizon or len(r)
    paths = rng.choice(r, size=(n, horizon), replace=True) * risk_pct
    eq = np.cumsum(paths, axis=1)
    peak = np.maximum.accumulate(np.concatenate([np.zeros((n, 1)), eq], axis=1), axis=1)[:, 1:]
    max_dd = (eq - peak).min(axis=1)
    hit_t = np.where((eq >= target_pct).any(1), (eq >= target_pct).argmax(1), horizon + 1)
    hit_l = np.where((eq <= -max_loss_pct).any(1), (eq <= -max_loss_pct).argmax(1), horizon + 1)
    passed = hit_t < hit_l
    failed = hit_l < hit_t
    return {
        "max_dd_pct_median": float(np.median(max_dd)),
        "max_dd_pct_p95": float(np.quantile(max_dd, 0.05)),
        "final_return_pct_median": float(np.median(eq[:, -1])),
        "prop_pass_prob": float(passed.mean()),
        "prop_fail_prob": float(failed.mean()),
        "median_trades_to_pass": float(np.median(hit_t[passed])) if passed.any() else None,
        "max_dd_samples": max_dd,
        "equity_samples": eq[:100],
    }
