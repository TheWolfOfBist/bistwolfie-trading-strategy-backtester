"""IFVG strategy (PREREGISTRATION_IFVG.md): mechanical test on 15m signals, 1m execution.

usage: python ifvg_research.py EURUSD|GBPUSD|XAUUSD|NAS100
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np
import pandas as pd

DATA_DIR = os.environ.get("DATA_DIR", "/home/claude/smc-edge-lab/data")
OUT_DIR = os.environ.get("OUT_DIR", os.path.dirname(os.path.abspath(__file__)))
SPEC = {"EURUSD": (1e-4, 1.0), "GBPUSD": (1e-4, 1.3), "XAUUSD": (0.1, 3.0), "NAS100": (1.0, 1.5)}
SPLIT = pd.Timestamp("2021-01-01")
RNG = np.random.default_rng(5)


def load(sym):
    m = pd.read_parquet(os.path.join(DATA_DIR, f"{sym.lower()}_1m.parquet"))
    m.index = m.index.tz_localize(None)
    return m


def build(m):
    b = m.resample("15min", label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    b["ema50"] = b["close"].ewm(span=50, adjust=False).mean()
    tday = (b.index + pd.Timedelta(hours=7)).normalize()
    b["tday"] = tday
    dh = b.groupby("tday")["high"].max()
    dl = b.groupby("tday")["low"].min()
    b["pdh"] = b["tday"].map(dh.shift(1))
    b["pdl"] = b["tday"].map(dl.shift(1))
    wk = tday - pd.to_timedelta(tday.weekday, unit="D")
    b["wk"] = wk
    wh = b.groupby("wk")["high"].max()
    wl = b.groupby("wk")["low"].min()
    b["pwh"] = b["wk"].map(wh.shift(1))
    b["pwl"] = b["wk"].map(wl.shift(1))
    return b


def signals(b, version="new"):
    """Yields (entry_bar, side, stop) per trading day (first one only)."""
    O, H, L, C, E = (b[k].to_numpy() for k in ("open", "high", "low", "close", "ema50"))
    hm = (b.index.hour * 60 + b.index.minute).to_numpy()
    tday = b["tday"].to_numpy()
    lv_hi = np.fmin(b["pdh"].to_numpy(), b["pwh"].to_numpy())   # first key level above
    lv_lo = np.fmax(b["pdl"].to_numpy(), b["pwl"].to_numpy())
    out = []
    N = len(b)
    i = 0
    starts = np.flatnonzero(np.r_[True, tday[1:] != tday[:-1]])
    ends = np.r_[starts[1:], N]
    for a, z in zip(starts, ends):
        done = False
        swept = {1: False, -1: False}
        for s in range(a, z):
            if done:
                break
            if not (120 <= hm[s] < 660):
                continue
            for side in (-1, 1):
                if swept[side] or done:
                    continue
                if side == -1:
                    if not (np.isfinite(lv_hi[s]) and H[s] > lv_hi[s]):
                        continue
                else:
                    if not (np.isfinite(lv_lo[s]) and L[s] < lv_lo[s]):
                        continue
                swept[side] = True
                # candidate FVGs against the trade (bullish for a short), formed in the 32 bars up to / after the sweep
                lo_k = max(s - 32, a - 32, 2)
                fvgs = []
                for k in range(lo_k, min(s + 17, N)):
                    if side == -1 and L[k] > H[k - 2]:
                        fvgs.append([k, H[k - 2], False])     # bottom edge; inverted on a close below it
                    if side == 1 and H[k] < L[k - 2]:
                        fvgs.append([k, L[k - 2], False])     # top edge; inverted on a close above it
                # FVGs already inverted before the sweep do not count
                for f in fvgs:
                    if f[0] < s:
                        seg = C[f[0] + 1:s]
                        if len(seg) and ((side == -1 and (seg < f[1]).any()) or (side == 1 and (seg > f[1]).any())):
                            f[2] = True
                count = 0
                need = 2 if version == "new" else 1
                for j in range(s, min(s + 17, z)):
                    if hm[j] >= 720:
                        break
                    made = 0
                    for f in fvgs:
                        if f[2] or f[0] >= j:
                            continue
                        if (side == -1 and C[j] < f[1]) or (side == 1 and C[j] > f[1]):
                            f[2] = True
                            made += 1
                    if made == 0:
                        continue
                    before, count = count, count + made
                    if before < need <= count:
                        ok_ema = (C[j] < E[j]) if side == -1 else (C[j] > E[j])
                        if version == "new" and not ok_ema:
                            break                              # the IFVG that should trigger failed the EMA check
                        body = np.maximum(O[s:j + 1], C[s:j + 1]) if side == -1 else np.minimum(O[s:j + 1], C[s:j + 1])
                        stop = body.max() if side == -1 else body.min()
                        out.append((j, side, stop))
                        done = True
                        break
    return out


def manage(H, L, C, side, start, end, entry, stop, nH, nL, nC):
    """2R target, breakeven at +1R from the next minute, stop first. Returns (exit_price, reason)."""
    if side == -1:
        H, L, C = nL, nH, nC
        entry, stop = -entry, -stop
    R = entry - stop
    tgt, be = entry + 2 * R, entry + R
    seg_l, seg_h = L[start:end + 1], H[start:end + 1]
    n = len(seg_l)
    first = lambda mask, off=0: (np.flatnonzero(mask[off:])[0] + off) if mask[off:].any() else n
    s_hit = first(seg_l <= stop)
    t_hit = first(seg_h >= tgt, 1)
    b_hit = first(seg_h >= be)
    if s_hit <= b_hit and s_hit <= t_hit and s_hit < n:
        px, why = stop, "stop"
    elif b_hit < n:
        s2 = first(seg_l <= entry, b_hit + 1)
        if s2 < n and s2 <= t_hit:
            px, why = entry, "breakeven"
        elif t_hit < n:
            px, why = tgt, "target"
        else:
            px, why = C[end], "time"
    else:
        px, why = C[end], "time"
    g = px - entry
    return g, why


def trades(m, b, sigs, pip, cost):
    idx = m.index
    H, L, C = (m[k].to_numpy() for k in ("high", "low", "close"))
    nH, nL, nC = -H, -L, -C
    O = m["open"].to_numpy()
    rows = []
    for j, side, stop in sigs:
        t_in = b.index[j] + pd.Timedelta("15min")
        v = idx.searchsorted(t_in)
        if v >= len(idx) or idx[v] - t_in > pd.Timedelta("5min"):
            continue
        entry = O[v]
        risk = (stop - entry) * -side
        if risk <= 2 * cost * pip:
            continue
        flat = pd.Timestamp(f"{t_in:%Y-%m-%d} 16:00")
        if flat <= t_in:
            continue
        end = idx.searchsorted(flat) - 1
        if end <= v:
            continue
        g, why = manage(H, L, C, side, v, end, entry, stop, nH, nL, nC)
        rows.append({"t": idx[v], "side": side, "risk_pips": risk / pip, "gross_pips": g / pip,
                     "R": (g / pip - cost) / (risk / pip), "why": why, "v": v, "end": end})
    return pd.DataFrame(rows)


def baseline(m, t, pip, cost, n=200):
    idx = m.index
    H, L, C, O = (m[k].to_numpy() for k in ("high", "low", "close", "open"))
    nH, nL, nC = -H, -L, -C
    days = pd.Index(idx.normalize().unique())
    days = days[days.weekday < 5]
    risks = t["risk_pips"].to_numpy() * pip
    means = []
    for _ in range(n):
        rs = []
        for r in risks:
            for _try in range(10):
                d = days[RNG.integers(len(days))]
                t_in = d + pd.Timedelta(minutes=int(RNG.integers(120, 720)))
                v = idx.searchsorted(t_in)
                end = idx.searchsorted(d + pd.Timedelta("16h")) - 1
                if v >= len(idx) or end <= v or idx[v].normalize() != d:
                    continue
                side = 1 if RNG.random() < 0.5 else -1
                e = O[v]
                g, _ = manage(H, L, C, side, v, end, e, e - side * r, nH, nL, nC)
                rs.append((g / pip - cost) / (r / pip))
                break
        means.append(np.mean(rs))
    return np.array(means)


def judge(sym, t, base):
    r = t["R"].to_numpy()
    mus = np.array([RNG.choice(r, len(r)).mean() for _ in range(5000)])
    yrs = t.groupby(t["t"].dt.year)["R"].sum()
    oos = t[t["t"] >= SPLIT]["R"]
    lo, hi = np.percentile(mus, [2.5, 97.5])
    pct = float((base < r.mean()).mean() * 100) if base is not None else None
    res = {"market": sym, "trades": int(len(t)), "win_rate": round(float((t["why"] == "target").mean()), 3),
           "avg_R": round(float(r.mean()), 3), "ci95_R": [round(float(lo), 3), round(float(hi), 3)],
           "total_R": round(float(r.sum()), 1), "median_risk_pips": round(float(t["risk_pips"].median()), 1),
           "is_R": round(float(t[t["t"] < SPLIT]["R"].mean()), 3), "oos_R": round(float(oos.mean()), 3),
           "oos_trades": int(len(oos)), "profitable_years": f"{int((yrs > 0).sum())}/{len(yrs)}",
           "exits": t["why"].value_counts().to_dict(), "short_share": round(float((t["side"] == -1).mean()), 2)}
    if base is not None:
        res.update(random_mean_R=round(float(base.mean()), 3), random_p95_R=round(float(np.percentile(base, 95)), 3),
                   percentile_vs_random=round(pct, 1),
                   verdict="PASS" if (lo > 0 and pct >= 95 and oos.mean() > 0) else "fail")
    return res


if __name__ == "__main__":
    sym = sys.argv[1]
    pip, cost = SPEC[sym]
    m = load(sym)
    b = build(m)
    out = []
    for version in ("new", "old"):
        sigs = signals(b, version)
        t = trades(m, b, sigs, pip, cost)
        base = baseline(m, t, pip, cost) if version == "new" else None
        r = judge(sym, t, base)
        r["version"] = "2026: second IFVG + EMA50" if version == "new" else "old: first IFVG, no EMA"
        out.append(r)
        print(json.dumps(r), flush=True)
    json.dump(out, open(os.path.join(OUT_DIR, f"ifvg_results_{sym}.json"), "w"), indent=1)
