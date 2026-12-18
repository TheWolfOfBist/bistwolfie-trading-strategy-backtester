"""Pre-registered scalp shortlist (see PREREGISTRATION.md), tested on 1-minute data.

usage: python research.py EURUSD|XAUUSD
"""
from __future__ import annotations

import json
import sys

import numpy as np
import pandas as pd

MARKETS = {"EURUSD": {"pip": 0.0001, "cost": 1.0, "rng": (10, 60), "buf": 1.0},
           "XAUUSD": {"pip": 0.1, "cost": 3.0, "rng": (30, 300), "buf": 1.0},
           # round 2 (confirmation only: S1a and S4)
           "GBPUSD": {"pip": 0.0001, "cost": 1.3, "rng": (10, 60), "buf": 1.0},
           "USDJPY": {"pip": 0.01, "cost": 1.0, "rng": (10, 60), "buf": 1.0},
           "AUDUSD": {"pip": 0.0001, "cost": 1.0, "rng": (10, 60), "buf": 1.0}}
ROUND2 = {"GBPUSD", "USDJPY", "AUDUSD"}
import os
DATA_DIR = os.environ.get("DATA_DIR", "/home/claude/smc-edge-lab/data")
OUT_DIR = os.environ.get("OUT_DIR", "/home/claude/scalp-lab")
SPLIT = pd.Timestamp("2021-01-01", tz="America/New_York")
RNG = np.random.default_rng(7)


# ------------------------------------------------------------------ data
def load(sym):
    m = pd.read_parquet(os.path.join(DATA_DIR, f"{sym.lower()}_1m.parquet"))
    idx = m.index
    wall = idx.tz_localize(None)
    d = {
        "idx": idx, "O": m["open"].to_numpy(float), "H": m["high"].to_numpy(float),
        "L": m["low"].to_numpy(float), "C": m["close"].to_numpy(float),
        "mins": (wall.hour * 60 + wall.minute).to_numpy(),
        # trading day: 17:00 NY rollover
        "day": (wall + pd.Timedelta(hours=7)).normalize().to_numpy(),
    }
    d["nL"], d["nH"], d["nC"] = -d["L"], -d["H"], -d["C"]   # mirrored chart for shorts, computed once
    return d


_FA = {}


def first_at_or_after(d, day_start_pos, day_end_pos, minute_of_day):
    key = (id(d), day_start_pos, minute_of_day)
    if key not in _FA:
        _FA[key] = _first_at_or_after(d, day_start_pos, day_end_pos, minute_of_day)
    return _FA[key]


def _first_at_or_after(d, day_start_pos, day_end_pos, minute_of_day):
    """Position of the first bar in [day_start, day_end) at or after a wall-clock minute (trading-day aware)."""
    mins = d["mins"][day_start_pos:day_end_pos]
    # trading day starts 17:00 -> order minutes so 17:00 is 0
    rel = (mins - 17 * 60) % 1440
    target = (minute_of_day - 17 * 60) % 1440
    j = np.searchsorted(rel, target)
    return day_start_pos + j if j < len(rel) else None


_DB = {}


def day_bounds(d):
    if id(d) in _DB:
        return _DB[id(d)]
    _DB[id(d)] = _day_bounds(d)
    return _DB[id(d)]


def _day_bounds(d):
    days = d["day"]
    starts = np.flatnonzero(np.r_[True, days[1:] != days[:-1]])
    ends = np.r_[starts[1:], len(days)]
    return starts, ends


# ------------------------------------------------------------------ execution
def exit_long(H, L, C, entry, stop, target, start, end):
    """Long from bar `start` (filled during it) until bar `end` inclusive. Stop first; no target on the fill bar."""
    n = end - start + 1
    s_at = t_at = n
    if stop is not None:
        hit = np.flatnonzero(L[start:end + 1] <= stop)
        if len(hit):
            s_at = hit[0]
    if target is not None and n > 1:
        hit = np.flatnonzero(H[start + 1:end + 1] >= target)
        if len(hit):
            t_at = hit[0] + 1
    if s_at < n and s_at <= t_at:
        return start + s_at, stop, "stop"
    if t_at < n:
        return start + t_at, target, "target"
    return end, C[end], "time"


