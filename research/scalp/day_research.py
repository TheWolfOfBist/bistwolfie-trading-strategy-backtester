"""Pre-registered day-trading candidates (PREREGISTRATION_DAY.md).

usage: python day_research.py D1 NAS100 | python day_research.py D2 EURUSD
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np
import pandas as pd

DATA_DIR = os.environ.get("DATA_DIR", "/home/claude/smc-edge-lab/data")
OUT_DIR = os.environ.get("OUT_DIR", os.path.dirname(os.path.abspath(__file__)))
SPLIT = pd.Timestamp("2021-01-01")
COST = {"NAS100": 1.5, "SPXUSD": 0.5, "EURUSD": 1.0, "GBPUSD": 1.3, "USDJPY": 1.0, "AUDUSD": 1.0}
PIP = {"NAS100": 1.0, "SPXUSD": 1.0, "EURUSD": 1e-4, "GBPUSD": 1e-4, "USDJPY": 1e-2, "AUDUSD": 1e-4}
PUBLISHED = {"D1": pd.Timestamp("2024-06-01"), "D2": pd.Timestamp("2020-01-01")}
RNG = np.random.default_rng(11)


def load(sym):
    m = pd.read_parquet(os.path.join(DATA_DIR, f"{sym.lower()}_1m.parquet"))
    m.index = m.index.tz_localize(None)   # New York wall clock
    return m


def price_at(close: pd.Series, dates, hhmm: str, tol="10min"):
    """Last close at or before dates + hh:mm (within `tol`), per date. NaN if missing."""
    t = pd.to_datetime([f"{d:%Y-%m-%d} {hhmm}" for d in dates])
    pos = close.index.searchsorted(t, side="left") - 1          # bar that closes at hh:mm starts 1 min earlier
    out = np.full(len(t), np.nan)
    ok = pos >= 0
    idx = close.index[pos[ok]]
    good = (t[ok] - idx) <= pd.Timedelta(tol)
    out[np.flatnonzero(ok)[good]] = close.to_numpy()[pos[ok]][good]
    return out


# ------------------------------------------------------------------ D1
def d1(m: pd.DataFrame):
    """Returns daily frame: date, list of trades (entry px, exit px, side), net return."""
    c = m["close"]
    sess = m[(m.index.hour * 60 + m.index.minute >= 570) & (m.index.hour * 60 + m.index.minute < 960)]
    days = sorted(set(sess.index.normalize()))
    days = [d for d in days if d.weekday() < 5]
    grid = pd.date_range("09:30", "15:59", freq="1min").strftime("%H:%M")
    # matrix of closes per minute (forward-filled within the session)
    piv = sess["close"].copy()
    piv = pd.DataFrame({"d": piv.index.normalize(), "t": piv.index.strftime("%H:%M"), "c": piv.to_numpy()})
    mat = piv.pivot_table(index="d", columns="t", values="c", aggfunc="last").reindex(index=days, columns=grid)
    opens = sess.groupby(sess.index.normalize())["open"].first().reindex(days)
    # keep sessions with a real 09:30 open and at least 95% of minutes
    have = mat.notna().mean(axis=1) >= 0.95
    first_ok = sess.groupby(sess.index.normalize()).apply(lambda x: x.index[0].strftime("%H:%M") == "09:30").reindex(days)
    keep = have & first_ok.fillna(False)
    mat, opens = mat[keep].ffill(axis=1), opens[keep]
    days = list(mat.index)
    M = mat.to_numpy()
    O = opens.to_numpy()
    prev_close = np.r_[np.nan, M[:-1, -1]]
    move = np.abs(M / O[:, None] - 1)
    sigma = np.full_like(M, np.nan)
    for i in range(14, len(M)):
        sigma[i] = move[i - 14:i].mean(axis=0)
    B = np.maximum(O, prev_close)
    b = np.minimum(O, prev_close)
    UB, LB = B[:, None] * (1 + sigma), b[:, None] * (1 - sigma)
    checks = [grid.get_loc(f"{h:02d}:{mm:02d}") - 1 for h in range(10, 16) for mm in (0, 30)]   # price at HH:MM = close of HH:MM-1
    rows = []
    for i in range(14, len(M)):
        if not np.isfinite(prev_close[i]):
            continue
        pos, entry, trades = 0, None, []
        for k in checks:
            p = M[i, k]
            if pos == 0:
                if p > UB[i, k]:
                    pos, entry = 1, (k, p)
                elif p < LB[i, k]:
                    pos, entry = -1, (k, p)
            elif pos == 1 and p < LB[i, k]:
                trades.append((entry[0], k, 1, entry[1], p)); pos, entry = -1, (k, p)
            elif pos == -1 and p > UB[i, k]:
                trades.append((entry[0], k, -1, entry[1], p)); pos, entry = 1, (k, p)
        if pos != 0:
            trades.append((entry[0], len(grid) - 1, pos, entry[1], M[i, -1]))
        rows.append({"date": days[i], "trades": trades, "day_close": M[i]})
    return rows


def d1_net(rows, cost_pts, randomize=False):
    out = []
    for r in rows:
        tot = 0.0
        for (k0, k1, side, p0, p1) in r["trades"]:
            s = RNG.choice([-1, 1]) if randomize else side
            tot += (s * (p1 - p0) - cost_pts) / p0      # return on notional, net of costs
        out.append(tot)
    return np.array(out)


# ------------------------------------------------------------------ D2
def d2(m: pd.DataFrame, sym, leg):
    c = m["close"]
    days = sorted(set(m.index.normalize()))
    days = [d for d in days if d.weekday() < 5]
    a, z = ("02:00", "08:15") if leg == "a" else ("11:00", "16:59")
    pa, pz = price_at(c, days, a), price_at(c, days, z)
    usd_long = 1 if sym.startswith("USD") else -1           # long USD = long USDJPY, short EURUSD...
    side = usd_long if leg == "a" else -usd_long
    ok = np.isfinite(pa) & np.isfinite(pz)
    return [{"date": d, "trades": [(0, 1, side, p0, p1)]} for d, p0, p1, o in zip(days, pa, pz, ok) if o]


# ------------------------------------------------------------------ judgement
def boot(x, n=10000):
    mus = np.array([RNG.choice(x, len(x)).mean() for _ in range(n // 4)])
    return float(np.percentile(mus, 2.5)), float(np.percentile(mus, 97.5)), float((mus <= 0).mean())


def judge(name, sym, rows, cost_pts, published):
    net = d1_net(rows, cost_pts)
    gross = d1_net(rows, 0.0)
    dates = pd.to_datetime([r["date"] for r in rows])
    base = np.array([d1_net(rows, cost_pts, randomize=True).mean() for _ in range(200)])
    lo, hi, p = boot(net)
    n_tr = sum(len(r["trades"]) for r in rows)
    ann = net.mean() * 252
    sharpe = net.mean() / net.std() * np.sqrt(252) if net.std() > 0 else 0.0
    eq = np.cumsum(net)
    dd = float((eq - np.maximum.accumulate(eq)).min())
    yr = pd.Series(net, index=dates).groupby(dates.year).sum()
    oos, post = net[dates >= SPLIT], net[dates >= published]
    passed = lo > 0 and (base < net.mean()).mean() >= 0.95 and oos.mean() > 0
    bp = lambda x: round(float(x) * 1e4, 2)       # basis points per day
    return {"name": name, "market": sym, "days": int(len(net)), "trades": int(n_tr),
            "gross_bp_per_day": bp(gross.mean()), "net_bp_per_day": bp(net.mean()),
            "ci95_bp": [bp(lo), bp(hi)], "p": round(p, 4),
            "annual_net_pct": round(ann * 100, 2), "sharpe": round(float(sharpe), 2), "max_dd_pct": round(dd * 100, 1),
            "random_mean_bp": bp(base.mean()), "random_p95_bp": bp(np.percentile(base, 95)),
            "percentile_vs_random": round(float((base < net.mean()).mean() * 100), 1),
            "is_bp": bp(net[dates < SPLIT].mean()), "oos_bp": bp(oos.mean()),
            "post_publication_bp": bp(post.mean()) if len(post) else None, "post_publication_days": int(len(post)),
            "profitable_years": f"{int((yr > 0).sum())}/{len(yr)}",
            "verdict": "PASS" if passed else "fail"}


if __name__ == "__main__":
    which, sym = sys.argv[1], sys.argv[2]
    m = load(sym)
    cost = COST[sym] * PIP[sym]
    res = []
    if which == "D1":
        res.append(judge("D1 noise-area momentum", sym, d1(m), cost, PUBLISHED["D1"]))
    else:
        for leg, label in (("a", "D2a long USD 02:00-08:15 (to ECB fix)"), ("b", "D2b short USD 11:00-17:00 (after London fix)")):
            res.append(judge(label, sym, d2(m, sym, leg), cost, PUBLISHED["D2"]))
    for r in res:
        print(json.dumps(r), flush=True)
    json.dump(res, open(os.path.join(OUT_DIR, f"day_results_{which}_{sym}.json"), "w"), indent=1)