def run_trade(d, side, start, entry, stop, target, end):
    """side +1/-1. Prices in real units. Returns (exit_pos, gross pips signed)."""
    H, L, C = d["H"], d["L"], d["C"]
    if side == 1:
        x, px, why = exit_long(H, L, C, entry, stop, target, start, end)
        g = px - entry
    else:
        x, px, why = exit_long(d["nL"], d["nH"], d["nC"], -entry, None if stop is None else -stop,
                               None if target is None else -target, start, end)
        g = entry + px   # px is negative price
    return x, g, why


# ------------------------------------------------------------------ strategies
def s1(d, p, variant):
    starts, ends = day_bounds(d)
    out = []
    for a, b in zip(starts, ends):
        if variant == "a":
            i0, i1, i2 = (first_at_or_after(d, a, b, m) for m in (3 * 60, 8 * 60, 11 * 60))
            ref = d["C"][i0 - 1] if i0 else None
        else:
            i0, i1, i2 = a, first_at_or_after(d, a, b, 10 * 60 + 30), first_at_or_after(d, a, b, 11 * 60)
            ref = d["O"][a]
        if None in (i0, i1, i2) or i2 <= i1 or i1 <= i0 or ref is None:
            continue
        sig = d["C"][i1 - 1] - ref
        if sig == 0:
            continue
        side = 1 if sig > 0 else -1
        entry = d["O"][i1]
        x, g, why = run_trade(d, side, i1, entry, None, None, i2 - 1)
        out.append({"t": d["idx"][i1], "side": side, "pips": g / p["pip"], "risk": None, "why": why,
                    "window": (i1, i2 - 1)})
    return out


def asian_range(d, a, b, p):
    i_end = first_at_or_after(d, a, b, 2 * 60)
    if i_end is None or i_end - a < 300:
        return None
    hi, lo = d["H"][a:i_end].max(), d["L"][a:i_end].min()
    width = (hi - lo) / p["pip"]
    if not p["rng"][0] <= width <= p["rng"][1]:
        return None
    return hi, lo, i_end


def s2(d, p):
    starts, ends = day_bounds(d)
    out = []
    for a, b in zip(starts, ends):
        r = asian_range(d, a, b, p)
        if r is None:
            continue
        hi, lo, i0 = r
        i1, i_flat = first_at_or_after(d, a, b, 5 * 60), first_at_or_after(d, a, b, 11 * 60)
        if i1 is None or i_flat is None:
            continue
        for v in range(i0, i1):
            up, dn = d["H"][v] >= hi, d["L"][v] <= lo
            if up and dn:
                break   # both sides in one minute: ambiguous, skip the day
            if up or dn:
                side = 1 if up else -1
                lvl = hi if up else lo
                entry = max(lvl, d["O"][v]) if up else min(lvl, d["O"][v])
                stop = lo if up else hi
                target = entry + side * abs(entry - stop)
                x, g, why = run_trade(d, side, v, entry, stop, target, i_flat - 1)
                out.append({"t": d["idx"][v], "side": side, "pips": g / p["pip"],
                            "risk": abs(entry - stop) / p["pip"], "tgt": abs(target - entry) / p["pip"],
                            "why": why, "window": (i0, i1, i_flat - 1)})
                break
    return out


def s3(d, p):
    starts, ends = day_bounds(d)
    out = []
    buf = p["buf"] * p["pip"]
    for a, b in zip(starts, ends):
        r = asian_range(d, a, b, p)
        if r is None:
            continue
        hi, lo, i0 = r
        mid = (hi + lo) / 2
        i1, i_flat = first_at_or_after(d, a, b, 5 * 60), first_at_or_after(d, a, b, 11 * 60)
        if i1 is None or i_flat is None:
            continue
        broke, ext = 0, None
        for v in range(i0, i1):
            if broke == 0:
                if d["H"][v] > hi:
                    broke, ext = 1, d["H"][v]
                elif d["L"][v] < lo:
                    broke, ext = -1, d["L"][v]
            if broke == 1:
                ext = max(ext, d["H"][v])
                if d["C"][v] < hi and v + 1 < i_flat:
                    side, entry, stop = -1, d["O"][v + 1], ext + buf
                    break
            elif broke == -1:
                ext = min(ext, d["L"][v])
                if d["C"][v] > lo and v + 1 < i_flat:
                    side, entry, stop = 1, d["O"][v + 1], ext - buf
                    break
        else:
            continue
        if broke == 0 or (side == -1 and entry <= mid) or (side == 1 and entry >= mid):
            continue
        x, g, why = run_trade(d, side, v + 1, entry, stop, mid, i_flat - 1)
        out.append({"t": d["idx"][v + 1], "side": side, "pips": g / p["pip"],
                    "risk": abs(entry - stop) / p["pip"], "tgt": abs(mid - entry) / p["pip"],
                    "why": why, "window": (i0, i1, i_flat - 1)})
    return out


def s4(d, p):
    idx = d["idx"]
    m = pd.DataFrame({"o": d["O"], "h": d["H"], "l": d["L"], "c": d["C"]}, index=idx)
    b5 = m.resample("5min", label="left", closed="left").agg({"o": "first", "h": "max", "l": "min", "c": "last"}).dropna()
    c = b5["c"]
    mid = c.rolling(20).mean()
    sd = c.rolling(20).std(ddof=0)
    delta = c.diff()
    up = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    dn = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    rsi = 100 - 100 / (1 + up / dn)
    wall = b5.index.tz_localize(None)
    hm = wall.hour * 60 + wall.minute
    in_win = (hm >= 19 * 60) & (hm <= 23 * 60 + 55)
    long_sig = in_win & (c < mid - 2 * sd) & (rsi < 30)
    short_sig = in_win & (c > mid + 2 * sd) & (rsi > 70)
    # bar close time -> first 1-minute bar at/after it
    close_t = b5.index + pd.Timedelta("5min")
    pos = np.searchsorted(idx.asi8, close_t.as_unit(idx.unit).asi8)
    out, busy = [], -1
    for k in np.flatnonzero(long_sig.to_numpy() | short_sig.to_numpy()):
        v = pos[k]
        if v >= len(idx) or v <= busy or (idx[v] - close_t[k]) > pd.Timedelta("2min"):
            continue
        side = 1 if long_sig.iloc[k] else -1
        entry, tgt = d["O"][v], mid.iloc[k]
        dist = (tgt - entry) * side
        if dist <= 0:
            continue
        stop = entry - side * 1.5 * dist
        end = min(v + 60, len(idx) - 1)
        x, g, why = run_trade(d, side, v, entry, stop, tgt, end)
        busy = x
        out.append({"t": idx[v], "side": side, "pips": g / p["pip"], "risk": 1.5 * dist / p["pip"],
                    "tgt": dist / p["pip"], "why": why, "window": None})
    return out


# ------------------------------------------------------------------ judgement
def boot(x, n=10000):
    if len(x) < 2:
        return np.nan, np.nan, np.nan
    mus = RNG.choice(x, (n, len(x)), replace=True).mean(1) if len(x) < 4000 else \
        np.array([RNG.choice(x, len(x)).mean() for _ in range(n // 5)])
    return np.percentile(mus, 2.5), np.percentile(mus, 97.5), float((mus <= 0).mean())


def baseline(d, p, trades, kind, cost, n_sims=200):
    """Mean net pips of random-timing / random-direction trades with the strategy's own distances."""
    if kind == "s1":
        means = []
        for _ in range(n_sims):
            g = []
            for t in trades:
                i1, i2 = t["window"]
                side = RNG.choice([-1, 1])
                g.append(side * (d["C"][i2] - d["O"][i1]) / p["pip"])
            means.append(np.mean(g) - cost)
        return np.array(means)
    # random time inside a session window, random side, same risk/target in pips
    starts, ends = day_bounds(d)
    win = {"s2": (2 * 60, 5 * 60, 11 * 60), "s3": (2 * 60, 5 * 60, 11 * 60), "s4": (19 * 60, 23 * 60 + 55, None)}[kind]
    days = np.arange(len(starts))
    risks = np.array([t["risk"] for t in trades]) * p["pip"]
    tgts = np.array([t["tgt"] for t in trades]) * p["pip"]
    means = []
    for _ in range(n_sims):
        g = []
        for j in range(len(trades)):
            for _try in range(20):
                k = RNG.choice(days)
                a, b = starts[k], ends[k]
                i0, i1 = first_at_or_after(d, a, b, win[0]), first_at_or_after(d, a, b, win[1])
                if i0 is None or i1 is None or i1 <= i0:
                    continue
                v = int(RNG.integers(i0, i1))
                end = (first_at_or_after(d, a, b, win[2]) or b) - 1 if win[2] else min(v + 60, b - 1)
                if end <= v:
                    continue
                side = RNG.choice([-1, 1])
                e = d["O"][v]
                _, gg, _ = run_trade(d, side, v, e, e - side * risks[j], e + side * tgts[j], end)
                g.append(gg / p["pip"])
                break
        means.append(np.mean(g) - cost)
    return np.array(means)


def judge(name, d, p, trades, kind):
    cost = p["cost"]
    if len(trades) < 30:
        return {"name": name, "trades": len(trades), "verdict": "too few trades"}
    t = pd.DataFrame(trades)
    t["net"] = t["pips"] - cost
    if t["risk"].notna().all():
        t["R"] = t["net"] / t["risk"]
    lo, hi, pval = boot(t["net"].to_numpy())
    base = baseline(d, p, trades, kind, cost)
    pct = float((base < t["net"].mean()).mean() * 100)
    ins, oos = t[t["t"] < SPLIT], t[t["t"] >= SPLIT]
    yearly = t.groupby(t["t"].dt.year)["net"].sum()
    passed = lo > 0 and pct >= 95 and oos["net"].mean() > 0
    res = {
        "name": name, "trades": int(len(t)), "win_rate": round(float((t["net"] > 0).mean()), 3),
        "gross_pips": round(float(t["pips"].mean()), 3), "net_pips": round(float(t["net"].mean()), 3),
        "ci95": [round(lo, 3), round(hi, 3)], "p": round(pval, 4),
        "avg_R": round(float(t["R"].mean()), 3) if "R" in t else None,
        "random_mean": round(float(base.mean()), 3), "random_p95": round(float(np.percentile(base, 95)), 3),
        "percentile_vs_random": round(pct, 1),
        "in_sample_net": round(float(ins["net"].mean()), 3), "out_of_sample_net": round(float(oos["net"].mean()), 3),
        "oos_trades": int(len(oos)), "profitable_years": f"{int((yearly > 0).sum())}/{len(yearly)}",
        "exits": t["why"].value_counts().to_dict(),
        "breakeven_cost": round(float(t["pips"].mean()), 3),
        "verdict": "PASS" if passed else "fail",
    }
    return res


if __name__ == "__main__":
    sym = sys.argv[1] if len(sys.argv) > 1 else "EURUSD"
    p = MARKETS[sym]
    d = load(sym)
    results = []
    todo = ("S1a momentum London->NY", "S4 Asian mean reversion") if sym in ROUND2 else None
    for name, kind, fn in (("S1a momentum London->NY", "s1", lambda: s1(d, p, "a")),
                           ("S1b momentum day->pre-fix", "s1", lambda: s1(d, p, "b")),
                           ("S2 London breakout", "s2", lambda: s2(d, p)),
                           ("S3 London false-break fade", "s3", lambda: s3(d, p)),
                           ("S4 Asian mean reversion", "s4", lambda: s4(d, p))):
        if todo and name not in todo:
            continue
        tr = fn()
        r = judge(name, d, p, tr, kind)
        r["market"] = sym
        results.append(r)
        print(json.dumps(r, default=str), flush=True)
    json.dump(results, open(os.path.join(OUT_DIR, f"results_{sym}.json"), "w"), indent=1, default=str)
